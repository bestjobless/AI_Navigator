"""Light natural-language query parsing for AI search: Korean date phrases -> mtime range, filler words removed.
e.g. "작년에 작성한 차량 테스트 관련 보고서 찾아줘" -> ("차량 테스트 관련 보고서", since=2025-01-01, until=2025-12-31 23:59:59)
"""
from __future__ import annotations

import datetime as dt
import re

_FILLER = re.compile(r"(찾아\s?줘|찾아\s?봐|찾아\s?주세요|찾아|알려\s?줘|알려\s?주세요|보여\s?줘|보여\s?주세요|해\s?줘|"
                     r"있어\??|어디\s?있어\??|어디\s?에\s?있어\??|주세요|작성한|만든|생성한|수정한|올린)")


def _ts(d: dt.datetime) -> float:
    return d.timestamp()


def _year(y: int):
    return _ts(dt.datetime(y, 1, 1)), _ts(dt.datetime(y, 12, 31, 23, 59, 59))


def _month(y: int, m: int):
    start = dt.datetime(y, m, 1)
    end = (dt.datetime(y + (m == 12), (m % 12) + 1, 1) - dt.timedelta(seconds=1))
    return _ts(start), _ts(end)


def parse(q: str, now: dt.datetime | None = None):
    """-> (clean_query, {'since':..,'until':..} or {}, note or '')"""
    now = now or dt.datetime.now()
    since = until = None
    note = ""
    s = q

    def take(pat, fn):
        nonlocal s, since, until, note
        m = re.search(pat, s)
        if m and since is None:
            since, until, note = fn(m)
            s = s[:m.start()] + " " + s[m.end():]

    y = now.year
    take(r"재작년", lambda m: (*_year(y - 2), f"{y - 2}년"))
    take(r"작년|지난해|전년도?", lambda m: (*_year(y - 1), f"{y - 1}년"))
    take(r"올해|금년|올 해", lambda m: (*_year(y), f"{y}년"))
    take(r"(\d{4})\s?년\s?(\d{1,2})\s?월", lambda m: (*_month(int(m[1]), int(m[2])), f"{m[1]}년 {m[2]}월"))
    take(r"(\d{4})\s?년", lambda m: (*_year(int(m[1])), f"{m[1]}년"))
    pm = (now.replace(day=1) - dt.timedelta(days=1))
    take(r"지난\s?달|저번\s?달|전월", lambda m: (*_month(pm.year, pm.month), f"{pm.year}년 {pm.month}월"))
    take(r"이번\s?달|금월", lambda m: (*_month(now.year, now.month), f"{now.year}년 {now.month}월"))
    mon = now.replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(days=now.weekday())
    take(r"지난\s?주|저번\s?주", lambda m: (_ts(mon - dt.timedelta(days=7)), _ts(mon - dt.timedelta(seconds=1)), "지난주"))
    take(r"이번\s?주", lambda m: (_ts(mon), _ts(now), "이번 주"))
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    take(r"어제", lambda m: (_ts(today - dt.timedelta(days=1)), _ts(today - dt.timedelta(seconds=1)), "어제"))
    take(r"오늘", lambda m: (_ts(today), _ts(now), "오늘"))

    def recent(m):
        n, unit = int(m[1]), m[2]
        days = {"일": 1, "주": 7, "개월": 30, "달": 30, "년": 365}[unit] * n
        return _ts(now - dt.timedelta(days=days)), _ts(now), f"최근 {n}{unit}"
    take(r"최근\s?(\d+)\s?(일|주|개월|달|년)", recent)

    clean = _FILLER.sub(" ", s)
    clean = re.sub(r"[?!.,]+", " ", clean)
    clean = re.sub(r"(에|의|을|를)\s+(?=\s|$)", " ", clean)   # dangling particles left by the removed phrase
    clean = re.sub(r"\s+", " ", clean).strip()
    clean = re.sub(r"^(에|의|을|를|은|는|이|가)\s+", "", clean)
    flt = {}
    if since is not None:
        flt = {"since": since, "until": until}
    return (clean or q.strip()), flt, (f"수정일 {note} 필터 적용" if note else "")
