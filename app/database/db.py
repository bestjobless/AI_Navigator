"""SQLite = source of truth for files/folders/chunks + FTS5."""
from __future__ import annotations

import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS folders(
  id INTEGER PRIMARY KEY, parent_id INTEGER, name TEXT, path TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS ix_folders_parent ON folders(parent_id);
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, folder_id INTEGER, name TEXT, path TEXT UNIQUE, ext TEXT,
  size INTEGER, mtime REAL, sha256 TEXT, status TEXT, error TEXT, title TEXT,
  parser_version INTEGER, chunk_version INTEGER, indexed_at REAL);
CREATE INDEX IF NOT EXISTS ix_files_sha ON files(sha256);
CREATE INDEX IF NOT EXISTS ix_files_status ON files(status);
CREATE INDEX IF NOT EXISTS ix_files_folder ON files(folder_id);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, file_id INTEGER, idx INTEGER, location TEXT, text TEXT,
  embedded INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_chunks_file ON chunks(file_id);
CREATE INDEX IF NOT EXISTS ix_chunks_emb ON chunks(embedded);
CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(tokens, tokenize='unicode61');
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(tokens, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS search_history(id INTEGER PRIMARY KEY, q TEXT UNIQUE, ts REAL, n INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS favorites(id INTEGER PRIMARY KEY, path TEXT UNIQUE, kind TEXT, name TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS file_events(id INTEGER PRIMARY KEY, path TEXT, ts REAL, kind TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_events_path ON file_events(path);
"""

# statuses: indexed | meta (name only) | pending (name indexed, content queued) | error | deleted
SEARCHABLE = ("indexed", "meta", "error", "pending")


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def get_meta(conn, key, default=None):
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_meta(conn, key, value) -> None:
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, str(value)))


def ensure_folder(conn, path: str, roots_norm: set[str] | None = None) -> int:
    path = os.path.normpath(path)
    r = conn.execute("SELECT id FROM folders WHERE path=?", (path,)).fetchone()
    if r:
        return r[0]
    parent = os.path.dirname(path)
    is_root = roots_norm and os.path.normcase(path) in roots_norm
    pid = None
    if not is_root and parent and parent != path:
        pid = ensure_folder(conn, parent, roots_norm)
    cur = conn.execute("INSERT INTO folders(parent_id,name,path) VALUES(?,?,?)",
                       (pid, os.path.basename(path) or path, path))
    return cur.lastrowid
