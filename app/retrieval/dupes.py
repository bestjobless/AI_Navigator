"""Duplicate files and document versions, computed from the SQLite index (no disk access)."""
from __future__ import annotations

import os
import re

_NOISE = re.compile(
    r"(\(\d+\)|[-_ ]?copy|[-_ ]?복사본|[-_ ]?사본|[-_ ]?최종본?|[-_ ]?최최종|[-_ ]?final|[-_ ]?수정본?|[-_ ]?draft|[-_ ]?초안|"
    r"[-_ ]?v(er)?\.?\s?\d+(\.\d+)*|[-_ ]?rev\.?\s?\d+|\d{4}[-_.]?\d{2}[-_.]?\d{2}|\d{6,8}|[-_ ]\d{1,2}$)", re.I)


def norm_stem(name: str) -> str:
    """'보고서_v2_최종.docx' / '보고서 (1).docx' / '보고서_20260105.docx' -> '보고서'"""
    stem = os.path.splitext(name)[0].lower()
    for _ in range(3):
        n = _NOISE.sub("", stem)
        if n == stem:
            break
        stem = n
    return re.sub(r"[\s_\-.]+", "", stem)


def duplicates(core, limit: int = 300) -> list[dict]:
    """Groups of identical files. Same sha256 (content-parsed files), else same name+size.
    -> [{'kind','size','files':[(path,mtime)]}] ordered by wasted bytes"""
    c = core.conn()
    out = []
    for sha, n, size in c.execute(
            "SELECT sha256,COUNT(*),MAX(size) FROM files WHERE status!='deleted' AND sha256 IS NOT NULL AND size>0 "
            "GROUP BY sha256 HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*MAX(size) DESC LIMIT ?", (limit,)).fetchall():
        files = c.execute("SELECT path,mtime FROM files WHERE sha256=? AND status!='deleted' ORDER BY mtime DESC", (sha,)).fetchall()
        out.append({"kind": "동일 내용", "size": size or 0, "files": files})
    for name, size, n in c.execute(
            "SELECT name,size,COUNT(*) FROM files WHERE status!='deleted' AND sha256 IS NULL AND size>0 "
            "GROUP BY name,size HAVING COUNT(*)>1 ORDER BY (COUNT(*)-1)*size DESC LIMIT ?", (limit,)).fetchall():
        files = c.execute("SELECT path,mtime FROM files WHERE name=? AND size=? AND sha256 IS NULL AND status!='deleted' "
                          "ORDER BY mtime DESC", (name, size)).fetchall()
        out.append({"kind": "이름·크기 동일(내용 미확인)", "size": size or 0, "files": files})
    out.sort(key=lambda g: -(len(g["files"]) - 1) * g["size"])
    return out[:limit]


def version_groups(core, limit: int = 300) -> list[list[tuple]]:
    """Files that look like versions of one document (same normalized name + extension).
    -> [[(path, mtime, size), ...newest first], ...]"""
    rows = core.conn().execute("SELECT name,path,mtime,size FROM files WHERE status!='deleted'").fetchall()
    groups: dict[tuple, list] = {}
    for name, path, mtime, size in rows:
        k = (norm_stem(name), os.path.splitext(name)[1].lower())
        if len(k[0]) >= 2:
            groups.setdefault(k, []).append((path, mtime or 0, size or 0, name))
    out = []
    for g in groups.values():
        if len(g) >= 2 and len({x[3].lower() for x in g}) >= 2:      # different names => versions (same name = duplicates)
            g.sort(key=lambda x: -x[1])
            out.append([x[:3] for x in g])
    out.sort(key=lambda g: (-len(g), -g[0][1]))
    return out[:limit]


def versions_of(core, path: str, limit: int = 30) -> list[tuple]:
    """Other versions/copies of this file: [(path, mtime, size)] newest first (includes the file itself)."""
    name = os.path.basename(path)
    key = (norm_stem(name), os.path.splitext(name)[1].lower())
    if len(key[0]) < 2:
        return []
    like = "%" + key[0][:6].replace("%", "").replace("_", "") + "%"
    out = []
    for p, m, s in core.conn().execute(
            "SELECT path,mtime,size FROM files WHERE status!='deleted' AND ext=? AND name LIKE ? LIMIT 3000", (key[1], like)):
        if norm_stem(os.path.basename(p)) == key[0]:
            out.append((p, m or 0, s or 0))
    out.sort(key=lambda x: -x[1])
    return out[:limit]
