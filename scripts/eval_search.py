"""Search accuracy evaluation: success rate (hit@1/3/10, MRR) over many questions.

Two sources of questions:
  --questions FILE.csv   your own real questions. Columns: question, expected, mode
                         expected = file name or path fragment that must appear in the results (any of several, separated by |)
                         mode = name | content | ai   (default: ai)
  --auto N               auto-generate questions from the current index (N sampled files, 2 questions each):
                         a file-name question and a content question taken from a sentence inside the file.
                         (A synthetic baseline; real questions are the true measure.)

usage:
  python scripts/eval_search.py --auto 150
  python scripts/eval_search.py --questions my_questions.csv --out report.md
Uses the real index (read-only queries) from LAN_DATA_DIR or %LOCALAPPDATA%\\LocalAINavigator.
"""
from __future__ import annotations

import argparse
import csv
import os
import random
import re
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def gen_auto(core, n: int, seed: int = 11):
    """-> [(question, [expected path], mode, kind)]"""
    rnd = random.Random(seed)
    c = core.conn()
    rows = c.execute("SELECT id,name,path FROM files WHERE status='indexed' AND id IN (SELECT DISTINCT file_id FROM chunks) "
                     "ORDER BY RANDOM() LIMIT ?", (n * 3,)).fetchall()
    out = []
    for fid, name, path in rows:
        if len([x for x in out if x[3] == "file"]) >= n and len([x for x in out if x[3] == "content"]) >= n:
            break
        stem = re.sub(r"[_\-\.]+", " ", os.path.splitext(name)[0]).strip()
        if len(stem) >= 3 and sum(1 for x in out if x[3] == "file") < n:
            out.append((stem, [path], "name", "file"))
        ch = c.execute("SELECT text FROM chunks WHERE file_id=? ORDER BY idx LIMIT 5", (fid,)).fetchall()
        sents = [s.strip() for t, in ch for s in re.split(r"(?<=[.!?。])\s+|\n+", t) if 15 <= len(s.strip()) <= 120]
        if sents and sum(1 for x in out if x[3] == "content") < n:
            s = rnd.choice(sents)
            words = s.split()
            q = " ".join(words[: max(3, min(6, len(words)))])
            out.append((q, [path], "content", "content"))
    return out


def load_csv(path: str):
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            q = (r.get("question") or "").strip()
            exp = [x.strip() for x in (r.get("expected") or "").split("|") if x.strip()]
            if q and exp:
                out.append((q, exp, (r.get("mode") or "ai").strip().lower(), "csv"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions")
    ap.add_argument("--auto", type=int, default=0)
    ap.add_argument("--no-vec", action="store_true", help="disable vector search (keyword/name only)")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    from app.config import Settings
    from app.core import Core
    from app.retrieval import nlq
    from app.retrieval.search import Searcher
    s = Settings.load()
    if a.no_vec:
        s.use_embeddings = False
    core = Core(s)
    srch = Searcher(core)
    qs = []
    if a.questions:
        qs += load_csv(a.questions)
    if a.auto:
        qs += gen_auto(core, a.auto)
    if not qs:
        sys.exit("no questions: use --questions FILE.csv or --auto N")

    res = []
    for q, exp, mode, kind in qs:
        qq, flt = q, None
        if mode == "ai":
            qq, extra, _ = nlq.parse(q)
            flt = extra or None
        t = time.perf_counter()
        hits = srch.search(qq, top_k=10, content=(mode != "name"), flt=flt)
        ms = (time.perf_counter() - t) * 1000
        rank = None
        for i, h in enumerate(hits, 1):
            if any(e.lower() in h.path.lower() for e in exp):
                rank = i
                break
        res.append((kind, mode, q, rank, ms))

    lines = [f"# 검색 정확도 평가 ({time.strftime('%Y-%m-%d %H:%M')})", "",
             f"질문 {len(res)}개 · 벡터 검색 {'사용' if s.use_embeddings and core.ollama.available() else '미사용'}", "",
             "| 구분 | 질문 수 | 1위 적중 | 3위 내 | 10위 내 | MRR | 평균 ms | p95 ms |", "|---|---|---|---|---|---|---|---|"]
    for kind in sorted({r[0] for r in res}) + ["전체"]:
        sub = [r for r in res if kind == "전체" or r[0] == kind]
        n = len(sub)
        def hit(k):
            return sum(1 for r in sub if r[3] and r[3] <= k) / n
        mrr = sum(1 / r[3] for r in sub if r[3]) / n
        ms = [r[4] for r in sub]
        lines.append(f"| {kind} | {n} | {hit(1):.0%} | {hit(3):.0%} | {hit(10):.0%} | {mrr:.2f} | {statistics.mean(ms):.0f} | "
                     f"{sorted(ms)[min(n - 1, int(n * .95))]:.0f} |")
    miss = [r for r in res if not r[3]]
    lines += ["", f"## 실패 질문 ({len(miss)}개, 앞 30개)", ""] + [f"- [{r[0]}/{r[1]}] {r[2]}" for r in miss[:30]]
    text = "\n".join(lines)
    print(text)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
