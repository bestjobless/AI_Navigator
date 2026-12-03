"""공간 정리: folder sizes + review-first cleanup candidates. Nothing is removed until the user ticks items and confirms."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import cleanup
from ..scanner.scan import effective_roots
from .common import fmt_size, fmt_time, open_folder, open_path

MAX_PER_CAT = 500


class _Worker(QThread):
    progress = Signal(int, int)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, roots):
        super().__init__()
        self.roots, self._stop = roots, False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            self.done.emit(cleanup.scan(self.roots, lambda n, b: self.progress.emit(n, b), lambda: self._stop))
        except Exception as e:
            self.failed.emit(f"{type(e).__name__}: {e}")


class CleanTab(QWidget):
    def __init__(self, core, svc):
        super().__init__()
        self.core, self.svc = core, svc
        self.res: cleanup.ScanResult | None = None
        self.worker: _Worker | None = None
        self._busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.start = QPushButton("공간 분석 시작")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.run_scan)
        self.stop = QPushButton("취소")
        self.stop.clicked.connect(lambda: self.worker and self.worker.cancel())
        self.stop.setEnabled(False)
        self.status = QLabel("검색 루트의 폴더 용량과 정리 후보를 찾습니다. 파일은 직접 선택해서 지울 때만 삭제됩니다.")
        self.status.setStyleSheet("color:#8ea3c0;")
        top.addWidget(self.start)
        top.addWidget(self.stop)
        top.addWidget(self.status, 1)
        lay.addLayout(top)
        self.disks = QVBoxLayout()
        self.disks.setSpacing(4)
        lay.addLayout(self.disks)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.hide()
        lay.addWidget(self.bar)

        sp = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("폴더별 용량 (큰 순서)"))
        self.ftree = QTreeWidget()
        self.ftree.setColumnCount(3)
        self.ftree.setHeaderLabels(["폴더", "용량", "비율"])
        self.ftree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.ftree.itemExpanded.connect(self._expand)
        self.ftree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ftree.customContextMenuRequested.connect(lambda p: self._menu(self.ftree, p))
        lv.addWidget(self.ftree, 1)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(QLabel("정리 후보 — 체크한 항목만 삭제됩니다"))
        self.ctree = QTreeWidget()
        self.ctree.setColumnCount(4)
        self.ctree.setHeaderLabels(["항목", "크기", "수정일", "이유"])
        self.ctree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.ctree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.ctree.itemChanged.connect(self._changed)
        self.ctree.itemDoubleClicked.connect(self._dbl)
        self.ctree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ctree.customContextMenuRequested.connect(lambda p: self._menu(self.ctree, p))
        rv.addWidget(self.ctree, 1)
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([520, 760])
        lay.addWidget(sp, 1)

        bot = QHBoxLayout()
        self.sel = QLabel("선택 0개")
        self.btn_del = QPushButton("선택 항목 삭제")
        self.btn_del.setEnabled(False)
        self.btn_del.clicked.connect(self.delete_selected)
        bot.addWidget(self.sel, 1)
        bot.addWidget(self.btn_del)
        lay.addLayout(bot)
        self.refresh_disks()

    # ---------------- disks
    def _roots(self) -> list[str]:
        return effective_roots(self.core.settings.roots)

    def refresh_disks(self):
        while self.disks.count():
            w = self.disks.takeAt(0).widget()
            if w:
                w.deleteLater()
        seen = set()
        for r in self._roots():
            drv = os.path.splitdrive(os.path.abspath(r))[0].upper() or r
            if drv in seen:
                continue
            seen.add(drv)
            info = cleanup.disk_info(drv + "\\")
            if not info:
                continue
            total, used, free = info
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            lb = QLabel(f"{drv}  여유 {fmt_size(free)} / 전체 {fmt_size(total)}  ({free / total * 100:.0f}% 남음)")
            pb = QProgressBar()
            pb.setRange(0, 1000)
            pb.setValue(int(used / total * 1000))
            pb.setTextVisible(False)
            pb.setFixedHeight(8)
            h.addWidget(lb, 2)
            h.addWidget(pb, 3)
            self.disks.addWidget(row)

    # ---------------- scan
    def run_scan(self):
        roots = self._roots()
        if not roots:
            self.status.setText("설정 탭에서 검색 루트를 먼저 추가하세요.")
            return
        self.t0 = time.perf_counter()
        self.start.setEnabled(False)
        self.stop.setEnabled(True)
        self.bar.show()
        self.ftree.clear()
        self.ctree.clear()
        self.status.setText("분석 중...")
        self.worker = w = _Worker(roots)
        w.progress.connect(lambda n, b: self.status.setText(f"분석 중... 파일 {n:,}개 · {fmt_size(b)} · ⏱ {time.perf_counter() - self.t0:.0f}초"))
        w.done.connect(self._scanned)
        w.failed.connect(lambda m: self._finish_scan(f"오류: {m}"))
        w.start()

    def _finish_scan(self, msg: str):
        self.start.setEnabled(True)
        self.stop.setEnabled(False)
        self.bar.hide()
        self.status.setText(msg)
        self.refresh_disks()

    def _scanned(self, res):
        self.res = res
        self._finish_scan(f"{'(취소됨) ' if res.cancelled else ''}파일 {res.files:,}개 · 총 {fmt_size(res.total)} · "
                          f"정리 후보 {len(res.cands):,}건 ({fmt_size(sum(c.size for c in res.cands))}) · ⏱ {time.perf_counter() - self.t0:.1f}초")
        self._fill_folders()
        self._fill_cands()

    # ---------------- folder sizes
    def _fill_folders(self):
        self.ftree.clear()
        res = self.res
        for r in res.roots:
            if r in res.dir_size:
                self._folder_item(self.ftree.invisibleRootItem(), r, r, res.total or 1)

    def _folder_item(self, parent, path: str, label: str, total: int):
        sz = self.res.dir_size.get(path, 0)
        it = QTreeWidgetItem(parent, [label, fmt_size(sz), f"{sz / total * 100:.1f}%" if total else ""])
        it.setData(0, Qt.UserRole, path)
        it.setToolTip(0, path)
        it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        it.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
        if self.res.children.get(path):
            it.addChild(QTreeWidgetItem(["…"]))
        return it

    def _expand(self, it):
        if it.childCount() == 1 and it.child(0).text(0) == "…":
            it.takeChildren()
            path = it.data(0, Qt.UserRole)
            total = self.res.dir_size.get(path, 0) or 1
            for sub in sorted(self.res.children.get(path, []), key=lambda p: -self.res.dir_size.get(p, 0)):
                self._folder_item(it, sub, os.path.basename(sub), total)

    # ---------------- candidates
    def _fill_cands(self):
        self.ctree.blockSignals(True)
        self.ctree.clear()
        for key, name, desc in cleanup.CATEGORIES:
            items = self.res.by_cat(key)
            if not items:
                continue
            top = QTreeWidgetItem(self.ctree, [f"{name}  ({len(items):,}건)", fmt_size(sum(c.size for c in items)), "", desc])
            top.setFlags(top.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
            top.setCheckState(0, Qt.Unchecked)
            top.setToolTip(0, desc)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            for c in items[:MAX_PER_CAT]:
                ch = QTreeWidgetItem(top, [("📁 " if c.is_dir else "") + c.path, fmt_size(c.size), fmt_time(c.mtime), c.reason])
                ch.setFlags(ch.flags() | Qt.ItemIsUserCheckable)
                ch.setCheckState(0, Qt.Unchecked)
                ch.setData(0, Qt.UserRole, c)
                ch.setToolTip(0, c.path)
                ch.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            if len(items) > MAX_PER_CAT:
                more = QTreeWidgetItem(top, [f"… 그 외 {len(items) - MAX_PER_CAT:,}건은 큰 순서 상위 {MAX_PER_CAT}건만 표시"])
                more.setFlags(Qt.NoItemFlags)
            top.setExpanded(key != "big" or len(items) < 30)
        self.ctree.blockSignals(False)
        if not self.res.cands:
            self.status.setText(self.status.text() + " — 정리할 후보가 없습니다.")
        self._changed()

    def _checked(self) -> list[cleanup.Cand]:
        out = []
        for i in range(self.ctree.topLevelItemCount()):
            top = self.ctree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                c = ch.data(0, Qt.UserRole)
                if c is not None and ch.checkState(0) == Qt.Checked:
                    out.append(c)
        return out

    def _changed(self, *_):
        sel = self._checked()
        self.sel.setText(f"선택 {len(sel):,}개 · {fmt_size(sum(c.size for c in sel))}")
        self.btn_del.setEnabled(bool(sel) and not self._busy)

    def _dbl(self, it, _col):
        c = it.data(0, Qt.UserRole)
        if c is not None:
            open_folder(c.path)

    def _menu(self, tree, pos):
        it = tree.itemAt(pos)
        if not it:
            return
        path = it.data(0, Qt.UserRole)
        path = path.path if hasattr(path, "path") else path
        if not path:
            return
        m = QMenu(self)
        m.addAction("탐색기에서 보기", lambda: open_folder(path))
        if os.path.isfile(path):
            m.addAction("파일 열기", lambda: open_path(path))
        m.exec(tree.viewport().mapToGlobal(pos))

    # ---------------- delete (user-confirmed)
    def delete_selected(self):
        sel = self._checked()
        if not sel:
            return
        roots = self._roots()
        perm = [c for c in sel if not cleanup.can_trash(c.path)]
        size = fmt_size(sum(c.size for c in sel))
        msg = f"{len(sel):,}개 항목 ({size})을 삭제합니다.\n\n"
        msg += ("• 휴지통으로 이동합니다 (복원 가능).\n" if not perm else
                f"• {len(perm):,}개는 네트워크/이동식 드라이브에 있어 휴지통을 거치지 않고 영구 삭제됩니다 (복구 불가).\n")
        if perm and len(perm) < len(sel):
            msg += f"• 나머지 {len(sel) - len(perm):,}개는 휴지통으로 이동합니다.\n"
        if any(c.cat == "big" for c in sel):
            msg += "• 대용량 파일이 포함되어 있습니다. 필요한 파일이 아닌지 다시 확인하세요.\n"
        ex = "\n".join("  " + c.path for c in sel[:5]) + ("\n  …" if len(sel) > 5 else "")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("삭제 확인")
        box.setText(msg + "\n" + ex)
        yes = box.addButton("삭제", QMessageBox.DestructiveRole)
        no = box.addButton("취소", QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec()
        if box.clickedButton() is not yes:
            return
        self._busy = True
        t0 = time.perf_counter()
        self.btn_del.setEnabled(False)
        done, bad = cleanup.delete_paths([c.path for c in sel], roots)
        self._busy = False
        gone = {p for p, _ in done}
        self.res.cands = [c for c in self.res.cands if c.path not in gone]
        self._fill_cands()
        self.refresh_disks()
        text = f"{len(done):,}개 삭제 · {fmt_size(sum(s for _, s in done))} 확보 · ⏱ {time.perf_counter() - t0:.1f}초"
        if bad:
            text += f" · 실패 {len(bad):,}개 ({bad[0][1]})"
        self.status.setText(text + " — 폴더 용량은 '공간 분석 시작'을 다시 눌러 갱신하세요.")
