"""Document explorer: folder tree with counts + in-folder search, duplicate files, version groups."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter,
    QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..database import userdata
from ..retrieval import dupes
from ..retrieval.search import Searcher
from .common import Task, esc, fmt_size, fmt_time, open_folder, open_path


class FolderPage(QWidget):
    scope_requested = Signal(str)
    favorites_changed = Signal()

    def __init__(self, core):
        super().__init__()
        self.core = core
        self.searcher = Searcher(core)
        self.counts: dict[int, int] = {}
        self.cur_folder: tuple | None = None        # (id, path)
        self.tasks: list[Task] = []
        lay = QHBoxLayout(self)
        sp = QSplitter()
        lay.addWidget(sp)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel("폴더 트리 (색인 DB 기준)"))
        b = QPushButton("새로고침")
        b.setObjectName("ghost")
        b.clicked.connect(self.load)
        top.addStretch(1)
        self.took = QLabel("")
        self.took.setStyleSheet("color:#7f93ad;")
        top.addWidget(self.took)
        top.addWidget(b)
        lv.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["이름", "파일 수"])
        self.tree.setColumnWidth(0, 360)
        self.tree.itemExpanded.connect(self.expand)
        self.tree.currentItemChanged.connect(lambda it, _: self.select(it))
        lv.addWidget(self.tree, 1)
        sp.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(8, 0, 0, 0)
        self.info = QLabel("폴더를 선택하세요")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.RichText)
        rv.addWidget(self.info)
        brow = QHBoxLayout()
        for text, fn in (("폴더 열기", self._open), ("★ 즐겨찾기", self._fav), ("검색 탭에서 이 폴더로 한정", self._scope)):
            x = QPushButton(text)
            x.setObjectName("ghost")
            x.clicked.connect(fn)
            brow.addWidget(x)
        brow.addStretch(1)
        rv.addLayout(brow)
        srow = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText("이 폴더 안에서 검색")
        self.q.returnPressed.connect(self.search)
        self.content = QCheckBox("내용 포함")
        go = QPushButton("검색")
        go.clicked.connect(self.search)
        srow.addWidget(self.q, 1)
        srow.addWidget(self.content)
        srow.addWidget(go)
        rv.addLayout(srow)
        self.files = QListWidget()
        self.files.itemDoubleClicked.connect(self._open_file)
        rv.addWidget(self.files, 1)
        sp.addWidget(right)
        sp.setSizes([520, 560])
        self.load()

    # ---- tree
    def load(self):
        t0 = time.perf_counter()
        c = self.core.conn()
        direct = dict(c.execute("SELECT folder_id,COUNT(*) FROM files WHERE status!='deleted' GROUP BY folder_id"))
        kids: dict[int, list[int]] = {}
        for fid, pid in c.execute("SELECT id,parent_id FROM folders"):
            kids.setdefault(pid, []).append(fid)
        self.counts = {}

        def total(fid):
            n = direct.get(fid, 0) + sum(total(k) for k in kids.get(fid, []))
            self.counts[fid] = n
            return n
        for r in kids.get(None, []):
            total(r)
        self.tree.clear()
        for fid, path in c.execute("SELECT id,path FROM folders WHERE parent_id IS NULL ORDER BY path"):
            self._add(self.tree.invisibleRootItem(), fid, path, path)
        self.took.setText(f"⏱ {time.perf_counter() - t0:.2f}초")

    def _add(self, parent, fid, label, path):
        it = QTreeWidgetItem(parent, [label, f"{self.counts.get(fid, 0):,}"])
        it.setData(0, Qt.UserRole, (fid, path))
        it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        it.addChild(QTreeWidgetItem(["…"]))
        return it

    def expand(self, it):
        data = it.data(0, Qt.UserRole)
        if not data or it.childCount() != 1 or it.child(0).text(0) != "…":
            return
        it.takeChildren()
        for sid, name, path in self.core.conn().execute("SELECT id,name,path FROM folders WHERE parent_id=? ORDER BY name", (data[0],)):
            self._add(it, sid, name, path)

    # ---- selection
    def select(self, it):
        if not it or not it.data(0, Qt.UserRole):
            return
        fid, path = it.data(0, Qt.UserRole)
        self.cur_folder = (fid, path)
        self.q.clear()
        c = self.core.conn()
        esc_p = path.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        types = c.execute("SELECT ext,COUNT(*) FROM files WHERE path LIKE ? ESCAPE '\\' AND status!='deleted' "
                          "GROUP BY ext ORDER BY 2 DESC LIMIT 10", (esc_p.rstrip("\\") + "\\%",)).fetchall()
        direct = c.execute("SELECT COUNT(*) FROM files WHERE folder_id=? AND status!='deleted'", (fid,)).fetchone()[0]
        tt = " · ".join(f"{(e or '(없음)').lstrip('.').upper()} {n:,}" for e, n in types) or "-"
        self.info.setText(f"<b>{esc(path)}</b><br>하위 포함 {self.counts.get(fid, 0):,}개 · 이 폴더 직속 {direct:,}개<br>"
                          f"<span style='color:#7f93ad'>문서 유형: {esc(tt)}</span>")
        self.files.clear()
        for name, p, mt, sz in c.execute("SELECT name,path,mtime,size FROM files WHERE folder_id=? AND status!='deleted' "
                                         "ORDER BY name LIMIT 2000", (fid,)):
            it2 = QListWidgetItem(f"{name}    {fmt_time(mt)} · {fmt_size(sz)}")
            it2.setData(Qt.UserRole, p)
            self.files.addItem(it2)

    def _open(self):
        if self.cur_folder:
            try:
                os.startfile(self.cur_folder[1])
            except OSError as e:
                QMessageBox.warning(self, "열기 실패", str(e))

    def _fav(self):
        if self.cur_folder:
            userdata.toggle_favorite(self.core.conn(), self.cur_folder[1], "folder")
            self.favorites_changed.emit()

    def _scope(self):
        if self.cur_folder:
            self.scope_requested.emit(self.cur_folder[1])

    def _open_file(self, it):
        try:
            open_path(it.data(Qt.UserRole))
        except OSError as e:
            QMessageBox.warning(self, "열기 실패", str(e))

    def search(self):
        q = self.q.text().strip()
        if not q or not self.cur_folder:
            return
        folder = self.cur_folder[1]
        content = self.content.isChecked()
        t0 = time.perf_counter()
        self.files.clear()
        self.files.addItem("검색 중...")
        t = Task(lambda: self.searcher.search(q, top_k=50, content=content, flt={"roots": [folder]}))

        def done(hits):
            self.files.clear()
            self.took.setText(f"⏱ 검색 {time.perf_counter() - t0:.2f}초 · {len(hits)}건")
            if not hits:
                self.files.addItem("결과 없음")
            for h in hits:
                it = QListWidgetItem(f"{h.name}    {fmt_time(h.mtime)} · {fmt_size(h.size)}")
                it.setData(Qt.UserRole, h.path)
                self.files.addItem(it)
        t.done.connect(done)
        self.tasks = [x for x in self.tasks if x.isRunning()] + [t]
        t.start()


class DupePage(QWidget):
    def __init__(self, core, mode: str):
        super().__init__()
        self.core, self.mode = core, mode
        self.tasks: list[Task] = []
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.btn = QPushButton("분석 시작")
        self.btn.clicked.connect(self.run)
        self.lbl = QLabel("색인 DB 기준으로 분석합니다 (디스크 접근 없음). " + (
            "내용이 색인된 파일은 해시(SHA-256)로, 나머지는 이름+크기로 비교합니다." if mode == "dup"
            else "이름에서 버전/날짜/최종/복사본 표기를 제외한 이름이 같은 파일을 묶습니다."))
        self.lbl.setWordWrap(True)
        top.addWidget(self.btn)
        top.addWidget(self.lbl, 1)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["파일", "수정일", "크기"])
        self.tree.setColumnWidth(0, 640)
        self.tree.itemDoubleClicked.connect(self._dbl)
        lay.addWidget(self.tree, 1)

    def run(self):
        self.btn.setEnabled(False)
        self.lbl.setText("분석 중...")
        self.t0 = time.perf_counter()
        fn = dupes.duplicates if self.mode == "dup" else dupes.version_groups
        t = Task(lambda: fn(self.core))
        t.done.connect(self.show_groups)
        t.failed.connect(lambda m: (self.lbl.setText("오류: " + m), self.btn.setEnabled(True)))
        self.tasks = [x for x in self.tasks if x.isRunning()] + [t]
        t.start()

    def show_groups(self, groups):
        self.btn.setEnabled(True)
        self.tree.clear()
        if self.mode == "dup":
            waste = 0
            for g in groups:
                n = len(g["files"])
                waste += (n - 1) * g["size"]
                top = QTreeWidgetItem(self.tree, [f"{os.path.basename(g['files'][0][0])}  ({g['kind']}, {n}개)", "", fmt_size(g["size"])])
                for i, (p, m) in enumerate(g["files"]):
                    ch = QTreeWidgetItem(top, [p + ("   [최신]" if i == 0 else ""), fmt_time(m), fmt_size(g["size"])])
                    ch.setData(0, Qt.UserRole, p)
            self.lbl.setText(f"중복 그룹 {len(groups):,}개 · 중복으로 낭비되는 용량 약 {fmt_size(waste)} (더블클릭: 파일 열기) · ⏱ {time.perf_counter() - self.t0:.1f}초")
        else:
            for g in groups:
                top = QTreeWidgetItem(self.tree, [f"{os.path.basename(g[0][0])} 외 버전 {len(g)}개", fmt_time(g[0][1]), ""])
                for i, (p, m, s) in enumerate(g):
                    ch = QTreeWidgetItem(top, [p + ("   [최신]" if i == 0 else ""), fmt_time(m), fmt_size(s)])
                    ch.setData(0, Qt.UserRole, p)
            self.lbl.setText(f"버전 묶음 {len(groups):,}개 (최신 수정 파일이 맨 위, 더블클릭: 파일 열기) · ⏱ {time.perf_counter() - self.t0:.1f}초")

    def _dbl(self, it, _):
        p = it.data(0, Qt.UserRole)
        if p:
            try:
                open_path(p)
            except OSError as e:
                QMessageBox.warning(self, "열기 실패", str(e))


class ExploreTab(QWidget):
    scope_requested = Signal(str)
    favorites_changed = Signal()

    def __init__(self, core):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        tabs = QTabWidget()
        self.folders = FolderPage(core)
        self.folders.scope_requested.connect(self.scope_requested)
        self.folders.favorites_changed.connect(self.favorites_changed)
        tabs.addTab(self.folders, "폴더 탐색")
        tabs.addTab(DupePage(core, "dup"), "중복 파일")
        tabs.addTab(DupePage(core, "ver"), "버전 묶음")
        lay.addWidget(tabs)
