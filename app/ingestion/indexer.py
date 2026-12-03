"""Per-file indexing: parse -> mask -> chunk -> SQLite/FTS5, then embeddings -> Chroma."""
from __future__ import annotations

import hashlib
import logging
import os
import time

from ..config import CHUNK_VERSION, PARSE_EXTS, PARSER_VERSION
from ..database.db import ensure_folder
from ..database.tokens import doc_tokens
from ..database.userdata import add_event
from ..parsers import parse
from ..parsers.base import NoContent, ParseError
from ..security.access import mask_sensitive
from .chunker import chunk_segments

log = logging.getLogger("indexer")


def roots_norm(settings) -> set[str]:
    return {os.path.normcase(os.path.normpath(r)) for r in settings.roots}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _name_tokens(path: str, title: str = "") -> str:
    stem = os.path.splitext(os.path.basename(path))[0]
    parent = os.path.basename(os.path.dirname(path))
    return doc_tokens(f"{stem} {parent}")      # title (from content) deliberately excluded: name-only search stays name-only


def _clear_chunks(core, file_id: int) -> None:
    c = core.conn()
    ids = [r[0] for r in c.execute("SELECT id FROM chunks WHERE file_id=?", (file_id,))]
    had_vec = c.execute("SELECT 1 FROM chunks WHERE file_id=? AND embedded=1 LIMIT 1", (file_id,)).fetchone()
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        c.execute(f"DELETE FROM chunks_fts WHERE rowid IN ({','.join('?' * len(part))})", part)
    c.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))
    if had_vec:
        try:
            core.vectors.delete_file(file_id)
        except Exception as e:
            log.warning("vector delete failed %s: %s", file_id, e)


def mark_deleted(core, path: str) -> None:
    c = core.conn()
    r = c.execute("SELECT id FROM files WHERE path=? AND status!='deleted'", (path,)).fetchone()
    if not r:
        return
    fid = r[0]
    _clear_chunks(core, fid)
    c.execute("DELETE FROM files_fts WHERE rowid=?", (fid,))
    c.execute("UPDATE files SET status='deleted', indexed_at=? WHERE id=?", (time.time(), fid))
    add_event(c, path, "deleted")
    c.commit()


def move_file(core, src: str, dst: str) -> bool:
    """Rename/move: update path+folder only; no re-parse, no re-embed."""
    c = core.conn()
    r = c.execute("SELECT id,title FROM files WHERE path=? AND status!='deleted'", (src,)).fetchone()
    if not r or not os.path.isfile(dst):
        return False
    if c.execute("SELECT 1 FROM files WHERE path=?", (dst,)).fetchone():
        c.execute("DELETE FROM files WHERE path=? AND status='deleted'", (dst,))
    fid, title = r
    st = os.stat(dst)
    c.execute("UPDATE files SET folder_id=?, name=?, path=?, ext=?, size=?, mtime=? WHERE id=?",
              (ensure_folder(c, os.path.dirname(dst), roots_norm(core.settings)),
               os.path.basename(dst), dst, os.path.splitext(dst)[1].lower(), st.st_size, st.st_mtime, fid))
    c.execute("DELETE FROM files_fts WHERE rowid=?", (fid,))
    c.execute("INSERT INTO files_fts(rowid,tokens) VALUES(?,?)", (fid, _name_tokens(dst, title or "")))
    add_event(c, dst, "moved", src)
    c.commit()
    return True


def index_meta(core, path: str) -> str:
    """Phase 1 (fast): name/path only, so filename search works while content indexing is still queued."""
    c = core.conn()
    path = os.path.normpath(path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in PARSE_EXTS:
        return index_file(core, path)          # name-only file: already final
    if c.execute("SELECT 1 FROM files WHERE path=?", (path,)).fetchone():
        return "unchanged"
    try:
        st = os.stat(path)
    except OSError:
        return "deleted"
    now = time.time()
    folder_id = ensure_folder(c, os.path.dirname(path), roots_norm(core.settings))
    fid = c.execute(
        "INSERT INTO files(folder_id,name,path,ext,size,mtime,sha256,status,parser_version,chunk_version,indexed_at)"
        " VALUES(?,?,?,?,?,?,NULL,'pending',0,0,?)",
        (folder_id, os.path.basename(path), path, ext, st.st_size, 0, now)).lastrowid
    c.execute("INSERT INTO files_fts(rowid,tokens) VALUES(?,?)", (fid, _name_tokens(path)))
    c.commit()
    return "pending"


def index_file(core, path: str) -> str:
    """Returns outcome: indexed|meta|error|unchanged|moved|deleted|skipped."""
    s, c = core.settings, core.conn()
    path = os.path.normpath(path)
    try:
        st = os.stat(path)
    except OSError:
        mark_deleted(core, path)
        return "deleted"
    name, ext = os.path.basename(path), os.path.splitext(path)[1].lower()
    parseable = ext in PARSE_EXTS and st.st_size <= s.max_file_mb * 1024 * 1024
    row = c.execute("SELECT id,sha256,status,parser_version,chunk_version,mtime,size FROM files WHERE path=?",
                    (path,)).fetchone()
    sha = sha256_file(path) if parseable else None

    if row and row[2] in ("indexed", "meta", "error") and row[1] == sha \
            and row[3] == PARSER_VERSION and row[4] == CHUNK_VERSION:
        c.execute("UPDATE files SET mtime=?, size=? WHERE id=?", (st.st_mtime, st.st_size, row[0]))
        c.commit()
        return "unchanged"

    # parse BEFORE touching the DB: a slow parse/OCR must not hold a write transaction (UI would block)
    status, err, title, chunks = "meta", None, "", []
    if parseable:
        try:
            parsed = parse(path, s)
            segs = parsed.segments
            if s.mask_sensitive:
                for sg in segs:
                    sg.text = mask_sensitive(sg.text)
            chunks = chunk_segments(segs, s.chunk_chars, s.chunk_overlap)
            if len(chunks) > s.max_chunks_per_file:
                chunks = chunks[:s.max_chunks_per_file]
                err = f"대용량 문서: 앞부분 {s.max_chunks_per_file}개 청크만 색인"
            title = (parsed.title or (segs[0].text.strip().splitlines()[0][:80] if segs else ""))
            status = "indexed"
        except NoContent as e:            # not a failure: name/folder search still works
            status, err = "meta", str(e)
        except ParseError as e:
            status, err = "error", str(e)
        except Exception as e:  # never stop the whole run
            log.exception("parse failed %s", path)
            status, err = "error", f"{type(e).__name__}: {e}"
    elif ext in PARSE_EXTS:
        status, err = "meta", f"파일 크기 {s.max_file_mb}MB 초과(파일명만 색인)"

    fid = row[0] if row else None
    folder_id = ensure_folder(c, os.path.dirname(path), roots_norm(s))
    now = time.time()
    if fid is None:
        fid = c.execute(
            "INSERT INTO files(folder_id,name,path,ext,size,mtime,sha256,status,parser_version,chunk_version,indexed_at)"
            " VALUES(?,?,?,?,?,?,?,'pending',?,?,?)",
            (folder_id, name, path, ext, st.st_size, st.st_mtime, sha, PARSER_VERSION, CHUNK_VERSION, now)).lastrowid
    else:
        _clear_chunks(core, fid)
        if row[2] != "pending":
            add_event(c, path, "modified", f"{row[6]} -> {st.st_size} bytes")

    for i, (loc, text) in enumerate(chunks):
        cid = c.execute("INSERT INTO chunks(file_id,idx,location,text,embedded) VALUES(?,?,?,?,0)",
                        (fid, i, loc, text)).lastrowid
        c.execute("INSERT INTO chunks_fts(rowid,tokens) VALUES(?,?)", (cid, doc_tokens(text)))
    c.execute("DELETE FROM files_fts WHERE rowid=?", (fid,))
    c.execute("INSERT INTO files_fts(rowid,tokens) VALUES(?,?)", (fid, _name_tokens(path, title)))
    c.execute("UPDATE files SET folder_id=?,name=?,ext=?,size=?,mtime=?,sha256=?,status=?,error=?,title=?,"
              "parser_version=?,chunk_version=?,indexed_at=? WHERE id=?",
              (folder_id, name, ext, st.st_size, st.st_mtime, sha, status, err, title,
               PARSER_VERSION, CHUNK_VERSION, now, fid))
    c.commit()
    return status


def embed_pending(core, limit: int = 32) -> int:
    """Embed up to `limit` chunks; returns count embedded (0 = nothing to do / Ollama unavailable)."""
    s = core.settings
    if not s.use_embeddings or not core.ollama.available():
        return 0
    c = core.conn()
    rows = c.execute(
        "SELECT c.id,c.file_id,c.location,c.text,f.name FROM chunks c JOIN files f ON f.id=c.file_id "
        "WHERE c.embedded=0 AND f.status='indexed' LIMIT ?", (limit,)).fetchall()
    if not rows:
        return 0
    texts = [f"{n} {loc}\n{t}"[:1500] for _, _, loc, t, n in rows]
    try:
        embs = core.ollama.embed(texts)
        core.vectors.add([f"c{r[0]}" for r in rows], embs,
                         [{"file_id": r[1], "chunk_id": r[0]} for r in rows])
    except Exception as e:
        log.warning("embed failed: %s", e)
        core.ollama._ok_until = time.time() + 30
        core.ollama._ok = False
        return 0
    ids = [r[0] for r in rows]
    c.execute(f"UPDATE chunks SET embedded=1 WHERE id IN ({','.join('?' * len(ids))})", ids)
    c.commit()
    return len(ids)
