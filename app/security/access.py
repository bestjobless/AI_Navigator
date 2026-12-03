"""Windows file permission check + sensitive-data masking."""
from __future__ import annotations

import os
import re
import time


_cache: dict[str, tuple[float, bool]] = {}
_TTL = 60.0


def can_read(path: str) -> bool:
    """Real open test (os.access ignores NTFS ACLs on Windows). Result cached 60s: repeated searches on a slow
    network drive would otherwise pay one open() per hit every time."""
    now = time.time()
    hit = _cache.get(path)
    if hit and now - hit[0] < _TTL:
        return hit[1]
    ok = _can_read(path)
    if len(_cache) > 5000:
        _cache.clear()
    _cache[path] = (now, ok)
    return ok


def _can_read(path: str) -> bool:
    try:
        if os.path.isdir(path):
            os.listdir(path)
        else:
            with open(path, "rb"):
                pass
        return True
    except OSError:
        return False


_RRN = re.compile(r"\b\d{6}-?[1-4]\d{6}\b")
_CARD = re.compile(r"\b(?:\d{4}[- ]){3}\d{4}\b")


def mask_sensitive(text: str) -> str:
    text = _RRN.sub(lambda m: m.group(0)[:6] + "-*******", text)
    return _CARD.sub("****-****-****-****", text)
