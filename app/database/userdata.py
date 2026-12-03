"""Search history, favorites and file change events (all in SQLite)."""
from __future__ import annotations

import os
import time


def add_history(conn, q: str) -> None:
    q = q.strip()
    if not q:
        return
    conn.execute("INSERT INTO search_history(q,ts,n) VALUES(?,?,1) "
                 "ON CONFLICT(q) DO UPDATE SET ts=excluded.ts, n=n+1", (q, time.time()))
    conn.commit()


def recent_history(conn, n: int = 12) -> list[str]:
    return [r[0] for r in conn.execute("SELECT q FROM search_history ORDER BY ts DESC LIMIT ?", (n,))]


def clear_history(conn) -> None:
    conn.execute("DELETE FROM search_history")
    conn.commit()


def is_favorite(conn, path: str) -> bool:
    return conn.execute("SELECT 1 FROM favorites WHERE path=?", (os.path.normpath(path),)).fetchone() is not None


def toggle_favorite(conn, path: str, kind: str = "file") -> bool:
    """-> True if now a favorite."""
    path = os.path.normpath(path)
    if is_favorite(conn, path):
        conn.execute("DELETE FROM favorites WHERE path=?", (path,))
        conn.commit()
        return False
    conn.execute("INSERT INTO favorites(path,kind,name,ts) VALUES(?,?,?,?)",
                 (path, kind, os.path.basename(path) or path, time.time()))
    conn.commit()
    return True


def favorites(conn) -> list[tuple]:
    """-> [(path, kind, name)] newest first"""
    return conn.execute("SELECT path,kind,name FROM favorites ORDER BY ts DESC").fetchall()


def add_event(conn, path: str, kind: str, detail: str = "") -> None:
    """kind: modified | moved | deleted"""
    conn.execute("INSERT INTO file_events(path,ts,kind,detail) VALUES(?,?,?,?)", (path, time.time(), kind, detail))


def events_for(conn, path: str, limit: int = 50) -> list[tuple]:
    """-> [(ts, kind, detail)] newest first; includes events where the file was the move source/target."""
    like = "%" + path.replace("%", "").replace("_", "") + "%"
    return conn.execute("SELECT ts,kind,detail FROM file_events WHERE path=? OR detail LIKE ? ORDER BY ts DESC LIMIT ?",
                        (path, like, limit)).fetchall()
