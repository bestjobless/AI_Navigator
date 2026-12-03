"""Kiwi-based tokenization for SQLite FTS5 (unicode61 cannot split Korean particles)."""
from __future__ import annotations

import re
import threading
from functools import lru_cache

_kiwi = None
_lock = threading.Lock()
_TAGS = ("NNG", "NNP", "NR", "XR", "SL", "SN", "SH")
_WORD = re.compile(r"\w+", re.U)
_ASCII = re.compile(r"[A-Za-z0-9]+")
_HANGUL = re.compile(r"[가-힣]")


def _nouns(text: str) -> list[str]:
    global _kiwi
    with _lock:
        if _kiwi is None:
            from kiwipiepy import Kiwi
            _kiwi = Kiwi()
        toks = _kiwi.tokenize(text)
    return [t.form.lower() for t in toks if t.tag.startswith(_TAGS)]


def doc_tokens(text: str) -> str:
    """Space-joined tokens stored in FTS: Kiwi nouns + all raw words."""
    text = text[:200_000]
    out: list[str] = []
    if _HANGUL.search(text):
        out += _nouns(text)
    out += [w.lower() for w in _WORD.findall(text)]
    return " ".join(out)


@lru_cache(maxsize=512)
def _query_tokens(q: str, limit: int) -> tuple:
    out: list[str] = []
    if _HANGUL.search(q):
        out += _nouns(q)
    out += [w.lower() for w in _ASCII.findall(q)]
    if not out:
        out = [w.lower() for w in _WORD.findall(q)]
    seen, res = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            res.append(t)
    return tuple(res[:limit])


def query_tokens(q: str, limit: int = 12) -> list[str]:
    return list(_query_tokens(q, limit))


def fts_query(tokens: list[str]) -> str:
    return " OR ".join('"%s"' % t.replace('"', "") for t in tokens if t)
