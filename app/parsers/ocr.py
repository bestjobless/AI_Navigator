"""Offline OCR. Engine 1: Windows built-in OCR (Windows.Media.Ocr, needs ko language pack).
Fallback: local Ollama vision model (settings.ocr_vision_model). No network beyond 127.0.0.1."""
from __future__ import annotations

import asyncio
import base64
import io
import logging

log = logging.getLogger("ocr")
_engine = None
_engine_tried = False


def _win_engine():
    global _engine, _engine_tried
    if _engine_tried:
        return _engine
    _engine_tried = True
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        for tag in ("ko", "ko-KR"):
            lang = Language(tag)
            if OcrEngine.is_language_supported(lang):
                _engine = OcrEngine.try_create_from_language(lang)
                break
        if _engine is None:
            _engine = OcrEngine.try_create_from_user_profile_languages()
    except Exception as e:
        log.warning("Windows OCR unavailable: %s", e)
        _engine = None
    return _engine


async def _win_ocr_async(png: bytes) -> str:
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream
    stream = InMemoryRandomAccessStream()
    w = DataWriter(stream)
    w.write_bytes(png)
    await w.store_async()
    stream.seek(0)
    dec = await BitmapDecoder.create_async(stream)
    bmp = await dec.get_software_bitmap_async()
    res = await _win_engine().recognize_async(bmp)
    return "\n".join(line.text for line in res.lines)


def _win_ocr(png: bytes) -> str:
    return asyncio.run(_win_ocr_async(png))


def _vision_ocr(core_settings, png: bytes) -> str:
    import requests
    s = requests.Session()
    s.trust_env = False
    r = s.post(core_settings.ollama_url.rstrip("/") + "/api/chat", json={
        "model": core_settings.ocr_vision_model, "stream": False, "think": False,
        "messages": [{"role": "user", "content": "이 이미지의 모든 글자를 그대로 옮겨 적으세요. 설명 없이 텍스트만 출력.",
                      "images": [base64.b64encode(png).decode()]}],
        "options": {"temperature": 0},
    }, timeout=600)
    r.raise_for_status()
    return r.json()["message"]["content"].strip()


def available(settings) -> str | None:
    """Name of the engine that will be used, or None."""
    if _win_engine() is not None:
        return "windows"
    if settings.ocr_vision_model:
        return "vision"
    return None


def ocr_png(settings, png: bytes) -> str:
    if _win_engine() is not None:
        return _win_ocr(png).strip()
    if settings.ocr_vision_model:
        return _vision_ocr(settings, png)
    raise RuntimeError("OCR 엔진 없음(Windows 한국어 OCR 언어팩 또는 비전 모델 필요)")


def ocr_image_file(settings, path: str) -> str:
    from PIL import Image
    img = Image.open(path).convert("RGB")
    img.thumbnail((4000, 4000))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return ocr_png(settings, buf.getvalue())


def ocr_pdf_pages(settings, path: str, max_pages: int = 200):
    """yield (page_no, text) for each page by rasterizing with pypdfium2 at ~200dpi."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    try:
        for i in range(min(len(pdf), max_pages)):
            img = pdf[i].render(scale=2.8).to_pil().convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "PNG")
            yield i + 1, ocr_png(settings, buf.getvalue())
    finally:
        pdf.close()
