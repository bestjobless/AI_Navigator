"""Background index service: scan scheduler + watchdog + single job worker. UI never blocks."""
from __future__ import annotations

import logging
import os
import queue
import threading
import time

from .config import PARSER_VERSION
from .database.db import get_meta, set_meta
from .ingestion.indexer import embed_pending, index_file, index_meta, mark_deleted, move_file
from .parsers.quality import CATEGORIES, classify
from .scanner.scan import effective_roots, is_network, reconcile
from .recovery import run_all as recover
from .scanner.watcher import Watcher

log = logging.getLogger("service")


class IndexService:
    def __init__(self, core):
        self.core = core
        self.q: queue.PriorityQueue = queue.PriorityQueue()
        self.seq = 0
        self.queued: set[str] = set()
        self.retries: dict[str, int] = {}
        self.stop_evt = threading.Event()
        self.current = ""
        self.processed = 0
        self.scanning = ""
        self.scan_seen = 0
        self.last_scan: float | None = None
        self.scan_new = self.scan_changed = self.scan_gone = 0     # counts of the last/ongoing scan
        self.next_scan: dict[str, float] = {}
        self.watcher: Watcher | None = None
        self.threads: list[threading.Thread] = []
        self.paused = False          # temporary hold: queue kept, resume continues
        self.halted = False          # stopped: queue cleared, no scanning until 지금 스캔 / restart
        self.cancel_scan = False
        self._stat_cache: dict = {}
        self._stat_at = 0.0
        self._err_cache: dict = {}

    # -- lifecycle
    def start(self):
        self._check_versions()
        self.recovery_report: dict = {}
        self.threads = [
            threading.Thread(target=self._recover, daemon=True, name="idx-recover"),
            threading.Thread(target=self._worker, daemon=True, name="idx-worker"),
            threading.Thread(target=self._scheduler, daemon=True, name="idx-sched"),
        ]
        for t in self.threads:
            t.start()
        self._start_watcher()

    def _recover(self):
        time.sleep(3)                                   # let the UI come up first
        self.recovery_report = recover(self.core)

    def stop(self):
        self.stop_evt.set()
        if self.watcher:
            self.watcher.stop()

    def apply_settings(self):
        """Call after settings changed."""
        if self.watcher:
            self.watcher.stop()
        self._check_versions()
        self._start_watcher()
        self.scan_now()

    def _start_watcher(self):
        s = self.core.settings
        self.watcher = Watcher(self.enqueue, self.rescan_root, s.exclude_dirs)
        for r in effective_roots(s.roots):
            if os.path.isdir(r):
                self.watcher.watch(r)
        self.watcher.start()

    def _check_versions(self):
        c, s = self.core.conn(), self.core.settings
        if get_meta(c, "embed_model") != s.embed_model:
            if get_meta(c, "embed_model") is not None:
                log.info("embed model changed -> full re-embed")
                try:
                    self.core.vectors.reset()
                except Exception:
                    log.exception("vector reset")
            c.execute("UPDATE chunks SET embedded=0")
            set_meta(c, "embed_model", s.embed_model)
        if get_meta(c, "parser_version") != str(PARSER_VERSION):
            c.execute("UPDATE files SET mtime=0 WHERE status IN ('indexed','error')")
            set_meta(c, "parser_version", PARSER_VERSION)
        if get_meta(c, "benign_v1") is None:   # old 'error' rows that are really just "no text / unsupported"
            c.execute("UPDATE files SET status='meta' WHERE status='error' AND (error LIKE '이미지에서 글자%' "
                      "OR error LIKE '텍스트 없음%' OR error LIKE 'HWP 미지원%' OR error LIKE '파일 크기%' "
                      "OR error LIKE '이미지 OCR 실패%' OR error LIKE 'OCR %')")
            set_meta(c, "benign_v1", 1)
        c.commit()

    # -- queue
    def enqueue(self, job, prio: int = 1):
        """prio 0 = fast name-only/delete/move work, 1 = content parsing."""
        key = job[0] + "|" + "|".join(job[1:3] if job[0] == "move" else job[1:2])
        if key in self.queued:
            return
        self.queued.add(key)
        self.seq += 1
        self.q.put((prio, self.seq, key, job))

    def _emit_scan(self, path, is_new):
        if is_new:
            self.scan_new += 1
        else:
            self.scan_changed += 1
        from .config import PARSE_EXTS
        if is_new and os.path.splitext(path)[1].lower() in PARSE_EXTS:
            self.enqueue(("meta", path), 0)      # filename searchable right away
        self.enqueue(("index", path), 1)

    def reindex_all(self):
        """Force a full re-parse: every parsed file is treated as changed on the next scan."""
        c = self.core.conn()
        c.execute("UPDATE files SET parser_version=0, mtime=0 WHERE status IN ('indexed','error','meta')")
        c.commit()
        self.scan_now()

    # -- pause / stop
    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def halt(self):
        """Stop everything: abort running scan, drop queued jobs. File watcher keeps feeding small changes."""
        self.halted, self.cancel_scan, self.paused = True, True, False
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass
        self.queued.clear()

    def _gate(self, _n=0):
        while self.paused and not self.stop_evt.is_set() and not self.cancel_scan:
            time.sleep(0.3)
        if self.cancel_scan:
            raise InterruptedError("scan cancelled")

    def rescan_root(self, root):
        self.next_scan[os.path.normpath(root)] = 0

    def scan_now(self):
        self.halted = self.paused = self.cancel_scan = False
        for r in effective_roots(self.core.settings.roots):
            self.rescan_root(r)

    def _scheduler(self):
        last_ckpt = time.time()
        while not self.stop_evt.wait(2.0):
            s = self.core.settings
            now = time.time()
            if now - last_ckpt > 600:                    # keep the WAL file from growing without bound
                last_ckpt = now
                try:
                    self.core.conn().execute("PRAGMA wal_checkpoint(PASSIVE)")
                except Exception:
                    log.exception("checkpoint")
            if self.halted or self.paused:
                continue
            for root in effective_roots(s.roots):
                if self.next_scan.get(root, 0) > now:
                    continue
                self.scanning, self.scan_seen = root, 0
                self.cancel_scan = False
                self.scan_new = self.scan_changed = self.scan_gone = 0
                try:
                    log.info("scan start %s", root)
                    _, gone = reconcile(self.core, root,
                                        emit=self._emit_scan,
                                        progress=lambda n: (setattr(self, "scan_seen", n), self._gate()))
                    self.scan_gone = len(gone)
                    for p in gone:
                        self.enqueue(("delete", p), 0)
                    log.info("scan done %s: %d files seen, %d gone", root, self.scan_seen, len(gone))
                except InterruptedError:
                    log.info("scan cancelled %s", root)
                except Exception:
                    log.exception("scan failed %s", root)
                self.scanning = ""
                self.last_scan = time.time()
                mins = s.network_scan_interval_min if is_network(root) else s.scan_interval_min
                self.next_scan[root] = time.time() + mins * 60

    def _worker(self):
        c = self.core
        while not self.stop_evt.is_set():
            if self.paused:
                self.current = "일시정지"
                time.sleep(0.3)
                continue
            try:
                _, _, key, job = self.q.get(timeout=1.0)
            except queue.Empty:
                self.current = ""
                try:
                    if embed_pending(c):
                        self.current = "임베딩 생성 중"
                except Exception:
                    log.exception("embed")
                continue
            self.queued.discard(key)
            self.current = job[1] if job[0] != "move" else job[2]
            try:
                kind = job[0]
                if kind == "meta":
                    index_meta(c, job[1])
                elif kind == "index":
                    index_file(c, job[1])
                elif kind == "delete":
                    mark_deleted(c, job[1])
                elif kind == "move":
                    if not move_file(c, job[1], job[2]):
                        index_file(c, job[2])
                self.processed += 1
                time.sleep(0.03)          # leave CPU/GIL for the UI
            except PermissionError:  # file locked by writer: retry up to 3x
                n = self.retries.get(key, 0) + 1
                self.retries[key] = n
                if n <= 3:
                    time.sleep(2)
                    self.enqueue(job, 1)
            except Exception:
                log.exception("job failed %s", job)

    # -- status
    def stats(self) -> dict:
        if time.time() - self._stat_at > 6 or not self._stat_cache:
            self._stat_cache, self._stat_at = self._heavy_stats(), time.time()
        d = dict(self._stat_cache)
        d.update(queue=self.q.qsize(), current=self.current, scanning=self.scanning, scan_seen=self.scan_seen,
                 processed=self.processed, last_scan=self.last_scan, paused=self.paused, halted=self.halted,
                 scan_new=self.scan_new, scan_changed=self.scan_changed, scan_gone=self.scan_gone)
        return d

    def _heavy_stats(self) -> dict:
        c = self.core.conn()
        by = dict(c.execute("SELECT status,COUNT(*) FROM files GROUP BY status").fetchall())
        chunks, emb = c.execute("SELECT COUNT(*),COALESCE(SUM(embedded),0) FROM chunks").fetchone()
        return {"by_status": by, "files": sum(v for k, v in by.items() if k != "deleted"),
                "chunks": chunks, "embedded": emb, "queue": self.q.qsize(),
                "current": self.current, "scanning": self.scanning, "scan_seen": self.scan_seen,
                "processed": self.processed, "last_scan": self.last_scan}

    def _issues(self):
        """All files with a problem (errors + name-only with a reason): [(path, error, status)], cached 10s."""
        hit = self._err_cache.get("issues")
        if hit and time.time() - hit[0] < 10:
            return hit[1]
        rows = self.core.conn().execute(
            "SELECT path,error,status FROM files WHERE status='error' OR (status='meta' AND error IS NOT NULL AND error!='')").fetchall()
        self._err_cache["issues"] = (time.time(), rows)
        return rows

    def quality_summary(self) -> dict:
        """{category: count} over all problem files."""
        out = {c: 0 for c in CATEGORIES}
        for _, e, _ in self._issues():
            out[classify(e)] += 1
        return out

    def errors(self, kind: str = "error", limit: int = 5000):
        """kind 'error' = real failures; 'nocontent' = name-only files with a reason (no text / unsupported / too big).
        -> (rows[(path,reason)], total)"""
        if kind.startswith("cat:"):
            cat = kind[4:]
            rows = sorted((p, e) for p, e, _ in self._issues() if classify(e) == cat)
            return rows[:limit], len(rows)
        key = (kind, limit)
        hit = self._err_cache.get(key)
        if hit and time.time() - hit[0] < 20:
            return hit[1]
        c = self.core.conn()
        where = "status='error'" if kind == "error" else "status='meta' AND error IS NOT NULL AND error!=''"
        total = c.execute(f"SELECT COUNT(*) FROM files WHERE {where}").fetchone()[0]
        rows = c.execute(f"SELECT path,error FROM files WHERE {where} ORDER BY path LIMIT ?", (limit,)).fetchall()
        self._err_cache[key] = (time.time(), (rows, total))
        return rows, total
