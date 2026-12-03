"""Document quality: classify why a file has no extractable content, and cheap pre-flight checks before parsing."""
from __future__ import annotations

import os

from .base import ParseError

CATEGORIES = ["암호화/보호", "손상", "OCR 실패/글자 없음", "미지원 형식", "크기 초과", "시간 초과", "기타"]

_RULES = [
    ("시간 초과", ("시간 초과", "timeout")),
    ("암호화/보호", ("암호", "비밀번호", "보안 정책", "password", "encrypt", "protected")),
    ("크기 초과", ("크기",)),
    ("미지원 형식", ("미지원", "미설치")),
    ("OCR 실패/글자 없음", ("ocr", "글자", "텍스트 없음")),
    ("손상", ("손상", "파싱 실패", "열기 실패", "읽기 실패", "stream has ended", "badzip", "not a zip", "eof", "섹션 없음",
              "cannot identify", "올바른")),
]


def classify(error: str | None) -> str:
    e = (error or "").lower()
    for cat, keys in _RULES:
        if any(k in e for k in keys):
            return cat
    return "기타"


_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_OOXML = {".docx", ".pptx", ".xlsx", ".xlsm", ".hwpx"}


def preflight(path: str, ext: str) -> None:
    """Raise ParseError with a classifiable message for empty / encrypted / not-really-Office files (reads 8 bytes)."""
    try:
        size = os.path.getsize(path)
        if size == 0:
            raise ParseError("손상: 빈 파일(0바이트)")
        if ext in _OOXML:
            with open(path, "rb") as f:
                head = f.read(8)
            if head.startswith(_OLE):                 # OOXML saved with a password is an OLE container, not a zip
                raise ParseError("암호화/보호된 문서(비밀번호 필요)")
            if not head.startswith(b"PK"):
                raise ParseError("손상: 올바른 Office 파일이 아님")
    except OSError:
        raise
