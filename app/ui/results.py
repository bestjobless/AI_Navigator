"""Result cards: file-type badge, highlighted title, content preview, folder, date/size, status chips."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QTextDocument
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from .common import esc, fmt_size, fmt_time
from .preview import highlight, query_words

BADGE = {
    ".pdf": ("#ef4444", "#b91c1c", "PDF"), ".docx": ("#3b82f6", "#1d4ed8", "DOC"), ".doc": ("#3b82f6", "#1d4ed8", "DOC"),
    ".xlsx": ("#22c55e", "#15803d", "XLS"), ".xls": ("#22c55e", "#15803d", "XLS"), ".xlsm": ("#22c55e", "#15803d", "XLS"),
    ".csv": ("#22c55e", "#15803d", "CSV"), ".pptx": ("#f97316", "#c2410c", "PPT"), ".ppt": ("#f97316", "#c2410c", "PPT"),
    ".hwp": ("#06b6d4", "#0e7490", "HWP"), ".hwpx": ("#06b6d4", "#0e7490", "HWP"), ".txt": ("#94a3b8", "#475569", "TXT"),
    ".md": ("#94a3b8", "#475569", "MD"),
}
IMG = ("#a855f7", "#7e22ce", "IMG")
STATUS_CHIP = {
    "pending": ("내용 대기", "#fbbf24"), "error": ("내용 색인 실패", "#f87171"), "meta": ("파일명만", "#94a3b8"),
}


def badge_for(name: str):
    ext = os.path.splitext(name)[1].lower()
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff"):
        return IMG
    return BADGE.get(ext, ("#64748b", "#334155", (ext.lstrip(".").upper() or "FILE")[:4]))


class ResultDelegate(QStyledItemDelegate):
    H = 98

    def __init__(self, get_query, parent=None):
        super().__init__(parent)
        self.get_query = get_query

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H)

    def _doc(self, html: str, width: float, font: QFont) -> QTextDocument:
        d = QTextDocument()
        d.setDefaultFont(font)
        d.setDocumentMargin(0)
        d.setHtml(html)
        d.setTextWidth(width)
        return d

    def paint(self, p: QPainter, option, index):
        hit = index.data(Qt.UserRole)
        if hit is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(2, 4, -2, -4)
        sel = bool(option.state & QStyle.State_Selected)
        hov = bool(option.state & QStyle.State_MouseOver)
        card = QPainterPath()
        card.addRoundedRect(r, 14, 14)
        p.fillPath(card, QColor(59, 130, 246, 46) if sel else QColor(255, 255, 255, 20 if hov else 11))
        p.setPen(QPen(QColor("#3b82f6") if sel else QColor(120, 160, 255, 52), 1.6 if sel else 1))
        p.drawPath(card)

        # file-type badge (document-like tile)
        c1, c2, label = badge_for(hit.name)
        bx, by, bw, bh = r.x() + 14, r.y() + 12, 52, 62
        tile = QPainterPath()
        tile.addRoundedRect(QRectF(bx, by, bw, bh), 9, 9)
        p.fillPath(tile, QColor(c2))
        p.setPen(QPen(QColor(c1), 1.2))
        p.drawPath(tile)
        p.setBrush(QColor(255, 255, 255, 40))
        p.setPen(Qt.NoPen)
        for i in range(3):
            p.drawRoundedRect(QRectF(bx + 9, by + 10 + i * 7, 34 - i * 6, 3), 1.5, 1.5)
        pill = QPainterPath()
        pill.addRoundedRect(QRectF(bx + 4, by + bh - 20, bw - 8, 16), 5, 5)
        p.fillPath(pill, QColor(c1))
        f = QFont(option.font)
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(QRectF(bx + 4, by + bh - 20, bw - 8, 16), Qt.AlignCenter, label)

        words = query_words(self.get_query())
        tx = r.x() + 82
        right_w = 118
        tw = r.width() - 82 - right_w - 12
        # title
        tf = QFont(option.font)
        tf.setPixelSize(15)
        tf.setBold(True)
        loc = f"  <span style='color:#7dd3fc;font-weight:400;font-size:12px'>· {esc(hit.snippets[0][0])}</span>" if hit.snippets else ""
        title = self._doc(f"<span style='color:#ffffff'>{highlight(esc(hit.name), words)}</span>{loc}", tw, tf)
        p.translate(tx, r.y() + 10)
        title.drawContents(p, QRectF(0, 0, tw, 22))
        p.translate(-tx, -(r.y() + 10))

        # preview / folder line
        nf = QFont(option.font)
        nf.setPixelSize(12)
        fm = QFontMetrics(nf)
        if hit.snippets:
            txt = re.sub(r"\s+", " ", hit.snippets[0][1]).strip()
            txt = fm.elidedText(txt, Qt.ElideRight, int(tw * 1.9))[:140]
            line = self._doc(f"<span style='color:#b9c9e3'>{highlight(esc(txt), words)}</span>", tw, nf)
        else:
            note = {"pending": "내용 색인 대기 중입니다 · 파일명으로 검색됨", "error": "내용 색인에 실패해 파일명으로만 검색됩니다",
                    "meta": "파일명만 색인된 파일입니다"}.get(hit.status, "")
            line = self._doc(f"<span style='color:#8ea3c0'>{esc(note)}</span>", tw, nf)
        p.translate(tx, r.y() + 36)
        line.drawContents(p, QRectF(0, 0, tw, 18))
        p.translate(-tx, -(r.y() + 36))

        p.setFont(nf)
        p.setPen(QColor("#7f93ad"))
        p.drawText(QRectF(tx, r.y() + 56, tw, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(hit.folder, Qt.ElideMiddle, int(tw)))

        # chips
        chips = []
        if hit.snippets:
            chips.append(("내용 일치", "#38bdf8"))
        elif hit.name_match:
            chips.append(("이름 일치", "#34d399"))
        if hit.status in STATUS_CHIP:
            chips.append(STATUS_CHIP[hit.status])
        cx = tx
        cf = QFont(option.font)
        cf.setPixelSize(11)
        p.setFont(cf)
        cfm = QFontMetrics(cf)
        for text, col in chips:
            w = cfm.horizontalAdvance(text) + 18
            rc = QRectF(cx, r.y() + 74, w, 17)
            c = QColor(col)
            p.setPen(Qt.NoPen)
            bg = QColor(c)
            bg.setAlpha(45)
            p.setBrush(bg)
            p.drawRoundedRect(rc, 8.5, 8.5)
            p.setPen(c)
            p.drawText(rc, Qt.AlignCenter, text)
            cx += w + 6

        # right column: date + size
        rf = QFont(option.font)
        rf.setPixelSize(12)
        p.setFont(rf)
        p.setPen(QColor("#a8bddb"))
        p.drawText(QRectF(r.right() - right_w - 10, r.y() + 12, right_w, 18), Qt.AlignRight | Qt.AlignVCenter, fmt_time(hit.mtime)[:10])
        p.setPen(QColor("#7f93ad"))
        p.drawText(QRectF(r.right() - right_w - 10, r.y() + 32, right_w, 18), Qt.AlignRight | Qt.AlignVCenter, fmt_size(hit.size))
        p.restore()
