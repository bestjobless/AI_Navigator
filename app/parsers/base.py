from __future__ import annotations

from dataclasses import dataclass, field


class ParseError(Exception):
    pass


class NoContent(ParseError):
    """Not a failure: file stays searchable by name/folder but has no extractable text (or is unsupported)."""


@dataclass
class Segment:
    location: str          # "p.3", "슬라이드 2", "시트 Sheet1", "섹션 1" ...
    text: str
    table: bool = False    # first line = header, repeated in each chunk
    atomic: bool = False   # keep as one chunk if reasonably small (slides)


@dataclass
class Parsed:
    title: str = ""
    segments: list = field(default_factory=list)
