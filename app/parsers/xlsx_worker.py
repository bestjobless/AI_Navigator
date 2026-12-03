"""Excel extraction via xlwings, run as a separate process (hidden, read-only,
no macros, no link updates). Parent enforces timeout and kills Excel on hang.

usage: --xlsx-worker <xlsx> <out.json> <pidfile>
"""
from __future__ import annotations

import json
import sys

BATCH_ROWS = 500
MAX_CELLS = 3_000_000


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).replace("\r", " ").replace("\n", " ").strip()


def run(argv) -> int:
    import xlwings as xw

    path, out, pidfile = argv[0], argv[1], argv[2]
    app = xw.App(visible=False, add_book=False)
    try:
        with open(pidfile, "w") as f:
            f.write(str(app.pid))
        app.display_alerts = False
        app.screen_updating = False
        try:
            app.api.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        except Exception:
            pass
        wb = app.books.open(path, update_links=False, read_only=True,
                            ignore_read_only_recommended=True)
        sheets, cells = [], 0
        for sh in wb.sheets:
            try:
                ur = sh.used_range
                nrows, ncols = ur.rows.count, ur.columns.count
            except Exception:
                continue
            lines = []
            if cells + nrows * ncols <= MAX_CELLS:
                for r0 in range(0, nrows, BATCH_ROWS):
                    r1 = min(r0 + BATCH_ROWS, nrows)
                    rng = sh.range((ur.row + r0, ur.column), (ur.row + r1 - 1, ur.column + ncols - 1))
                    vals = rng.value
                    if not isinstance(vals, list):
                        vals = [[vals]]
                    elif vals and not isinstance(vals[0], list):
                        vals = [vals] if ncols > 1 else [[v] for v in vals]
                    for row in vals:
                        cells_txt = [_fmt(c) for c in row]
                        if any(cells_txt):
                            lines.append(" | ".join(cells_txt))
                cells += nrows * ncols
            if lines:
                sheets.append({"name": sh.name, "lines": lines})
        wb.close()
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"sheets": sheets}, f, ensure_ascii=False)
        return 0
    finally:
        try:
            app.quit()
        except Exception:
            try:
                app.kill()
            except Exception:
                pass
