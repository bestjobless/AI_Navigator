"""Quick open (Ctrl+P): type a file name — choseong ("ㅂㄱㅅ") and typos are fine — Enter opens the file."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractItemView, QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .common import Task, open_folder, open_path
from .results import ResultDelegate


class QuickOpen(QDialog):
    def __init__(self, searcher, parent=None, get_filters=None):
        super().__init__(parent)
        self.searcher, self.get_filters = searcher, get_filters
        self.setWindowTitle("빠른 열기")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.resize(820, 560)
        self.seq, self.tasks, self.q_text = 0, [], ""
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 14, 14, 10)
        v.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setObjectName("searchBox")
        self.edit.setPlaceholderText("파일 이름 · 초성(ㅂㄱㅅ) · 오타 가능 — Enter로 바로 열기")
        v.addWidget(self.edit)
        self.list = QListWidget()
        self.list.setObjectName("results")
        self.list.setItemDelegate(ResultDelegate(lambda: self.q_text, self.list))
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(self.list, 1)
        self.info = QLabel("")
        self.info.setStyleSheet("color:#8ea3c0;")
        v.addWidget(self.info)
        hint = QLabel("Enter 파일 열기 · Ctrl+Enter 폴더 열기 · Ctrl+C 경로 복사 · ↑↓ 이동 · Esc 닫기")
        hint.setStyleSheet("color:#6b7f99;")
        v.addWidget(hint)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._run)
        self.edit.textChanged.connect(lambda _: self.timer.start())
        self.list.itemDoubleClicked.connect(lambda _: self._open(False))
        self.edit.installEventFilter(self)

    # ---- keyboard: all keys stay in the edit box, arrows drive the list
    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == ev.Type.KeyPress:
            k, ctrl = ev.key(), bool(ev.modifiers() & Qt.ControlModifier)
            if k in (Qt.Key_Down, Qt.Key_Up):
                n = self.list.count()
                if n:
                    r = self.list.currentRow() + (1 if k == Qt.Key_Down else -1)
                    self.list.setCurrentRow(max(0, min(n - 1, r)))
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self._open(ctrl)
                return True
            if k == Qt.Key_C and ctrl and not self.edit.hasSelectedText():
                h = self._cur()
                if h:
                    QGuiApplication.clipboard().setText(h.path)
                return True
        return super().eventFilter(obj, ev)

    def showEvent(self, e):
        super().showEvent(e)
        p = self.parentWidget()
        if p:
            g = p.geometry()
            self.move(p.mapToGlobal(g.topLeft()).x() + (g.width() - self.width()) // 2 - g.x(),
                      p.mapToGlobal(g.topLeft()).y() + 70 - g.y())
        self.edit.setFocus()
        self.edit.selectAll()

    def _cur(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _open(self, folder: bool):
        h = self._cur()
        if not h:
            return
        try:
            (open_folder if folder else open_path)(h.path)
        except OSError as e:
            self.info.setText(f"열 수 없습니다: {e}")
            return
        self.accept()

    def _run(self):
        q = self.edit.text().strip()
        self.q_text = q
        if not q:
            self.list.clear()
            self.info.setText("")
            return
        self.seq += 1
        seq = self.seq
        flt = self.get_filters() if self.get_filters else None
        t = Task(lambda: self.searcher.search(q, top_k=30, content=False, flt=flt or None))
        t.done.connect(lambda hits: self._show(seq, q, hits))
        t.failed.connect(lambda m: self.info.setText("오류: " + m))
        self.tasks = [x for x in self.tasks if x.isRunning()] + [t]
        t.start()

    def _show(self, seq, q, hits):
        if seq != self.seq:
            return
        self.list.clear()
        for h in hits:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, h)
            it.setSizeHint(QSize(100, ResultDelegate.H))
            self.list.addItem(it)
        if hits:
            self.list.setCurrentRow(0)
        fz = sum(1 for h in hits if h.fuzzy)
        self.info.setText(f"{len(hits)}건" + (f" · 초성/오타 보정 {fz}건 포함" if fz else "") if hits else "결과 없음")
