"""Main window: tabs (검색 / 문서 탐색 / 색인 관리 / 설정). Feature screens live in their own modules."""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFrame, QStackedWidget, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QPlainTextEdit,
    QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from ..parsers import excel_installed
from .common import STYLE, fmt_time
from .icons import icon, logo
from .clean_tab import CleanTab
from .explore_tab import ExploreTab
from .index_tab import IndexTab
from .quick_open import QuickOpen
from .search_tab import SearchTab


class SettingsTab(QWidget):
    def __init__(self, core, svc, on_saved):
        super().__init__()
        self.core, self.svc, self.on_saved = core, svc, on_saved
        s = core.settings
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.roots = QListWidget()
        self.roots.addItems(s.roots)
        self.roots.setMaximumHeight(110)
        rb = QHBoxLayout()
        add, rm = QPushButton("폴더 추가"), QPushButton("선택 제거")
        add.clicked.connect(self.add_root)
        rm.clicked.connect(lambda: [self.roots.takeItem(self.roots.row(i)) for i in self.roots.selectedItems()])
        rb.addWidget(add)
        rb.addWidget(rm)
        rb.addStretch(1)
        rw = QWidget()
        v = QVBoxLayout(rw)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.roots)
        v.addLayout(rb)
        form.addRow("검색 루트", rw)
        self.excl = QLineEdit(", ".join(s.exclude_dirs))
        form.addRow("제외 폴더명(쉼표)", self.excl)
        self.chat = QLineEdit(s.chat_model)
        self.emb = QLineEdit(s.embed_model)
        form.addRow("답변 모델", self.chat)
        form.addRow("임베딩 모델 (변경 시 전체 재임베딩)", self.emb)
        self.si = QSpinBox(); self.si.setRange(5, 10080); self.si.setValue(s.scan_interval_min)
        self.ni = QSpinBox(); self.ni.setRange(5, 10080); self.ni.setValue(s.network_scan_interval_min)
        form.addRow("로컬 대조 주기(분)", self.si)
        form.addRow("공유 폴더 대조 주기(분)", self.ni)
        self.use_llm = QCheckBox("AI 요약 사용"); self.use_llm.setChecked(s.use_llm)
        self.use_emb = QCheckBox("의미(벡터) 검색 사용"); self.use_emb.setChecked(s.use_embeddings)
        self.mask = QCheckBox("주민번호/카드번호 색인 전 마스킹"); self.mask.setChecked(s.mask_sensitive)
        for w in (self.use_llm, self.use_emb, self.mask):
            form.addRow("", w)
        lay.addLayout(form)
        sv = QPushButton("저장 및 적용")
        sv.clicked.connect(self.save)
        lay.addWidget(sv)
        lay.addWidget(QLabel("환경 점검"))
        self.env = QPlainTextEdit(); self.env.setReadOnly(True)
        lay.addWidget(self.env, 1)
        self.check_env()

    def add_root(self):
        d = QFileDialog.getExistingDirectory(self, "검색할 폴더 선택")
        if d:
            self.roots.addItem(os.path.normpath(d))

    def save(self):
        s = self.core.settings
        s.roots = [self.roots.item(i).text() for i in range(self.roots.count())]
        s.exclude_dirs = [x.strip() for x in self.excl.text().split(",") if x.strip()]
        s.chat_model, s.embed_model = self.chat.text().strip(), self.emb.text().strip()
        s.scan_interval_min, s.network_scan_interval_min = self.si.value(), self.ni.value()
        s.use_llm, s.use_embeddings, s.mask_sensitive = self.use_llm.isChecked(), self.use_emb.isChecked(), self.mask.isChecked()
        s.save()
        self.core.apply_settings(s)
        self.svc.apply_settings()
        self.check_env()
        self.on_saved()

    def check_env(self):
        s, o = self.core.settings, self.core.ollama
        lines = ["DB: " + str(self.core.db_path)]
        if o.available(0):
            lines.append(f"Ollama: 연결됨 ({s.ollama_url})")
            for m in (s.chat_model, s.embed_model):
                lines.append(f"  모델 {m}: " + ("설치됨" if o.has_model(m) else "미설치 → `ollama pull " + m + "`"))
        else:
            lines.append(f"Ollama: 연결 실패 ({s.ollama_url}) — 키워드 검색만 동작")
        lines.append("Microsoft Excel: " + ("설치됨 (xlwings 사용 가능)" if excel_installed() else "미설치 → XLSX 내용 색인 불가"))
        lines.append("검색 루트: " + (", ".join(s.roots) if s.roots else "(없음) 폴더를 추가하세요"))
        self.env.setPlainText("\n".join(lines))


class MainWindow(QMainWindow):
    def __init__(self, core, svc):
        super().__init__()
        self.setWindowTitle("Local AI Navigator")
        self.resize(1600, 900)
        self.setStyleSheet(STYLE)
        self.core, self.svc = core, svc
        self.search = SearchTab(core, svc)
        self.explore = ExploreTab(core)
        self.index = IndexTab(core, svc)
        self.clean = CleanTab(core, svc)
        self.settings = SettingsTab(core, svc, self._saved)

        root = QWidget()
        rv = QVBoxLayout(root)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        header = QFrame()
        header.setObjectName("header")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(22, 10, 22, 8)
        hl.setSpacing(6)
        mark = QLabel()
        mark.setPixmap(logo(38))
        brand = QLabel("Local AI Navigator")
        brand.setObjectName("brand")
        hl.addWidget(mark)
        hl.addSpacing(8)
        hl.addWidget(brand)
        hl.addSpacing(34)
        self.tabs = QStackedWidget()
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        for i, (w, name, ic) in enumerate(((self.search, "검색", "search"), (self.explore, "문서 탐색", "folder"),
                                           (self.index, "색인 관리", "grid"), (self.clean, "공간 정리", "layers"),
                                           (self.settings, "설정", "gear"))):
            self.tabs.addWidget(w)
            b = QPushButton(name)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setIcon(icon(ic, "#c7d6ee", 18))
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.PointingHandCursor)
            self.nav.addButton(b, i)
            hl.addWidget(b)
        hl.addStretch(1)
        qo = QPushButton(" 빠른 열기  Ctrl+P")
        qo.setObjectName("ghost")
        qo.setIcon(icon("search", "#c7d6ee", 16))
        qo.setCursor(Qt.PointingHandCursor)
        qo.clicked.connect(self.quick_open)
        hl.addWidget(qo)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self.quick_open)
        kb = QPushButton("?")
        kb.setObjectName("ghost")
        kb.setFixedWidth(34)
        kb.setToolTip("단축키 (F1)")
        kb.setCursor(Qt.PointingHandCursor)
        kb.clicked.connect(self.show_keys)
        hl.addWidget(kb)
        QShortcut(QKeySequence("F1"), self, activated=self.show_keys)
        self.nav.idClicked.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self._tab_changed)
        rv.addWidget(header)
        rv.addWidget(self.tabs, 1)
        self.setCentralWidget(root)

        self.explore.scope_requested.connect(self._scope)
        self.explore.favorites_changed.connect(self.search.refresh_favorites)
        start = 4 if not core.settings.roots else 0
        self.nav.button(start).setChecked(True)
        self.tabs.setCurrentIndex(start)

        self.status = QLabel()
        self.status.setTextFormat(Qt.RichText)
        self.env = QLabel()
        self.env.setTextFormat(Qt.RichText)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.env)
        self.update_status()
        threading.Thread(target=lambda: core.ollama.warm() if core.settings.use_llm else None, daemon=True).start()
        t = QTimer(self)
        t.timeout.connect(self.update_status)
        t.start(4000)

    def show_keys(self):
        rows = [("Ctrl+P", "빠른 열기 (파일명·초성·오타 → Enter로 바로 열기)"),
                ("Ctrl+K", "검색창으로 이동"),
                ("↓ → Enter", "검색창에서 결과 목록으로 이동 → 선택 파일 열기"),
                ("Ctrl+Enter", "파일이 있는 폴더 열기"),
                ("Ctrl+C", "빠른 열기에서 경로 복사"),
                ("Esc", "빠른 열기 닫기"),
                ("F1", "이 도움말")]
        html = "<table cellpadding=5>" + "".join(
            f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows) + "</table>"
        QMessageBox.information(self, "단축키", html)

    def quick_open(self):
        QuickOpen(self.search.searcher, self).exec()

    def _tab_changed(self, i):
        b = self.nav.button(i)
        if b and not b.isChecked():
            b.setChecked(True)
        w = self.tabs.currentWidget()
        if w is self.explore:
            self.explore.folders.load()          # counts reflect the latest index
        elif w is self.index:
            self.index.refresh(True)

    def _scope(self, folder: str):
        self.tabs.setCurrentWidget(self.search)
        self.search.set_scope(folder)

    def _saved(self):
        self.update_status()
        self.search.refresh_roots()

    def update_status(self):
        o = self.core.ollama
        st = self.svc.stats()          # same SQLite-based numbers as the 색인 관리 tab and the search screen
        by = st["by_status"]
        dot = lambda c: f"<span style='color:{c}'>●</span>"
        last = fmt_time(st["last_scan"]) if st["last_scan"] else "-"
        self.status.setText(
            f"{dot('#60a5fa')} 전체 {st['files']:,} &nbsp;&nbsp; {dot('#34d399')} 완료 {by.get('indexed', 0):,} &nbsp;&nbsp; "
            f"{dot('#fbbf24')} 대기 {by.get('pending', 0):,} &nbsp;&nbsp; {dot('#f87171')} 실패 {by.get('error', 0):,}"
            + ("  &nbsp;&nbsp; 일시정지" if st["paused"] else "") + f" &nbsp;&nbsp;|&nbsp;&nbsp; 마지막 스캔 {last}")
        ok = o.available()
        self.env.setText(f"{dot('#34d399' if ok else '#f87171')} Ollama {'연결' if ok else '끊김'} &nbsp;&nbsp; "
                         f"{dot('#34d399' if excel_installed() else '#6b7a90')} Excel {'준비' if excel_installed() else '없음'}")

    def closeEvent(self, e):
        self.svc.stop()
        super().closeEvent(e)
