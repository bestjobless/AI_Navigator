"""Document preview: PDF page image with search-term highlight, image files, content excerpts, jump to relevant page."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

from ..database.userdata import is_favorite, toggle_favorite
from .common import esc, fmt_size, fmt_time, open_folder, open_path

IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff"}
HL_TAG = '<span style="background-color:#7a5c00;color:#ffffff;">{}</span>'


def query_words(q: str) -> list[str]:
    return sorted({w for w in re.split(r"\s+", q or "") if len(w) >= 2}, key=len, reverse=True)


def highlight(esc_text: str, words: list[str]) -> str:
    if not words:
        return esc_text
    pat = re.compile("(" + "|".join(re.escape(esc(w)) for w in words) + ")", re.I)
    return pat.sub(lambda m: HL_TAG.format(m.group(1)), esc_text)


class PreviewPane(QWidget):
    related = Signal(int)          # file_id
    history = Signal(str)          # path
    favorites_changed = Signal()

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.hit = None
        self.query = ""
        self.doc = None
        self.page = 0
        self.npages = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.head = QLabel("파일을 선택하면 미리보기가 표시됩니다")
        self.head.setWordWrap(True)
        self.head.setTextFormat(Qt.RichText)
        lay.addWidget(self.head)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.btns = {}
        for key, text, fn in (("open", "열기", self._open), ("folder", "폴더", self._folder), ("copy", "경로 복사", self._copy),
                              ("rel", "연관 문서", lambda: self.hit and self.related.emit(self.hit.file_id)),
                              ("ver", "버전·이력", lambda: self.hit and self.history.emit(self.hit.path))):
            b = QPushButton(text)
            b.setObjectName("ghost")
            b.clicked.connect(fn)
            row.addWidget(b)
            self.btns[key] = b
        self.star = QPushButton("★")
        self.star.setObjectName("star")
        self.star.setCheckable(True)
        self.star.setToolTip("즐겨찾기")
        self.star.clicked.connect(self._toggle_star)
        row.addWidget(self.star)
        row.addStretch(1)
        lay.addLayout(row)

        self.split = QSplitter(Qt.Vertical)
        self.pagebox = QWidget()
        pv = QVBoxLayout(self.pagebox)
        pv.setContentsMargins(0, 0, 0, 0)
        nav = QHBoxLayout()
        self.prev = QPushButton("◀")
        self.next = QPushButton("▶")
        self.prev.setFixedWidth(36)
        self.next.setFixedWidth(36)
        self.prev.clicked.connect(lambda: self.goto(self.page - 1))
        self.next.clicked.connect(lambda: self.goto(self.page + 1))
        self.pg_lbl = QLabel("")
        nav.addWidget(self.prev)
        nav.addWidget(self.pg_lbl)
        nav.addWidget(self.next)
        nav.addStretch(1)
        pv.addLayout(nav)
        self.img = QLabel()
        self.img.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.img)
        pv.addWidget(self.scroll, 1)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.document().setDefaultStyleSheet("a { color: #58a6ff; }")
        self.text.anchorClicked.connect(self._link)
        self.split.addWidget(self.pagebox)
        self.split.addWidget(self.text)
        self.split.setSizes([380, 220])
        lay.addWidget(self.split, 1)
        self.pagebox.hide()
        self._enable(False)

    # ---- actions
    def _enable(self, on: bool):
        for b in self.btns.values():
            b.setEnabled(on)
        self.star.setEnabled(on)

    def _open(self):
        if self.hit:
            try:
                open_path(self.hit.path)
            except OSError as e:
                QMessageBox.warning(self, "열기 실패", str(e))

    def _folder(self):
        if self.hit:
            open_folder(self.hit.path)

    def _copy(self):
        if self.hit:
            QGuiApplication.clipboard().setText(self.hit.path)

    def _toggle_star(self):
        if self.hit:
            toggle_favorite(self.core.conn(), self.hit.path, "file")
            self.favorites_changed.emit()

    def _link(self, url):
        s = url.toString()
        if s.startswith("page:"):
            self.goto(int(s[5:]) - 1)

    # ---- show
    def clear(self):
        self._close_doc()
        self.hit = None
        self.head.setText("파일을 선택하면 미리보기가 표시됩니다")
        self.text.clear()
        self.pagebox.hide()
        self._enable(False)

    def _close_doc(self):
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception:
                pass
        self.doc, self.page, self.npages = None, 0, 0

    def show_hit(self, hit, query: str, page: int | None = None):
        self._close_doc()
        self.hit, self.query = hit, query
        self._enable(True)
        self.star.setChecked(is_favorite(self.core.conn(), hit.path))
        words = query_words(query)
        info = f"<b style='font-size:14px'>{highlight(esc(hit.name), words)}</b><br><span style='color:#7f93ad'>{esc(hit.path)}<br>" \
               f"수정 {fmt_time(hit.mtime)} · {fmt_size(hit.size)}</span>"
        self.head.setText(info)

        # snippets (content hits) or the document's leading text
        html = ""
        first_page = None
        for loc, t in hit.snippets:
            m = re.match(r"p\.(\d+)", loc or "")
            link = f" <a href='page:{m[1]}'>이 페이지로 이동</a>" if m and hit.path.lower().endswith(".pdf") else ""
            if m and first_page is None:
                first_page = int(m[1]) - 1
            body = highlight(esc(t[:700]), words).replace(chr(10), "<br>")
            html += f"<p><b>[{esc(loc)}]</b>{link}<br>{body}</p><hr>"
        if not html:
            rows = self.core.conn().execute("SELECT location,text FROM chunks WHERE file_id=? ORDER BY idx LIMIT 3", (hit.file_id,)).fetchall()
            for loc, t in rows:
                body = highlight(esc(t[:600]), words).replace(chr(10), "<br>")
                html += f"<p><b>[{esc(loc)}]</b><br>{body}</p><hr>"
            if rows:
                html = "<p style='color:#7f93ad'>내용 일부</p>" + html
        if not html:
            note = {"error": "내용 색인 실패 파일(파일명으로만 검색됨)", "pending": "내용 색인 대기 중",
                    "meta": "파일명만 색인된 파일(내용 없음/미지원)"}.get(hit.status, "내용 정보 없음")
            html = f"<p style='color:#7f93ad'>{note}</p>"
        self.text.setHtml(html)

        ext = os.path.splitext(hit.path)[1].lower()
        self.pagebox.hide()
        if ext == ".pdf":
            self._open_pdf(hit.path, (page - 1) if page else (first_page or 0))
        elif ext in IMG_EXTS:
            pm = QPixmap(hit.path)
            if not pm.isNull():
                self.pagebox.show()
                self.prev.hide(); self.next.hide(); self.pg_lbl.setText(f"{pm.width()}x{pm.height()}")
                self.img.setPixmap(pm.scaledToWidth(min(pm.width(), 520), Qt.SmoothTransformation))

    def _open_pdf(self, path, page):
        try:
            import pypdfium2 as pdfium
            self.doc = pdfium.PdfDocument(path)
            self.npages = len(self.doc)
        except Exception as e:
            self.doc = None
            self.text.append(f"<p style='color:#c77'>PDF 미리보기 불가: {esc(str(e))[:120]}</p>")
            return
        self.prev.show(); self.next.show()
        self.pagebox.show()
        self.goto(page)

    def goto(self, i: int):
        if self.doc is None or not self.npages:
            return
        self.page = max(0, min(i, self.npages - 1))
        self.pg_lbl.setText(f"{self.page + 1} / {self.npages} 페이지")
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled(self.page < self.npages - 1)
        try:
            self.img.setPixmap(self._render(self.page))
        except Exception as e:
            self.img.setText(f"페이지 렌더링 실패: {e}")

    def _render(self, i: int) -> QPixmap:
        scale = 1.2
        page = self.doc[i]
        pil = page.render(scale=scale).to_pil().convert("RGB")
        qimg = QImage(pil.tobytes("raw", "RGB"), pil.width, pil.height, pil.width * 3, QImage.Format_RGB888).copy()
        pm = QPixmap.fromImage(qimg)
        words = query_words(self.query)
        if words:
            try:
                tp = page.get_textpage()
                h = page.get_height()
                p = QPainter(pm)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 200, 0, 110))
                for w in words[:5]:
                    s = tp.search(w)
                    for _ in range(60):
                        occ = s.get_next()
                        if not occ:
                            break
                        for k in range(occ[0], occ[0] + occ[1]):
                            l, b, r, t = tp.get_charbox(k)
                            p.drawRect(QRectF(l * scale, (h - t) * scale, (r - l) * scale, (t - b) * scale))
                p.end()
            except Exception:
                pass
        return pm
