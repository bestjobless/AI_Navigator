"""Crash recovery. SQLite (WAL) is the source of truth; FTS tables and the Chroma vector store are repaired against it.
Runs in the background shortly after start. Safe to run repeatedly."""
from __future__ import annotations

import logging
import time

log = logging.getLogger("recovery")


def repair_sqlite(conn) -> dict:
    """Remove rows left behind by an interrupted run. -> counts of what was fixed."""
    out = {}

    def run(name, sql):
        n = conn.execute(sql).rowcount
        out[name] = max(n, 0)
    run("chunks_of_missing_files", "DELETE FROM chunks WHERE file_id NOT IN (SELECT id FROM files WHERE status!='deleted')")
    run("orphan_chunk_fts", "DELETE FROM chunks_fts WHERE rowid NOT IN (SELECT id FROM chunks)")
    run("orphan_file_fts", "DELETE FROM files_fts WHERE rowid NOT IN (SELECT id FROM files WHERE status!='deleted')")
    # content rows must have a search entry; otherwise queue a re-parse
    n = conn.execute("UPDATE files SET parser_version=0, mtime=0 WHERE status='indexed' AND id IN "
                     "(SELECT DISTINCT file_id FROM chunks WHERE id NOT IN (SELECT rowid FROM chunks_fts))").rowcount
    out["reparse_missing_fts"] = max(n, 0)
    conn.commit()
    return out


def repair_vectors(core, page: int = 5000) -> dict:
    """Make Chroma and chunks.embedded agree. Missing vectors -> re-embed; vectors of vanished chunks -> delete."""
    s = core.settings
    if not s.use_embeddings:
        return {}
    conn = core.conn()
    embedded = conn.execute("SELECT COUNT(*) FROM chunks WHERE embedded=1").fetchone()[0]
    vs = core.vectors
    cnt = vs.count()
    if cnt == embedded:
        return {"vectors": cnt}
    log.warning("vector count %s != embedded chunks %s: reconciling", cnt, embedded)
    vec_ids: set[int] = set()
    off = 0
    while True:
        r = vs.col.get(include=[], limit=page, offset=off)
        ids = r["ids"]
        if not ids:
            break
        vec_ids.update(int(i[1:]) for i in ids if i.startswith("c"))
        off += page
    emb_ids = {r[0] for r in conn.execute("SELECT id FROM chunks WHERE embedded=1")}
    all_ids = {r[0] for r in conn.execute("SELECT id FROM chunks")}
    missing = list(emb_ids - vec_ids)
    for i in range(0, len(missing), 500):
        part = missing[i:i + 500]
        conn.execute(f"UPDATE chunks SET embedded=0 WHERE id IN ({','.join('?' * len(part))})", part)
    orphan = [f"c{i}" for i in vec_ids - all_ids]
    for i in range(0, len(orphan), 500):
        vs.col.delete(ids=orphan[i:i + 500])
    conn.commit()
    return {"re_embed": len(missing), "orphan_vectors_removed": len(orphan)}


def run_all(core) -> dict:
    t0 = time.time()
    rep = {}
    try:
        rep["sqlite"] = repair_sqlite(core.conn())
    except Exception:
        log.exception("sqlite repair failed")
    try:
        rep["vectors"] = repair_vectors(core)
    except Exception:
        log.exception("vector repair failed")
    rep["seconds"] = round(time.time() - t0, 1)
    log.info("recovery report: %s", rep)
    return rep
