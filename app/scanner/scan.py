"""Initial scan + reconciliation against the SQLite index."""
from __future__ import annotations

import os

_SKIP_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def is_network(path: str) -> bool:
    if path.startswith("\\\\"):
        return True
    try:
        import ctypes
        drive = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
        return ctypes.windll.kernel32.GetDriveTypeW(drive) == 4  # DRIVE_REMOTE
    except Exception:
        return False


def iter_files(root: str, exclude_dirs):
    excl = {e.lower() for e in exclude_dirs}
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name.lower() not in excl:
                            stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        n = e.name.lower()
                        if n.startswith("~$") or n.endswith(".tmp") or n in _SKIP_NAMES:
                            continue
                        st = e.stat()
                        yield os.path.normpath(e.path), st.st_size, st.st_mtime
                except OSError:
                    continue


def effective_roots(roots) -> list[str]:
    """Normalize + drop duplicates and roots nested inside another root."""
    norm = []
    for r in roots:
        r = os.path.normpath(r)
        if r not in norm:
            norm.append(r)
    keys = {r: os.path.normcase(r).rstrip("\\") + "\\" for r in norm}
    return [r for r in norm
            if not any(o != r and keys[r].startswith(keys[o]) for o in norm)]


def reconcile(core, root: str, emit=None, progress=None):
    """-> (paths_to_index, paths_to_delete). Reads disk metadata only, no file content.
    emit(path, is_new): called as soon as a file needs indexing (indexing starts before the walk ends);
    progress(n_seen): called periodically."""
    root = os.path.normpath(root)
    if not os.path.isdir(root):
        return [], []  # share offline: never mass-delete
    prefix = os.path.normcase(root).rstrip("\\") + "\\"
    known = {}
    for path, size, mtime, status in core.conn().execute("SELECT path,size,mtime,status FROM files"):
        k = os.path.normcase(path)
        if k.startswith(prefix):
            known[k] = (path, size, mtime, status)
    seen, todo = set(), []
    for path, size, mtime in iter_files(root, core.settings.exclude_dirs):
        k = os.path.normcase(path)
        seen.add(k)
        old = known.get(k)
        if (old is None or old[3] in ("deleted", "pending") or old[1] != size
                or abs((old[2] or 0) - mtime) > 1):
            if emit:
                emit(path, old is None)
            else:
                todo.append(path)
        if progress and len(seen) % 500 == 0:
            progress(len(seen))
    if progress:
        progress(len(seen))
    gone = [v[0] for k, v in known.items() if k not in seen and v[3] != "deleted"]
    return todo, gone
