"""watchdog events -> debounced jobs (waits for writes to finish)."""
from __future__ import annotations

import os
import threading
import time

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

DEBOUNCE = 3.0


class Watcher:
    def __init__(self, enqueue, rescan_root, exclude_dirs):
        self.enqueue, self.rescan_root = enqueue, rescan_root
        self.excl = {e.lower() for e in exclude_dirs}
        self.obs = Observer()
        self.pending: dict[str, tuple] = {}
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._flush_loop, daemon=True, name="watch-flush")

    def _skip(self, p: str) -> bool:
        parts = {x.lower() for x in p.split(os.sep)}
        base = os.path.basename(p).lower()
        return bool(parts & self.excl) or base.startswith("~$") or base.endswith(".tmp")

    def _put(self, key, job):
        with self.lock:
            self.pending[key] = (time.time(), job)

    def watch(self, root: str):
        w = self

        class H(FileSystemEventHandler):
            def on_created(self, e):
                if not e.is_directory and not w._skip(e.src_path):
                    w._put(e.src_path, ("index", os.path.normpath(e.src_path)))

            on_modified = on_created

            def on_deleted(self, e):
                if e.is_directory:
                    w._put("DIR" + root, ("rescan", root))
                elif not w._skip(e.src_path):
                    w._put(e.src_path, ("delete", os.path.normpath(e.src_path)))

            def on_moved(self, e):
                if e.is_directory:
                    w._put("DIR" + root, ("rescan", root))
                elif not w._skip(e.dest_path):
                    w._put(e.dest_path, ("move", os.path.normpath(e.src_path), os.path.normpath(e.dest_path)))

        try:
            self.obs.schedule(H(), root, recursive=True)
        except Exception:
            pass

    def start(self):
        self.obs.start()
        self._t.start()

    def stop(self):
        self._stop.set()
        try:
            self.obs.stop()
            self.obs.join(timeout=3)
        except Exception:
            pass

    def _flush_loop(self):
        while not self._stop.wait(1.0):
            now, ready = time.time(), []
            with self.lock:
                for k, (ts, job) in list(self.pending.items()):
                    if now - ts >= DEBOUNCE:
                        ready.append(job)
                        del self.pending[k]
            for job in ready:
                if job[0] == "rescan":
                    self.rescan_root(job[1])
                else:
                    self.enqueue(job)
