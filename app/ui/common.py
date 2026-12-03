"""Shared UI helpers: worker threads, formatting, theme."""
from __future__ import annotations

import datetime
import os
import subprocess

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class Task(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # surfaced in UI, never crashes the app
            self.failed.emit(f"{type(e).__name__}: {e}")


class StreamTask(QThread):
    """Runs a generator in a worker thread and emits each piece (LLM token streaming)."""
    chunk = Signal(str)
    done = Signal()
    failed = Signal(str)

    def __init__(self, gen_fn):
        super().__init__()
        self.gen_fn, self.cancelled = gen_fn, False

    def run(self):
        try:
            for piece in self.gen_fn():
                if self.cancelled:
                    break
                self.chunk.emit(piece)
            self.done.emit()
        except Exception as e:
            self.failed.emit(f"{type(e).__name__}: {e}")


def fmt_time(ts) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "-"


def fmt_size(n) -> str:
    n = n or 0
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{u}" if u == "B" else f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def open_path(path: str):
    os.startfile(path)  # follows Windows file permissions


def open_folder(path: str):
    if os.path.exists(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        os.startfile(os.path.dirname(path))


def panel(title: str, icon_name: str = ""):
    from PySide6.QtWidgets import QHBoxLayout
    from .icons import pixmap
    box = QFrame()
    box.setObjectName("panel")
    v = QVBoxLayout(box)
    v.setContentsMargins(14, 12, 14, 14)
    v.setSpacing(8)
    if title:
        row = QHBoxLayout()
        row.setSpacing(8)
        if icon_name:
            ic = QLabel()
            ic.setPixmap(pixmap(icon_name, "#60a5fa", 20))
            row.addWidget(ic)
        lb = QLabel(title)
        lb.setObjectName("panelTitle")
        row.addWidget(lb)
        row.addStretch(1)
        v.addLayout(row)
    return box, v


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


STYLE = """
* { font-family: "Malgun Gothic", "Segoe UI"; font-size: 13px; color: #dbe5f5; }
QWidget { background: transparent; }
QMainWindow { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #050a16, stop:0.55 #09122a, stop:1 #0c1f4a); }
QDialog, QMessageBox { background: #0b1226; }
QMenu { background: #0e1730; border: 1px solid rgba(120,160,255,60); border-radius: 10px; padding: 6px; }
QMenu::item { padding: 7px 22px; border-radius: 6px; }
QMenu::item:selected { background: rgba(59,130,246,90); }
QToolTip { background: #0e1730; color: #dbe5f5; border: 1px solid rgba(120,160,255,80); padding: 4px 8px; }

QFrame#header { background: rgba(255,255,255,8); border: none; border-bottom: 1px solid rgba(120,160,255,40); }
QLabel#brand { font-size: 17px; font-weight: 700; color: #ffffff; }
QPushButton#nav { background: transparent; border: none; border-radius: 10px; padding: 9px 18px; color: #8ea3c0; font-weight: 600; font-size: 14px; }
QPushButton#nav:hover { color: #ffffff; background: rgba(255,255,255,12); }
QPushButton#nav:checked { color: #ffffff; background: rgba(59,130,246,60); border-bottom: 2px solid #3b82f6; border-radius: 10px; }

QFrame#panel { background: rgba(255,255,255,9); border: 1px solid rgba(120,160,255,45); border-radius: 16px; }
QFrame#panel QLabel, QFrame#panel QCheckBox { background: transparent; }
QLabel#panelTitle { font-weight: 700; font-size: 14px; color: #ffffff; }
QLabel#dim { color: #8ea3c0; }
QLabel#h2 { font-size: 15px; font-weight: 700; color: #ffffff; }

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget, QTreeWidget {
  background: rgba(6,12,30,150); border: 1px solid rgba(120,160,255,50); border-radius: 12px; padding: 6px 10px;
  color: #dbe5f5; selection-background-color: rgba(59,130,246,110); selection-color: #ffffff; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid #3b82f6; }
QLineEdit#searchBox { font-size: 15px; padding: 14px 18px; border-radius: 16px; border: 1px solid rgba(59,130,246,140); background: rgba(6,14,36,190); }
QLineEdit#searchBox:focus { border: 1px solid #38bdf8; }
QComboBox { padding-right: 24px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #0e1730; color: #dbe5f5; border: 1px solid rgba(120,160,255,60); selection-background-color: rgba(59,130,246,110); outline: 0; }
QListWidget#results { background: transparent; border: none; padding: 0; outline: 0; }
QListWidget#results::item { background: transparent; border: none; }
QListWidget#chips { border: none; background: transparent; }
QListWidget#chips::item { background: rgba(255,255,255,12); border: 1px solid rgba(120,160,255,60); border-radius: 12px; padding: 3px 12px; margin: 2px; color: #a8bddb; }
QListWidget#chips::item:hover { background: rgba(59,130,246,70); color: #ffffff; }
QTextBrowser { background: rgba(6,12,30,120); }

QPushButton { background: rgba(255,255,255,14); border: 1px solid rgba(120,160,255,60); border-radius: 12px; padding: 8px 16px; color: #e6eefb; }
QPushButton:hover { background: rgba(59,130,246,70); border-color: rgba(120,180,255,140); }
QPushButton:pressed { background: rgba(59,130,246,120); }
QPushButton:disabled { color: #5e7190; background: rgba(255,255,255,6); }
QPushButton#primary { border: none; color: #ffffff; font-weight: 700; padding: 11px 26px; border-radius: 14px;
  background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #22b8f0); }
QPushButton#primary:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3b82f6, stop:1 #38d0ff); }
QPushButton#primary:disabled { background: rgba(59,130,246,60); color: #8ea3c0; }
QPushButton#ghost { background: transparent; border: 1px solid transparent; color: #a8bddb; }
QPushButton#ghost:hover { background: rgba(255,255,255,14); border-color: rgba(120,160,255,60); color: #ffffff; }
QPushButton#seg { background: rgba(255,255,255,10); border: 1px solid rgba(120,160,255,50); border-radius: 18px; padding: 8px 20px; color: #a8bddb; font-weight: 600; }
QPushButton#seg:hover { background: rgba(255,255,255,20); color: #ffffff; }
QPushButton#seg:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #1fa5e8); border-color: transparent; color: #ffffff; }
QPushButton#chip { background: rgba(255,255,255,12); border: 1px solid rgba(120,160,255,60); border-radius: 14px; padding: 6px 14px; color: #a8bddb; }
QPushButton#chip:hover { background: rgba(59,130,246,70); color: #ffffff; }
QPushButton#suggest { background: rgba(255,255,255,10); border: 1px solid rgba(120,160,255,50); border-radius: 14px; padding: 12px 14px; text-align: left; color: #e6eefb; }
QPushButton#suggest:hover { background: rgba(59,130,246,70); border-color: rgba(120,180,255,140); }
QPushButton#star:checked { color: #f5c518; }

QCheckBox { spacing: 9px; background: transparent; }
QCheckBox::indicator { width: 17px; height: 17px; border: 1.5px solid rgba(140,175,255,130); border-radius: 5px; background: rgba(6,12,30,150); }
QCheckBox::indicator:hover { border-color: #60a5fa; }
QCheckBox::indicator:checked { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2563eb, stop:1 #22b8f0); border-color: transparent; }

QFrame#card { background: rgba(255,255,255,9); border: 1px solid rgba(120,160,255,45); border-radius: 14px; }
QFrame#card QLabel { background: transparent; }
QLabel#bigNum { font-size: 26px; font-weight: 700; color: #ffffff; }
QLabel#cardTitle { color: #8ea3c0; font-size: 12px; }

QTabWidget::pane { border: none; }
QTabBar::tab { background: transparent; color: #8ea3c0; padding: 9px 18px; border-bottom: 2px solid transparent; font-weight: 600; }
QTabBar::tab:selected { color: #ffffff; border-bottom: 2px solid #3b82f6; }
QTabBar::tab:hover { color: #ffffff; }
QHeaderView::section { background: rgba(255,255,255,10); color: #a8bddb; border: none; border-bottom: 1px solid rgba(120,160,255,50); padding: 7px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(140,175,255,70); border-radius: 4px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: rgba(140,175,255,130); }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(140,175,255,70); border-radius: 4px; min-width: 36px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: transparent; width: 10px; }
QProgressBar { background: rgba(255,255,255,14); border: none; border-radius: 3px; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #22d3ee); border-radius: 3px; }
QStatusBar { background: rgba(4,8,20,200); border-top: 1px solid rgba(120,160,255,35); }
QStatusBar QLabel { color: #8ea3c0; background: transparent; }
QScrollArea { border: none; background: transparent; }
"""
