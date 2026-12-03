"""Hybrid search: filename FTS/LIKE + content FTS5 (Kiwi) + Chroma vectors, merged by RRF.
Paths/mtime always read from SQLite. Unreadable files are dropped before anything reaches the LLM."""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field

from ..database.db import SEARCHABLE
from ..database.tokens import fts_query, query_tokens
from ..security.access import can_read
from .fuzzy import NameIndex, is_choseong

log = logging.getLogger("search")
RRF_K = 60
_PH = ",".join("?" * len(SEARCHABLE))


@dataclass
class Hit:
    file_id: int
    name: str
    path: str
    folder: str
    mtime: float
    size: int
    status: str
    score: float = 0.0
    name_match: bool = False
    snippets: list = field(default_factory=list)   # [(location, text)]
    fuzzy: bool = False                            # found by choseong / typo-tolerant name match


def _filelike(q: str) -> bool:
    return bool(re.search(r"\.\w{2,5}\b", q)) or (len(q.split()) <= 2 and not q.strip().endswith("?"))


def _pass(flt: dict, r) -> bool:
    """flt keys: roots (path prefixes), exts (set like {'.pdf'}), since (mtime), min_size, max_size. r = (id,name,path,mtime,size,status)"""
    path = r[2]
    if flt.get("roots"):
        pl = os.path.normcase(path)
        if not any(pl.startswith(os.path.normcase(x).rstrip("\\") + "\\") for x in flt["roots"]):
            return False
    if flt.get("exts") and os.path.splitext(path)[1].lower() not in flt["exts"]:
        return False
    if flt.get("since") and (r[3] or 0) < flt["since"]:
        return False
    if flt.get("until") and (r[3] or 0) > flt["until"]:
        return False
    sz = r[4] or 0
    if flt.get("min_size") is not None and sz < flt["min_size"]:
        return False
    if flt.get("max_size") is not None and sz > flt["max_size"]:
        return False
    return True


def _like_esc(w: str) -> str:
    return w.replace(chr(92), chr(92) * 2).replace('%', chr(92) + '%').replace('_', chr(92) + '_')


class Searcher:
    def __init__(self, core):
        self.core = core
        self.names = NameIndex(core)

    def find_names(self, q: str, limit: int = 50, flt: dict | None = None) -> list[Hit]:
        """Choseong / typo-tolerant file-name search (in-memory index). Used for quick-open and as a name fallback."""
        acc = (lambda e: _pass(flt, (e.fid, e.name, e.path, e.mtime, e.size, e.status))) if flt else None
        out: list[Hit] = []
        for e, cost, typo in self.names.find(q, limit * 2, acc):
            if not can_read(e.path):
                continue
            out.append(Hit(e.fid, e.name, e.path, os.path.dirname(e.path), e.mtime, e.size, e.status,
                           1.0 / (1.0 + cost), True, [], typo or is_choseong(q.split()[0])))
            if len(out) >= limit:
                break
        return out

    # ---- candidate lists
    def _name_hits(self, q: str, toks: list[str]) -> list[int]:
        c, ids = self.core.conn(), []
        if toks:
            rows = c.execute(
                f"SELECT f.id FROM files_fts JOIN files f ON f.id=files_fts.rowid "
                f"WHERE files_fts MATCH ? AND f.status IN ({_PH}) ORDER BY bm25(files_fts) LIMIT 40",
                (fts_query(toks), *SEARCHABLE)).fetchall()
            ids += [r[0] for r in rows]
        words = sorted({w for w in re.split(r"\s+", q) if len(w) >= 2})[:5]
        if words:                      # substring fallback for partial names: one scan for all words
            args = [f"%{_like_esc(w)}%" for w in words]
            conds = " OR ".join("name LIKE ? ESCAPE '\\'" for _ in words)
            for r in c.execute(f"SELECT id FROM files WHERE ({conds}) AND status IN ({_PH}) LIMIT 60", (*args, *SEARCHABLE)):
                if r[0] not in ids:
                    ids.append(r[0])
        return ids

    def _path_hits(self, q: str) -> list[int]:
        """Files inside folders whose path contains every query word (descendants match too, since their path
        contains the ancestor's). Scans the small folders table, then uses the folder_id index."""
        words = [w for w in re.split(r"\s+", q) if len(w) >= 2][:5]
        if not words:
            return []
        c = self.core.conn()
        conds = " AND ".join("path LIKE ? ESCAPE '\\'" for _ in words)
        fids = [r[0] for r in c.execute(f"SELECT id FROM folders WHERE {conds} ORDER BY length(path) LIMIT 300",
                                        [f"%{_like_esc(w)}%" for w in words])]
        out: list[int] = []
        for i in range(0, len(fids), 100):
            part = fids[i:i + 100]
            for (fid,) in c.execute(f"SELECT id FROM files WHERE folder_id IN ({','.join('?' * len(part))}) "
                                    f"AND status IN ({_PH}) LIMIT 60", (*part, *SEARCHABLE)):
                out.append(fid)
            if len(out) >= 60:
                break
        return out[:60]

    def _kw_chunks(self, toks: list[str]) -> list[int]:
        if not toks:
            return []
        rows = self.core.conn().execute(
            "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 60",
            (fts_query(toks),)).fetchall()
        return [r[0] for r in rows]

    def _vec_chunks(self, q: str) -> list[int]:
        s = self.core.settings
        if not s.use_embeddings or not self.core.ollama.available():
            return []
        try:
            emb = self.core.ollama.embed([q])[0]
            return self.core.vectors.query(emb, 60)
        except Exception as e:
            log.warning("vector search failed: %s", e)
            return []

    # ---- main
    def search(self, q: str, top_k: int | None = None, content: bool = True, flt: dict | None = None) -> list[Hit]:
        """content=False: file/folder names only (no chunk/vector lookup)."""
        q = q.strip()
        if not q:
            return []
        top_k = top_k or self.core.settings.top_k
        if all(is_choseong(w) for w in q.split()):      # e.g. "ㅂㄱㅅ": only the choseong name index can answer
            return self.find_names(q, top_k, flt)
        toks = query_tokens(q)
        filelike = _filelike(q)
        name_ids = self._name_hits(q, toks)
        path_ids = self._path_hits(q)
        kw = self._kw_chunks(toks) if content else []
        vec = self._vec_chunks(q) if content else []

        chunk_score: dict[int, float] = {}
        for lst in (kw, vec):
            for r, cid in enumerate(lst):
                chunk_score[cid] = chunk_score.get(cid, 0) + 1 / (RRF_K + r + 1)
        c = self.core.conn()
        chunk_file: dict[int, tuple] = {}
        cids = list(chunk_score)
        for i in range(0, len(cids), 500):
            part = cids[i:i + 500]
            for r in c.execute(f"SELECT id,file_id,location,text FROM chunks WHERE id IN ({','.join('?' * len(part))})", part):
                chunk_file[r[0]] = r[1:]

        # Priority: 0 = every word in file name, 1 = some word in file name,
        #           2 = folder path match, 3 = content only. Inside a tier: RRF score.
        fscore: dict[int, float] = {}
        for lst in (name_ids, path_ids):
            for r, fid in enumerate(lst):
                fscore[fid] = fscore.get(fid, 0) + 1 / (RRF_K + r + 1)
        per_file: dict[int, list] = {}
        for cid, sc in chunk_score.items():
            if cid not in chunk_file:
                continue
            fid, loc, text = chunk_file[cid]
            fscore[fid] = fscore.get(fid, 0) + sc
            per_file.setdefault(fid, []).append((sc, loc, text))

        words = [w.lower() for w in re.split(r"\s+", q) if len(w) >= 2] or [q.lower()]
        name_set, path_set = set(name_ids), set(path_ids)
        fids = list(fscore)
        rows: dict[int, tuple] = {}
        for i in range(0, len(fids), 500):
            part = fids[i:i + 500]
            for r in c.execute(f"SELECT id,name,path,mtime,size,status FROM files WHERE id IN ({','.join('?' * len(part))}) "
                               f"AND status IN ({_PH})", (*part, *SEARCHABLE)):
                rows[r[0]] = r

        def tier(fid):
            r = rows[fid]
            nm, pt = r[1].lower(), r[2].lower()
            if all(w in nm for w in words):
                return 0                                   # every word in the file name
            if any(w in nm for w in words):
                return 1                                   # some word in the file name
            if all(w in pt for w in words) or fid in name_set or fid in path_set:
                return 2                                   # folder path (or other name/path candidates)
            return 3                                       # content only

        hits: list[Hit] = []
        for fid in sorted((f for f in fscore if f in rows), key=lambda f: (tier(f), -fscore[f])):
            r = rows[fid]
            if flt and not _pass(flt, r):
                continue
            if not can_read(r[2]):          # missing / no Windows permission => excluded everywhere
                continue
            sn = sorted(per_file.get(fid, []), key=lambda x: -x[0])[:3]
            hits.append(Hit(r[0], r[1], r[2], os.path.dirname(r[2]), r[3] or 0, r[4] or 0, r[5], fscore[fid],
                            tier(fid) < 3, [(l, t) for _, l, t in sn]))
            if len(hits) >= top_k:
                break
        # few real name matches -> add typo-tolerant name matches after them
        if len(hits) < top_k and (not content or filelike) and sum(1 for h in hits if h.name_match) < 5:
            seen = {h.file_id for h in hits}
            for h in self.find_names(q, top_k, flt):
                if h.file_id not in seen:
                    hits.append(h)
                    if len(hits) >= top_k:
                        break
        return hits

    def related(self, file_id: int, n: int = 8) -> list[Hit]:
        """Related docs: vector neighbours of the file's first chunk, else same-folder files."""
        c = self.core.conn()
        row = c.execute("SELECT text FROM chunks WHERE file_id=? ORDER BY idx LIMIT 1", (file_id,)).fetchone()
        out: list[Hit] = []
        if row:
            for h in self.search(row[0][:300], n + 1):
                if h.file_id != file_id:
                    out.append(h)
        if len(out) < n:
            f = c.execute("SELECT folder_id FROM files WHERE id=?", (file_id,)).fetchone()
            if f:
                have = {h.file_id for h in out} | {file_id}
                for r in c.execute(f"SELECT id,name,path,mtime,size,status FROM files WHERE folder_id=? "
                                   f"AND status IN ({_PH}) LIMIT 30", (f[0], *SEARCHABLE)):
                    if r[0] not in have and can_read(r[2]) and len(out) < n:
                        out.append(Hit(r[0], r[1], r[2], os.path.dirname(r[2]), r[3] or 0, r[4] or 0, r[5]))
        return out[:n]
