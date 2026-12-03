"""Segments -> chunks keeping location. ~900 chars, 12% overlap; tables repeat header."""
from __future__ import annotations


def _split(text: str, max_chars: int, overlap: float) -> list[str]:
    ov = int(max_chars * overlap)
    out, cur = [], ""
    for p in (x.strip() for x in text.split("\n")):
        if not p:
            continue
        while len(p) > max_chars:
            if cur:
                out.append(cur)
                cur = ""
            out.append(p[:max_chars])
            p = p[max_chars - ov:]
        if cur and len(cur) + len(p) + 1 > max_chars:
            out.append(cur)
            tail = cur[-ov:] if ov else ""
            cur = f"{tail}\n{p}" if tail else p
        else:
            cur = f"{cur}\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


def _split_table(text: str, max_chars: int) -> list[str]:
    lines = [l for l in text.split("\n") if l.strip()]
    if not lines:
        return []
    header, rows = lines[0][:300], lines[1:]
    if not rows:
        return [header]
    out, cur = [], []
    size = len(header)
    for r in rows:
        r = r[:max_chars]
        if cur and size + len(r) + 1 > max_chars:
            out.append(header + "\n" + "\n".join(cur))
            cur, size = [], len(header)
        cur.append(r)
        size += len(r) + 1
    if cur:
        out.append(header + "\n" + "\n".join(cur))
    return out


def chunk_segments(segments, max_chars: int = 900, overlap: float = 0.12):
    """-> list[(location, text)]"""
    res = []
    for seg in segments:
        if seg.table:
            parts = _split_table(seg.text, max_chars)
        elif seg.atomic and len(seg.text) <= max_chars * 5 // 3:
            parts = [seg.text.strip()]
        else:
            parts = _split(seg.text, max_chars, overlap)
        res += [(seg.location, p) for p in parts if p.strip()]
    return res
