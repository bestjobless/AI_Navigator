"""Dispatch by extension. Unsupported/failed files raise ParseError."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .base import NoContent, ParseError, Parsed, Segment
from .quality import preflight

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def parse(path: str, settings) -> Parsed:
    ext = os.path.splitext(path)[1].lower()
    preflight(path, ext)
    fn = {
        ".pdf": _pdf, ".docx": _docx, ".pptx": _pptx, ".hwpx": _hwpx,
        ".xlsx": _xlsx, ".xlsm": _xlsx, ".xls": _xlsx,
        ".csv": _csv,
        ".hwp": _hwp,
        ".png": _image, ".jpg": _image, ".jpeg": _image, ".bmp": _image, ".tif": _image, ".tiff": _image,
    }.get(ext, _text)
    return fn(path, settings)


# ---- plain text -----------------------------------------------------------
def _read_text(path: str, limit_kb: int = 0) -> str:
    """limit_kb > 0: read only the head of big files (logs). A cut multi-byte tail is dropped, not an error."""
    with open(path, "rb") as f:
        raw = f.read(limit_kb * 1024 + 4) if limit_kb else f.read()
    cut = bool(limit_kb) and len(raw) > limit_kb * 1024
    if cut:
        raw = raw[:limit_kb * 1024]
    for enc in ("utf-8-sig", "utf-16", "cp949"):
        try:
            return raw.decode(enc, errors="ignore" if cut else "strict")
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _text(path, s) -> Parsed:
    t = _read_text(path, s.max_text_read_kb)
    return Parsed(segments=[Segment("본문", t)] if t.strip() else [])


def _csv(path, s) -> Parsed:
    t = _read_text(path, s.max_text_read_kb)
    return Parsed(segments=[Segment("표", t, table=True)] if t.strip() else [])


# ---- PDF ------------------------------------------------------------------
_OK_CHAR = re.compile(r"[가-힣A-Za-z0-9\s.,:;()\[\]/\-_%&+*#@!?'\"~·•○●※→=<>|]")


def _good(text: str) -> bool:
    """False for empty text or mojibake from unsupported CJK font encodings."""
    text = text.strip()
    if len(text) < 10:
        return False
    return sum(1 for c in text if _OK_CHAR.match(c)) / len(text) >= 0.7


def _pdf_text_pages(path) -> list[str]:
    try:  # PDFium handles CJK encodings (e.g. KSCms-UHC) that pypdf garbles
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(path)
        try:
            return [(pg.get_textpage().get_text_range() or "").strip() for pg in pdf]
        finally:
            pdf.close()
    except Exception:
        from pypdf import PdfReader
        r = PdfReader(path)
        if r.is_encrypted and not r.decrypt(""):
            raise ParseError("암호화된 PDF")
        return [(p.extract_text() or "").strip() for p in r.pages]


def _pdf(path, s) -> Parsed:
    try:
        pages = _pdf_text_pages(path)
        if not any(_good(t) for t in pages):  # retry with pypdf before OCR
            from pypdf import PdfReader
            r = PdfReader(path)
            if not r.is_encrypted:
                alt = [(p.extract_text() or "").strip() for p in r.pages]
                pages = [a if _good(a) and not _good(b) else b for a, b in zip(alt, pages)]
    except ParseError:
        raise
    except Exception as e:
        raise ParseError(f"PDF 파싱 실패: {e}")
    bad = [i for i, t in enumerate(pages) if not _good(t)]
    note = ""
    if bad and s.ocr_enabled:
        from . import ocr
        if ocr.available(s):
            try:
                for pno, text in ocr.ocr_pdf_pages(s, path, s.ocr_max_pages):
                    if not _good(pages[pno - 1]) and text.strip():
                        pages[pno - 1] = text.strip()
            except Exception as e:
                note = f"OCR 실패: {e}"
        else:
            note = "OCR 엔진 없음"
    segs = [Segment(f"p.{i}", t) for i, t in enumerate(pages, 1) if t and (_good(t) or len(t) >= 10 and not note)]
    if not segs:
        raise NoContent(note or "텍스트 없음(스캔 PDF 추정): OCR 비활성")
    return Parsed(segments=segs)


def _image(path, s) -> Parsed:
    if not s.ocr_enabled:
        raise NoContent("OCR 비활성")
    from . import ocr
    if not ocr.available(s):
        raise NoContent("OCR 엔진 없음")
    try:
        text = ocr.ocr_image_file(s, path)
    except Exception as e:
        raise NoContent(f"이미지 열기/OCR 실패({type(e).__name__})")
    if not text.strip():
        raise NoContent("이미지에서 글자 인식 안 됨")
    return Parsed(segments=[Segment("이미지", text)])


# ---- DOCX -----------------------------------------------------------------
def _docx(path, s) -> Parsed:
    import docx
    try:
        d = docx.Document(path)
    except Exception as e:
        raise ParseError(f"DOCX 열기 실패: {e}")
    segs, cur_head, buf = [], "본문", []

    def flush():
        if buf:
            segs.append(Segment(cur_head, "\n".join(buf)))
            buf.clear()

    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        if (p.style.name or "").lower().startswith(("heading", "제목")):
            flush()
            cur_head = t[:60]
        buf.append(t)
    flush()
    for i, tb in enumerate(d.tables, 1):
        rows = []
        for row in tb.rows:
            cells, prev = [], None
            for c in row.cells:
                if c._tc is prev:  # merged cell repeats
                    continue
                prev = c._tc
                cells.append(c.text.replace("\n", " ").strip())
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            segs.append(Segment(f"표 {i}", "\n".join(rows), table=True))
    return Parsed(title=d.core_properties.title or "", segments=segs)


# ---- PPTX -----------------------------------------------------------------
def _pptx(path, s) -> Parsed:
    from pptx import Presentation
    try:
        prs = Presentation(path)
    except Exception as e:
        raise ParseError(f"PPTX 열기 실패: {e}")
    segs = []
    for n, slide in enumerate(prs.slides, 1):
        parts = []

        def walk(shapes):
            for sh in shapes:
                if sh.shape_type == 6:  # group
                    walk(sh.shapes)
                    continue
                if sh.has_text_frame:
                    t = sh.text_frame.text.strip()
                    if t:
                        parts.append(t)
                if getattr(sh, "has_table", False) and sh.has_table:
                    for row in sh.table.rows:
                        parts.append(" | ".join(c.text.strip() for c in row.cells))
        walk(slide.shapes)
        if slide.has_notes_slide:
            nt = slide.notes_slide.notes_text_frame.text.strip()
            if nt:
                parts.append("[노트] " + nt)
        if parts:
            segs.append(Segment(f"슬라이드 {n}", "\n".join(parts), atomic=True))
    return Parsed(segments=segs)


# ---- HWPX -----------------------------------------------------------------
def _hwpx(path, s) -> Parsed:
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:
        raise ParseError(f"HWPX 열기 실패: {e}")
    names = sorted((n for n in z.namelist() if re.search(r"Contents/section\d+\.xml$", n)),
                   key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    if not names:
        raise ParseError("HWPX 섹션 없음(암호화/손상 가능)")
    segs = []
    for i, n in enumerate(names, 1):
        paras, cur = [], []
        for ev, el in ET.iterparse(z.open(n), events=("end",)):
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "t" and el.text:
                cur.append(el.text)
            elif tag == "p":
                line = "".join(cur).strip()
                if line:
                    paras.append(line)
                cur = []
                el.clear()
        if paras:
            segs.append(Segment(f"섹션 {i}", "\n".join(paras)))
    return Parsed(segments=segs)


def _hwp(path, s) -> Parsed:
    raise NoContent("HWP 미지원: 승인된 한컴 변환 도구로 HWPX/PDF 변환 필요")


# ---- XLSX via xlwings (separate process) ----------------------------------
def excel_installed() -> bool:
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Excel.Application"))
        return True
    except Exception:
        return False


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                   capture_output=True, creationflags=0x08000000)


def _xlsx(path, s) -> Parsed:
    if not excel_installed():
        raise ParseError("Microsoft Excel 미설치: xlwings 사용 불가")
    tmp = tempfile.mkdtemp(prefix="lan_xl_")
    out, pidf = os.path.join(tmp, "out.json"), os.path.join(tmp, "pid.txt")
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--xlsx-worker", path, out, pidf]
    else:
        cmd = [sys.executable, "-m", "app.main", "--xlsx-worker", path, out, pidf]
    p = subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, creationflags=0x08000000)
    try:
        _, err = p.communicate(timeout=s.excel_timeout_sec)
    except subprocess.TimeoutExpired:
        for pid in (p.pid, _read_pid(pidf)):
            if pid:
                _kill_tree(pid)
        raise ParseError(f"Excel 처리 시간 초과({s.excel_timeout_sec}s): 암호/대화상자 가능")
    if p.returncode != 0 or not os.path.exists(out):
        pid = _read_pid(pidf)
        if pid:
            _kill_tree(pid)
        msg = (err or b"").decode("utf-8", "replace").strip().splitlines()
        raise ParseError("Excel 읽기 실패: " + (msg[-1] if msg else f"exit {p.returncode}"))
    data = json.load(open(out, encoding="utf-8"))
    segs = [Segment(f"시트 {sh['name']}", "\n".join(sh["lines"]), table=True) for sh in data["sheets"]]
    try:
        for f in (out, pidf):
            if os.path.exists(f):
                os.remove(f)
        os.rmdir(tmp)
    except OSError:
        pass
    return Parsed(segments=segs)


def _read_pid(pidf: str) -> int | None:
    try:
        return int(open(pidf).read().strip())
    except Exception:
        return None
