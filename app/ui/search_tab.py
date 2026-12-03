"""Search screen: filters + favorites | modes + results + preview | AI assistant."""
from __future__ import annotations

import os
import re
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QProgressBar, QPushButton, QScrollArea, QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

from ..database import userdata
from ..retrieval import dupes, nlq
from ..retrieval.search import Hit, Searcher
from ..scanner.scan import effective_roots
from .chat_panel import build_chat_panel
from .icons import icon, pixmap
from .results import ResultDelegate
from .common import Task, esc, fmt_size, fmt_time, open_folder, open_path, panel
from .preview import PreviewPane

TYPE_GROUPS = {
    "문서": {".pdf", ".docx", ".doc", ".hwp", ".hwpx", ".txt", ".md"},
    "스프레드시트": {".xlsx", ".xlsm", ".xls", ".csv"},
    "프레젠테이션": {".pptx", ".ppt"},
    "이미지": {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff"},
}
DATE_OPTS = [("전체", 0), ("최근 1주", 7), ("최근 1개월", 30), ("최근 1년", 365)]
SIZE_OPTS = [("전체", (None, None)), ("1MB 미만", (None, 1 << 20)), ("1~10MB", (1 << 20, 10 << 20)),
             ("10~100MB", (10 << 20, 100 << 20)), ("100MB 이상", (100 << 20, None))]
MODES = [("파일명", "파일명·폴더명 (초성 ㅂㄱㅅ · 오타 허용) — 입력하면 바로 검색, ↓ 이동 후 Enter로 열기"),
         ("문서 내용", "문서 안의 내용으로 검색합니다 (키워드 + 의미)"),
         ("AI 검색", "자연어로 질문하세요. 예) 작년에 작성한 차량 테스트 관련 보고서 찾아줘")]


class SearchTab(QWidget):
    def __init__(self, core, svc):
        super().__init__()
        self.core, self.svc = core, svc
        self.searcher = Searcher(core)
        self.hits: list[Hit] = []
        self.raw_hits: list[Hit] = []
        self.tasks: list[Task] = []
        self.seq = 0
        self.last_q = ""
        self.scope: str | None = None
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(10)

        # ---------------- left: filters + favorites
        left_inner = QWidget()
        lv = QVBoxLayout(left_inner)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(10)
        box, v = panel("검색 위치", "folder")
        self.loc_box = v
        self.loc_checks: list = []
        lv.addWidget(box)
        self.scope_lbl = QLabel("")
        self.scope_lbl.setWordWrap(True)
        self.scope_lbl.hide()
        self.scope_clear = QPushButton("폴더 한정 해제")
        self.scope_clear.setObjectName("ghost")
        self.scope_clear.clicked.connect(lambda: self.set_scope(None))
        self.scope_clear.hide()
        v.addWidget(self.scope_lbl)
        v.addWidget(self.scope_clear)
        self.refresh_roots()
        box, v = panel("파일 형식", "file")
        self.type_checks = {}
        for name in TYPE_GROUPS:
            cb = QCheckBox(name)
            self.type_checks[name] = cb
            v.addWidget(cb)
        self.ext_edit = QLineEdit()
        self.ext_edit.setPlaceholderText("확장자 예) .pdf, .docx")
        v.addWidget(self.ext_edit)
        lv.addWidget(box)
        box, v = panel("수정일", "calendar")
        self.date_cb = QComboBox()
        for n, _ in DATE_OPTS:
            self.date_cb.addItem(n)
        v.addWidget(self.date_cb)
        lv.addWidget(box)
        box, v = panel("크기", "layers")
        self.size_cb = QComboBox()
        for n, _ in SIZE_OPTS:
            self.size_cb.addItem(n)
        v.addWidget(self.size_cb)
        lv.addWidget(box)
        reset = QPushButton("필터 초기화")
        reset.setObjectName("ghost")
        reset.clicked.connect(self.reset_filters)
        lv.addWidget(reset)
        box, v = panel("즐겨찾기", "star")
        self.fav = QListWidget()
        self.fav.setMinimumHeight(70)
        self.fav.setMaximumHeight(130)
        self.fav.itemDoubleClicked.connect(self._fav_open)
        self.fav.setContextMenuPolicy(Qt.CustomContextMenu)
        self.fav.customContextMenuRequested.connect(self._fav_menu)
        v.addWidget(self.fav)
        lv.addWidget(box)
        self._fav_box = box
        lv.addStretch(1)
        box, v = panel("")                               # index status card (same SQLite numbers as the dashboard)
        top = QHBoxLayout()
        self.idx_icon = QLabel()
        self.idx_title = QLabel("")
        self.idx_title.setObjectName("panelTitle")
        top.addWidget(self.idx_icon)
        top.addWidget(self.idx_title, 1)
        v.addLayout(top)
        self.idx_sub = QLabel("")
        self.idx_sub.setObjectName("dim")
        self.idx_sub.setWordWrap(True)
        v.addWidget(self.idx_sub)
        self.idx_bar = QProgressBar()
        self.idx_bar.setRange(0, 1000)
        self.idx_bar.setTextVisible(False)
        self.idx_bar.setFixedHeight(6)
        v.addWidget(self.idx_bar)
        lv.addWidget(box)
        lv.removeWidget(box)
        lv.insertWidget(lv.indexOf(self._fav_box), box)      # status card above favorites: always visible
        left = QScrollArea()
        left.setWidget(left_inner)
        left.setWidgetResizable(True)
        left.setFixedWidth(250)
        left.setFrameShape(QScrollArea.NoFrame)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(left)

        # ---------------- center
        mid = QVBoxLayout()
        mid.setSpacing(8)
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setObjectName("searchBox")
        self.q.returnPressed.connect(lambda: self.go())
        self.btn = QPushButton(" 검색")
        self.btn.setIcon(icon("search", "#ffffff", 18))
        self.btn.setObjectName("primary")
        self.btn.clicked.connect(lambda: self.go())
        row.addWidget(self.q, 1)
        row.addWidget(self.btn)
        mid.addLayout(row)

        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.modes = QButtonGroup(self)
        self.modes.setExclusive(True)
        for i, (name, _) in enumerate(MODES):
            b = QPushButton(name)
            b.setIcon(icon(("file", "file", "spark")[i], "#c7d6ee", 16))
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setProperty("pos", i)
            self.modes.addButton(b, i)
            seg.addWidget(b)
        self.modes.button(0).setChecked(True)
        self.modes.idClicked.connect(self._mode_changed)
        seg.addStretch(1)
        self.chips_lbl = QLabel("최근 검색")
        self.chips_lbl.setStyleSheet("color:#7f93ad;")
        clr = QPushButton("지우기")
        clr.setObjectName("ghost")
        clr.clicked.connect(self._clear_history)
        seg.addWidget(self.chips_lbl)
        seg.addWidget(clr)
        mid.addLayout(seg)

        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.hide()
        mid.addWidget(self.bar)
        self.recent = QListWidget()
        self.recent.setObjectName("chips")
        self.recent.setMaximumHeight(44)
        self.recent.setFlow(QListWidget.LeftToRight)
        self.recent.setWrapping(True)
        self.recent.itemClicked.connect(lambda it: (self.q.setText(it.text()), self.go()))
        mid.addWidget(self.recent)

        irow = QHBoxLayout()
        self.info = QLabel("")
        self.info.setStyleSheet("color:#8ea3c0;")
        self.eye = QPushButton(" 미리보기")
        self.eye.setObjectName("ghost")
        self.eye.setCheckable(True)
        self.eye.setChecked(True)
        self.eye.setIcon(icon("eye", "#a8bddb", 16))
        self.eye.toggled.connect(lambda on: self.preview.setVisible(on))
        self.sort_cb = QComboBox()
        for n in ("관련도순", "최근 수정순", "큰 파일순", "이름순"):
            self.sort_cb.addItem(n)
        self.sort_cb.currentIndexChanged.connect(lambda _: self.set_hits(self.raw_hits, keep=True))
        irow.addWidget(self.info, 1)
        irow.addWidget(self.eye)
        irow.addWidget(QLabel("정렬"))
        irow.addWidget(self.sort_cb)
        mid.addLayout(irow)

        sp = QSplitter()
        self.list = QListWidget()
        self.list.setObjectName("results")
        self.list.setItemDelegate(ResultDelegate(lambda: self.last_q, self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._show_preview)
        self.list.itemDoubleClicked.connect(lambda _: self._open_cur())
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.ctx_menu)
        self.preview = PreviewPane(core)
        self.preview.related.connect(lambda _id: self.show_related())
        self.preview.history.connect(self.show_history)
        self.preview.favorites_changed.connect(self.refresh_favorites)
        sp.addWidget(self.list)
        sp.addWidget(self.preview)
        sp.setSizes([560, 400])
        mid.addWidget(sp, 1)
        outer.addLayout(mid, 1)

        # ---------------- right: AI assistant
        self.chat_box = build_chat_panel(core, self.selected_hits, self.show_related)
        self.chat_box.setFixedWidth(330)
        self.chat = self.chat_box.chat
        outer.addWidget(self.chat_box)
        self.chat.source_clicked.connect(lambda h, pg: (self.preview.show_hit(h, self.last_q, pg or None)))

        self.live = QTimer(self)
        self.live.setSingleShot(True)
        self.live.setInterval(350)
        self.live.timeout.connect(self._live_go)
        self.q.textChanged.connect(lambda _: self.live.start())
        QShortcut(QKeySequence("Ctrl+K"), self, activated=lambda: (self.q.setFocus(), self.q.selectAll()))
        # keyboard flow: type -> Down to the list -> Enter opens the file (Ctrl+Enter: folder)
        QShortcut(QKeySequence(Qt.Key_Down), self.q, activated=lambda: self.list.setFocus(), context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Return), self.list, activated=self._open_cur, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Enter), self.list, activated=self._open_cur, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence("Ctrl+Return"), self.list, activated=self._open_cur_folder, context=Qt.WidgetShortcut)
        self._mode_changed(0)
        self.refresh_history()
        self.refresh_favorites()
        self.idx_timer = QTimer(self)
        self.idx_timer.timeout.connect(self.refresh_index_card)
        self.idx_timer.start(3000)
        self.refresh_index_card()

    def refresh_index_card(self):
        st = self.svc.stats()
        by = st["by_status"]
        total = max(st["files"], 1)
        done = by.get("indexed", 0) + by.get("meta", 0) + by.get("error", 0)
        busy = bool(st["scanning"] or st["queue"] or by.get("pending", 0))
        self.idx_icon.setPixmap(pixmap("clock" if busy else "check", "#fbbf24" if busy else "#34d399", 22))
        self.idx_title.setText("색인 중" if busy else "색인 완료")
        last = fmt_time(st["last_scan"]) if st["last_scan"] else "-"
        self.idx_sub.setText(f"총 {st['files']:,}건 · 내용 대기 {by.get('pending', 0):,}건" + chr(10) + f"마지막 스캔 {last}")
        self.idx_bar.setValue(int(done / total * 1000))

    # ---------------- mode / history / favorites
    @property
    def mode(self) -> int:
        return self.modes.checkedId()

    def _mode_changed(self, i):
        self.q.setPlaceholderText(MODES[i][1])

    def refresh_history(self):
        self.recent.clear()
        for q in userdata.recent_history(self.core.conn(), 12):
            self.recent.addItem(q)
        self.recent.setVisible(self.recent.count() > 0)

    def _clear_history(self):
        userdata.clear_history(self.core.conn())
        self.refresh_history()

    def refresh_favorites(self):
        self.fav.clear()
        for path, kind, name in userdata.favorites(self.core.conn()):
            it = QListWidgetItem(name)
            it.setIcon(icon("folder" if kind == "folder" else "file", "#9fb4cc", 18))
            it.setData(Qt.UserRole, (path, kind))
            it.setToolTip(path)
            self.fav.addItem(it)
        cur = self.cur()
        if cur:
            self.preview.star.setChecked(userdata.is_favorite(self.core.conn(), cur.path))

    def _fav_open(self, it):
        path, kind = it.data(Qt.UserRole)
        if kind == "folder":
            self.set_scope(path)
        else:
            try:
                open_path(path)
            except OSError:
                pass

    def _fav_menu(self, pos):
        it = self.fav.itemAt(pos)
        if not it:
            return
        path, kind = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction("즐겨찾기 해제", lambda: (userdata.toggle_favorite(self.core.conn(), path, kind), self.refresh_favorites()))
        if kind == "file":
            m.addAction("폴더 열기", lambda: open_folder(path))
        m.exec(self.fav.mapToGlobal(pos))

    def set_scope(self, folder: str | None):
        self.scope = folder
        self.scope_lbl.setVisible(bool(folder))
        self.scope_clear.setVisible(bool(folder))
        if folder:
            self.scope_lbl.setText("폴더 한정: " + folder)
            if self.q.text().strip():
                self.go()

    # ---------------- filters
    def refresh_roots(self):
        for cb in self.loc_checks:
            self.loc_box.removeWidget(cb)
            cb.deleteLater()
        self.loc_checks = []
        for r in effective_roots(self.core.settings.roots):
            cb = QCheckBox(r if len(r) < 28 else "…" + r[-26:])
            cb.setToolTip(r)
            cb.setProperty("root", r)
            self.loc_box.addWidget(cb)
            self.loc_checks.append(cb)
        if not self.loc_checks:
            lb = QLabel("설정 탭에서 폴더를 추가하세요")
            self.loc_box.addWidget(lb)
            self.loc_checks.append(lb)

    def reset_filters(self):
        for cb in self.loc_checks:
            if isinstance(cb, QCheckBox):
                cb.setChecked(False)
        for cb in self.type_checks.values():
            cb.setChecked(False)
        self.ext_edit.clear()
        self.date_cb.setCurrentIndex(0)
        self.size_cb.setCurrentIndex(0)
        self.set_scope(None)

    def filters(self) -> dict:
        f: dict = {}
        roots = [cb.property("root") for cb in self.loc_checks if isinstance(cb, QCheckBox) and cb.isChecked()]
        if self.scope:
            roots = [self.scope]
        if roots:
            f["roots"] = roots
        exts = set()
        for n, cb in self.type_checks.items():
            if cb.isChecked():
                exts |= TYPE_GROUPS[n]
        for x in self.ext_edit.text().replace(";", ",").split(","):
            x = x.strip().lower()
            if x:
                exts.add(x if x.startswith(".") else "." + x)
        if exts:
            f["exts"] = exts
        days = DATE_OPTS[self.date_cb.currentIndex()][1]
        if days:
            f["since"] = time.time() - days * 86400
        lo, hi = SIZE_OPTS[self.size_cb.currentIndex()][1]
        if lo is not None:
            f["min_size"] = lo
        if hi is not None:
            f["max_size"] = hi
        return f

    # ---------------- search
    def _live_go(self):
        if self.mode == 0 and len(self.q.text().strip()) >= 2:
            self.go(live=True)

    def go(self, live=False):
        raw = self.q.text().strip()
        if not raw:
            return
        mode = self.mode
        q, note, flt = raw, "", self.filters()
        if mode == 2:
            q, extra, note = nlq.parse(raw)
            flt.update(extra)
        self.seq += 1
        seq, self.last_q = self.seq, q
        if not live:
            self.btn.setEnabled(False)
            userdata.add_history(self.core.conn(), raw)
            self.refresh_history()
        t0 = time.time()
        self.bar.show()
        self.info.setText(["이름 검색 중...", "내용 검색 중...", "AI 검색 중..."][mode])
        content = mode != 0

        def work():
            hits = self.searcher.search(q, top_k=50 if mode == 0 else 30, content=content, flt=flt or None)
            return hits, time.time() - t0

        t = Task(work)
        t.done.connect(lambda r: self.on_result(raw, q, r[0], mode, seq, r[1], note, live))
        t.failed.connect(lambda m: (self.info.setText("오류: " + m), self.btn.setEnabled(True), self.bar.hide()))
        self.tasks = [x for x in self.tasks if x.isRunning()] + [t]
        t.start()

    def on_result(self, raw, q, hits, mode, seq, took, note, live):
        if seq != self.seq:
            return
        self.bar.hide()
        self.btn.setEnabled(True)
        self.set_hits(hits)
        label = ["이름 검색", "이름 → 내용 순", "AI 검색"][mode]
        self.info.setText(f"{len(hits)}건 · {took:.2f}초 · {label}" + (f" · 검색어 '{q}'" if mode == 2 and q != raw else "")
                          + (f" · {note}" if note else ""))
        if not hits:
            st = self.svc.stats()
            if st["scanning"] or st["queue"]:
                self.info.setText(f"결과 없음 — 아직 색인 중입니다 (스캔 {st['scan_seen']:,}개 확인, 대기 {st['queue']:,}건, "
                                  f"완료 {st['files']:,}건). 잠시 후 다시 검색하세요.")
            elif not st["files"]:
                self.info.setText("색인된 파일이 없습니다. 설정 탭에서 검색 루트를 확인하세요.")
        if mode == 2 and not live:
            self.chat.ask_with_hits(raw, hits[:5])

    # ---------------- results
    def set_hits(self, hits, keep=False):
        if not keep:
            self.raw_hits = list(hits)
        mode = self.sort_cb.currentIndex()
        hits = list(self.raw_hits)
        if mode == 1:
            hits.sort(key=lambda h: -h.mtime)
        elif mode == 2:
            hits.sort(key=lambda h: -h.size)
        elif mode == 3:
            hits.sort(key=lambda h: h.name.lower())
        self.hits = hits
        self.list.blockSignals(True)
        self.list.clear()
        for h in hits:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, h)
            it.setSizeHint(QSize(100, ResultDelegate.H))
            self.list.addItem(it)
        self.list.blockSignals(False)
        if hits:
            self.list.setCurrentRow(0)
            self._show_preview(0)
        else:
            self.preview.clear()

    def cur(self) -> Hit | None:
        r = self.list.currentRow()
        return self.hits[r] if 0 <= r < len(self.hits) else None

    def selected_hits(self) -> list[Hit]:
        rows = sorted({self.list.row(i) for i in self.list.selectedItems()})
        out = [self.hits[r] for r in rows if 0 <= r < len(self.hits)]
        if not out and self.cur():
            out = [self.cur()]
        return out

    def _show_preview(self, _=None):
        h = self.cur()
        if h:
            self.preview.show_hit(h, self.last_q)

    def _open_cur(self):
        h = self.cur()
        if h:
            try:
                open_path(h.path)
            except OSError:
                pass

    def _open_cur_folder(self):
        h = self.cur()
        if h:
            open_folder(h.path)

    def ctx_menu(self, pos):
        h = self.cur()
        if not h:
            return
        m = QMenu(self)
        m.addAction("파일 열기", self._open_cur)
        m.addAction("폴더 열기", lambda: open_folder(h.path))
        m.addAction("경로 복사", lambda: QGuiApplication.clipboard().setText(h.path))
        m.addAction("즐겨찾기 추가/해제", lambda: (userdata.toggle_favorite(self.core.conn(), h.path, "file"), self.refresh_favorites()))
        m.addSeparator()
        m.addAction("AI 요약", self.chat.summarize)
        m.addAction("선택 문서 비교", self.chat.compare)
        m.addAction("연관 문서 보기", self.show_related)
        m.addAction("버전·이력 보기", lambda: self.show_history(h.path))
        m.exec(self.list.mapToGlobal(pos))

    # ---------------- related / history
    def show_related(self):
        h = self.cur()
        if not h:
            self.chat.say("연관 문서를 찾을 파일을 먼저 선택하세요.")
            return
        self.bar.show()
        self.info.setText(f"'{h.name}' 연관 문서 검색 중...")
        t = Task(lambda: self.searcher.related(h.file_id))

        def done(rel):
            self.bar.hide()
            self.set_hits(rel)
            self.info.setText(f"'{h.name}' 연관 문서 {len(rel)}건")
            self.chat.say(f"'{h.name}'와 관련된 문서 {len(rel)}건을 결과 목록에 표시했습니다." if rel else "관련 문서를 찾지 못했습니다.",
                          rel[:5])

        t.done.connect(done)
        t.failed.connect(lambda m: (self.bar.hide(), self.info.setText("오류: " + m)))
        self.tasks = [x for x in self.tasks if x.isRunning()] + [t]
        t.start()

    def show_history(self, path: str):
        d = QDialog(self)
        d.setWindowTitle("버전·변경 이력")
        d.resize(760, 520)
        lay = QVBoxLayout(d)
        view = QTextBrowser()
        lay.addWidget(view)
        html = f"<h3>{esc(os.path.basename(path))}</h3>"
        vs = dupes.versions_of(self.core, path)
        html += "<h4>같은 문서의 다른 버전/사본 (최신 수정순)</h4>"
        if len(vs) <= 1:
            html += "<p style='color:#7f93ad'>다른 버전을 찾지 못했습니다.</p>"
        else:
            html += "<table cellpadding=4>"
            for i, (p, m, s) in enumerate(vs):
                tag = " <b style='color:#3fb950'>[최신]</b>" if i == 0 else ""
                me = " <i>(현재 파일)</i>" if os.path.normpath(p) == os.path.normpath(path) else ""
                html += f"<tr><td>{fmt_time(m)}</td><td>{fmt_size(s)}</td><td>{esc(p)}{tag}{me}</td></tr>"
            html += "</table>"
        ev = userdata.events_for(self.core.conn(), path)
        html += "<h4>변경·이동 이력</h4>"
        if not ev:
            html += "<p style='color:#7f93ad'>기록된 이력이 없습니다 (색인 이후 변경만 기록됩니다).</p>"
        else:
            names = {"modified": "수정됨", "moved": "이동/이름 변경", "deleted": "삭제됨"}
            html += "<table cellpadding=4>"
            for ts, kind, detail in ev:
                html += f"<tr><td>{fmt_time(ts)}</td><td>{names.get(kind, kind)}</td><td>{esc(detail or '')}</td></tr>"
            html += "</table>"
        view.setHtml(html)
        d.exec()
