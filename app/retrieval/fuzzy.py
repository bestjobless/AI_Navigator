"""Choseong (initial-consonant) + typo-tolerant file-name matching. Pure Python, in-memory name index.

Query words:
  * all initial consonants (e.g. "ㅂㄱㅅ")  -> substring match on each name's choseong string
  * anything else                            -> jamo-level substring / approximate-substring match
                                                (edit distance on decomposed jamo, so one wrong vowel or
                                                final consonant counts as ONE typo, not a whole syllable)
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass

from ..database.db import SEARCHABLE

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
_CONS = set("ㄱㄲㄳㄴㄵㄶㄷㄸㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅃㅄㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")
_CHO_ONLY = re.compile("^[ㄱ-ㅎ]+$")
_DROP = re.compile(r"[\s_\-.,()\[\]{}'\"!@#$%^&+=~`;:]+")


def is_choseong(word: str) -> bool:
    return bool(_CHO_ONLY.match(word))


def to_jamo(s: str) -> str:
    """Decompose Hangul syllables to compatibility jamo; lower-case the rest; drop spaces/punctuation."""
    out = []
    for ch in _DROP.sub("", s.lower()):
        o = ord(ch) - 0xAC00
        if 0 <= o < 11172:
            out.append(CHO[o // 588])
            out.append(JUNG[(o % 588) // 28])
            if o % 28:
                out.append(JONG[o % 28])
        else:
            out.append(ch)
    return "".join(out)


def to_choseong(s: str) -> str:
    out = []
    for ch in _DROP.sub("", s.lower()):
        o = ord(ch) - 0xAC00
        if 0 <= o < 11172:
            out.append(CHO[o // 588])
        elif ch in _CONS or ch.isalnum():
            out.append(ch)
    return "".join(out)


def max_typos(n: int) -> int:
    """Allowed jamo edits for a query word of n jamo."""
    return 0 if n <= 3 else 1 if n <= 7 else 2 if n <= 12 else 3


def approx_dist(q: str, t: str, k: int) -> int | None:
    """Smallest edit distance between q and ANY substring of t (Sellers). None if > k."""
    m = len(q)
    if m == 0:
        return 0
    col = list(range(m + 1))
    prev2 = col
    best = col[m]
    last = ""
    for ch in t:
        prev, col = col, [0]
        for i in range(1, m + 1):
            v = min(prev[i] + 1, col[i - 1] + 1, prev[i - 1] + (q[i - 1] != ch))
            if i > 1 and ch == q[i - 2] and last == q[i - 1]:      # swapped neighbours count as one typo
                v = min(v, prev2[i - 2] + 1)
            col.append(v)
        prev2, last = prev, ch
        if col[m] < best:
            best = col[m]
            if best == 0:
                break
    return best if best <= k else None


def _mask(s: str) -> int:
    m = 0
    for ch in set(s):
        m |= 1 << (ord(ch) % 61)
    return m


@dataclass
class Entry:
    fid: int
    name: str
    path: str
    mtime: float
    size: int
    status: str
    cho: str
    jamo: str
    mask: int


class NameIndex:
    """All searchable file names in memory. Rebuilt when the files table changes (cheap signature) or after TTL."""
    TTL = 30.0

    def __init__(self, core):
        self.core = core
        self.entries: list[Entry] = []
        self.sig = None
        self.built = 0.0
        self.lock = threading.Lock()

    def _signature(self, c):
        return c.execute("SELECT count(*), coalesce(max(id),0), coalesce(max(mtime),0) FROM files").fetchone()

    def ensure(self):
        c = self.core.conn()
        with self.lock:
            sig = self._signature(c)
            if self.sig == sig and time.time() - self.built < self.TTL:
                return
            ph = ",".join("?" * len(SEARCHABLE))
            ents = []
            for fid, name, path, mt, sz, st in c.execute(
                    f"SELECT id,name,path,mtime,size,status FROM files WHERE status IN ({ph})", SEARCHABLE):
                j = to_jamo(name)
                ents.append(Entry(fid, name, path, mt or 0, sz or 0, st, to_choseong(name), j, _mask(j)))
            self.entries, self.sig, self.built = ents, sig, time.time()

    def find(self, q: str, limit: int = 50, accept=None) -> list[tuple[Entry, float, bool]]:
        """Return [(entry, cost, typo_used)] best first. accept(entry)->bool applies filters before scoring."""
        words = [w for w in re.split(r"\s+", q.strip()) if w]
        if not words:
            return []
        self.ensure()
        plans = []
        for w in words:
            if is_choseong(w):
                plans.append(("cho", w, 0))
            else:
                j = to_jamo(w)
                if not j:
                    continue
                plans.append(("jamo", j, max_typos(len(j)), _mask(j)))
        if not plans:
            return []
        out = []
        for e in self.entries:
            cost, typo, ok = 0.0, False, True
            for p in plans:
                if p[0] == "cho":
                    pos = e.cho.find(p[1])
                    if pos < 0:
                        ok = False
                        break
                    cost += 0.01 * min(pos, 50)
                    continue
                _, j, k, qm = p
                pos = e.jamo.find(j)
                if pos >= 0:
                    cost += 0.01 * min(pos, 50)
                    continue
                if k == 0 or (qm & ~e.mask).bit_count() > k:      # cheap necessary condition
                    ok = False
                    break
                d = approx_dist(j, e.jamo, k)
                if d is None:
                    ok = False
                    break
                cost += d
                typo = True
            if not ok or (accept and not accept(e)):
                continue
            out.append((e, cost + 0.0001 * len(e.name), typo))
        out.sort(key=lambda x: x[1])
        return [(e, c, t) for e, c, t in out[:limit]]
