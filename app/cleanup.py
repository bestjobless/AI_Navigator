"""Disk-space cleanup: per-folder sizes + review-first candidates (temp / backup / log / cache / huge files).
Nothing is deleted automatically. The UI lists candidates, the user ticks them, and only then delete_paths() runs.
Deletes go to the Recycle Bin on fixed drives; on network/removable drives they are permanent (callers must warn)."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import time
from ctypes import wintypes
from dataclasses import dataclass, field

BIG_FILE = 100 << 20                       # "huge file" review threshold
CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".cache", "node_modules", "tmp", "temp", "cache", ".tmp"}
SKIP_DIRS = {"$recycle.bin", "system volume information", ".git", ".svn"}
TEMP_EXT = {".tmp", ".temp", ".crdownload", ".part", ".partial", ".swp", ".swo", ".chk", ".gid"}
TEMP_NAMES = {"thumbs.db", ".ds_store", "ehthumbs.db"}
BACKUP_EXT = {".bak", ".old", ".orig", ".backup", ".bk"}
LOG_EXT = {".log", ".dmp", ".etl", ".mdmp"}
COPY_RE = re.compile(r"( - 복사본| - Copy|\(복사본\)|복사본 \(\d+\)| - copy)", re.I)

CATEGORIES = [
    ("temp", "임시·잠금 파일", "~$문서, .tmp, Thumbs.db 등 프로그램이 남긴 임시 파일"),
    ("cache", "캐시·임시 폴더", "__pycache__, node_modules, tmp, cache 등 다시 생성되는 폴더"),
    ("backup", "백업·사본 파일", ".bak/.old, '- 복사본' 파일 (원본이 있는지 확인 후 삭제)"),
    ("log", "로그·덤프 파일", "1MB 이상 .log/.dmp/.etl"),
    ("big", "대용량 파일 (직접 확인)", f"{BIG_FILE >> 20}MB 이상 — 필요한 파일일 수 있으니 하나씩 확인"),
]
CAT_NAME = {k: n for k, n, _ in CATEGORIES}


@dataclass
class Cand:
    path: str
    size: int
    mtime: float
    is_dir: bool
    cat: str
    reason: str = ""


@dataclass
class ScanResult:
    roots: list = field(default_factory=list)
    dir_size: dict = field(default_factory=dict)       # dir path -> recursive size
    children: dict = field(default_factory=dict)       # dir path -> [child dir paths]
    cands: list = field(default_factory=list)
    files: int = 0
    total: int = 0
    cancelled: bool = False

    def by_cat(self, cat: str) -> list[Cand]:
        return sorted((c for c in self.cands if c.cat == cat), key=lambda c: -c.size)


def drive_type(path: str) -> int:
    try:
        d = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
        return ctypes.windll.kernel32.GetDriveTypeW(d)
    except Exception:
        return 0


def can_trash(path: str) -> bool:
    """Recycle Bin only exists on fixed local drives (DRIVE_FIXED == 3)."""
    return drive_type(path) == 3


def disk_info(root: str):
    try:
        u = shutil.disk_usage(root)
        return u.total, u.used, u.free
    except OSError:
        return None


def _classify_file(name: str, size: int):
    n = name.lower()
    ext = os.path.splitext(n)[1]
    if n.startswith("~$") or n.startswith(".~lock") or ext in TEMP_EXT or n in TEMP_NAMES or (n.startswith("~") and ext == ".tmp"):
        return "temp", "임시 파일"
    if ext in BACKUP_EXT:
        return "backup", "백업 파일"
    if COPY_RE.search(name):
        return "backup", "복사본 이름"
    if ext in LOG_EXT and size >= (1 << 20):
        return "log", "로그/덤프"
    return None


def scan(roots, progress=None, cancel=None) -> ScanResult:
    """Walk the roots once: sizes of every folder + cleanup candidates. progress(files, bytes); cancel() -> bool."""
    res = ScanResult(roots=[os.path.normpath(r) for r in roots])
    state = {"n": 0}

    def walk(d: str, in_cache: bool) -> int:
        total = 0
        subs: list[str] = []
        try:
            it = os.scandir(d)
        except OSError:
            return 0
        with it:
            for e in it:
                if cancel and cancel():
                    res.cancelled = True
                    break
                try:
                    if e.is_symlink() or (getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400):
                        continue                                  # links / junctions: never follow or delete
                    if e.is_dir(follow_symlinks=False):
                        low = e.name.lower()
                        if low in SKIP_DIRS:
                            continue
                        sub = os.path.normpath(e.path)
                        is_cache = low in CACHE_DIRS and not in_cache
                        sz = walk(sub, in_cache or is_cache)
                        subs.append(sub)
                        total += sz
                        if is_cache and sz > 0:
                            res.cands.append(Cand(sub, sz, e.stat().st_mtime, True, "cache", "다시 생성되는 폴더"))
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        total += st.st_size
                        res.files += 1
                        state["n"] += 1
                        if not in_cache:
                            p = os.path.normpath(e.path)
                            c = _classify_file(e.name, st.st_size)
                            if c:
                                res.cands.append(Cand(p, st.st_size, st.st_mtime, False, c[0], c[1]))
                            elif st.st_size >= BIG_FILE:
                                days = int((time.time() - st.st_mtime) / 86400)
                                res.cands.append(Cand(p, st.st_size, st.st_mtime, False, "big", f"마지막 수정 {days}일 전"))
                        if progress and state["n"] % 500 == 0:
                            progress(res.files, res.total + total)
                except OSError:
                    continue
        res.dir_size[d] = total
        res.children[d] = subs
        return total

    for r in res.roots:
        if os.path.isdir(r):
            res.total += walk(r, False)
        if res.cancelled:
            break
    if progress:
        progress(res.files, res.total)
    return res


# ---------------------------------------------------------------- deletion
class _SHFILEOPSTRUCT(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def _to_recycle_bin(path: str) -> bool:
    FO_DELETE, FOF_SILENT, FOF_ALLOWUNDO, FOF_WANTNUKEWARNING = 3, 0x4, 0x40, 0x4000
    op = _SHFILEOPSTRUCT()
    op.wFunc = FO_DELETE
    op.pFrom = os.path.abspath(path) + "\0"                     # double-NUL terminated by ctypes' own NUL
    op.fFlags = FOF_ALLOWUNDO | FOF_SILENT | FOF_WANTNUKEWARNING
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted and not os.path.exists(path)


def delete_paths(paths, roots, permanent: bool | None = None):
    """Delete candidates. Only paths inside `roots` are touched. permanent=None -> Recycle Bin where available.
    Returns (deleted [(path,size)], failed [(path,reason)])."""
    keys = [os.path.normcase(os.path.normpath(r)).rstrip("\\") + "\\" for r in roots]
    done, bad = [], []
    for p in paths:
        p = os.path.normpath(p)
        k = os.path.normcase(p)
        if not any(k.startswith(x) for x in keys):
            bad.append((p, "검색 루트 밖의 경로"))
            continue
        if not os.path.lexists(p):
            bad.append((p, "이미 없음"))
            continue
        if os.path.islink(p):
            bad.append((p, "링크는 삭제하지 않음"))
            continue
        try:
            size = _size_of(p)
            perm = (not can_trash(p)) if permanent is None else permanent
            if perm:
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
                ok = True
            else:
                ok = _to_recycle_bin(p)
            (done if ok else bad).append((p, size) if ok else (p, "삭제 실패/취소됨"))
        except OSError as e:
            bad.append((p, f"{type(e).__name__}: {e}"))
    return done, bad


def _size_of(p: str) -> int:
    if os.path.isfile(p):
        return os.path.getsize(p)
    t = 0
    for dp, _, fs in os.walk(p):
        for f in fs:
            try:
                t += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return t
