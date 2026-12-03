"""Entry point. Also hosts the Excel worker mode used by the xlwings parser subprocess."""
from __future__ import annotations

import sys


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--xlsx-worker":
        from app.parsers.xlsx_worker import run
        try:
            return run(sys.argv[2:])
        except BaseException as e:          # never show a crash dialog; parent reads the last stderr line
            msg = str(e).replace(chr(10), " ")[:300] or type(e).__name__
            if "컴퓨터를 보호" in msg or "xlmain" in msg:
                msg = "Excel 보안 정책으로 열 수 없는 파일(보호/차단)"
            if sys.stderr:
                print(msg, file=sys.stderr)
            return 1

    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.core import Core
    from app.service import IndexService
    from app.ui.main_window import MainWindow

    qapp = QApplication(sys.argv)
    qapp.setApplicationName("Local AI Navigator")
    from app.config import data_dir
    lock = QLockFile(str(data_dir() / "app.lock"))          # one instance per data dir: no double indexing
    lock.setStaleLockTime(30000)                            # a crashed instance's lock is reclaimed automatically
    if not lock.tryLock(300):
        QMessageBox.information(None, "Local AI Navigator", "이미 실행 중입니다. 기존 창을 사용하세요.")
        return 0
    core = Core()
    svc = IndexService(core)
    win = MainWindow(core, svc)
    win.show()
    svc.start()
    code = qapp.exec()
    svc.stop()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
