"""Index management dashboard. All numbers come from SQLite (IndexService.stats) so every screen agrees."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..parsers.quality import CATEGORIES
from .common import fmt_time


def _card(title: str):
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(14, 10, 14, 10)
    v.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("cardTitle")
    n = QLabel("-")
    n.setObjectName("bigNum")
    v.addWidget(t)
    v.addWidget(n)
    return f, n


class IndexTab(QWidget):
    def __init__(self, core, svc):
        super().__init__()
        self.core, self.svc = core, svc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.vals: dict[str, QLabel] = {}
        specs = [("total", "전체 파일"), ("indexed", "색인 완료"), ("pending", "색인 대기"), ("error", "색인 실패"),
                 ("meta", "파일명만"), ("new", "신규 (최근 스캔)"), ("changed", "수정 (최근 스캔)"),
                 ("gone", "삭제 (최근 스캔)"), ("last", "마지막 전체 검사"), ("queue", "대기 작업")]
        for i, (k, title) in enumerate(specs):
            card, num = _card(title)
            if k == "last":
                num.setStyleSheet("font-size:16px;")
            self.vals[k] = num
            grid.addWidget(card, i // 5, i % 5)
        lay.addLayout(grid)

        row = QHBoxLayout()
        self.pause_btn = QPushButton("일시정지")
        self.pause_btn.clicked.connect(self.toggle_pause)
        stop = QPushButton("중단")
        stop.setToolTip("스캔 취소 + 대기 작업 비우기. '지금 스캔'이나 앱 재시작 시 다시 진행")
        stop.clicked.connect(lambda: (svc.halt(), self.refresh(True)))
        scan = QPushButton("지금 스캔")
        scan.clicked.connect(lambda: (svc.scan_now(), self.refresh(True)))
        re = QPushButton("전체 재색인")
        re.setToolTip("모든 파일을 다시 파싱합니다 (시간이 오래 걸릴 수 있음)")
        re.clicked.connect(self.reindex)
        for b in (scan, self.pause_btn, stop, re):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.quality = QLabel()
        self.quality.setWordWrap(True)
        self.quality.setStyleSheet("color:#9fb4cc;")
        lay.addWidget(self.quality)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setStyleSheet("color:#9fb4cc;")
        lay.addWidget(self.state)

        frow = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem("처리 실패", "error")
        self.kind.addItem("내용 없음 / 미지원 (파일명 검색은 가능)", "nocontent")
        for cat in CATEGORIES:
            self.kind.addItem(f"분류: {cat}", "cat:" + cat)
        self.kind.currentIndexChanged.connect(lambda _: self.refresh(force=True))
        self.err_total = QLabel()
        frow.addWidget(self.kind)
        frow.addWidget(self.err_total, 1)
        lay.addLayout(frow)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["파일", "사유"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 620)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.table, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh(True)

    def toggle_pause(self):
        self.svc.resume() if self.svc.paused else self.svc.pause()
        self.refresh(True)

    def reindex(self):
        r = QMessageBox.question(self, "전체 재색인", "모든 파일을 다시 파싱합니다. 파일이 많으면 오래 걸립니다. 계속할까요?")
        if r == QMessageBox.Yes:
            self.svc.reindex_all()
            self.refresh(True)

    def refresh(self, force=False):
        st = self.svc.stats()
        by = st["by_status"]
        v = self.vals
        v["total"].setText(f"{st['files']:,}")
        v["indexed"].setText(f"{by.get('indexed', 0):,}")
        v["pending"].setText(f"{by.get('pending', 0):,}")
        v["error"].setText(f"{by.get('error', 0):,}")
        v["meta"].setText(f"{by.get('meta', 0):,}")
        v["new"].setText(f"{st['scan_new']:,}")
        v["changed"].setText(f"{st['scan_changed']:,}")
        v["gone"].setText(f"{st['scan_gone']:,}")
        v["last"].setText(fmt_time(st["last_scan"]) if st["last_scan"] else "-")
        v["queue"].setText(f"{st['queue']:,}")
        self.pause_btn.setText("재시작" if st["paused"] else "일시정지")
        flag = "[일시정지] " if st["paused"] else "[중단됨 - '지금 스캔'으로 재개] " if st["halted"] else ""
        self.state.setText(
            flag + (f"스캔 중: {st['scanning']} ({st['scan_seen']:,}개 확인)" if st["scanning"] else "스캔 대기 중")
            + f"   ·   청크 {st['chunks']:,} / 임베딩 {st['embedded']:,}   ·   처리 {st['processed']:,}"
            + (f"{chr(10)}처리 중: {st['current']}" if st["current"] else ""))
        qs = self.svc.quality_summary()
        self.quality.setText("문서 품질 자동 분류: " + " · ".join(f"{k} {n:,}" for k, n in qs.items() if n) if any(qs.values()) else "문서 품질: 문제 파일 없음")
        errs, total = self.svc.errors(self.kind.currentData())
        sig = (self.kind.currentData(), total)
        if force or sig != getattr(self, "_err_sig", None):
            self._err_sig = sig
            self.table.setRowCount(len(errs))
            for i, (p, e) in enumerate(errs):
                self.table.setItem(i, 0, QTableWidgetItem(p))
                self.table.setItem(i, 1, QTableWidgetItem(e or ""))
            self.err_total.setText(f"총 {total:,}건" + (f" (앞 {len(errs):,}건만 표시)" if total > len(errs) else ""))
