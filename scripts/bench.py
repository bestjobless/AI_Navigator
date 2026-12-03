"""Scale benchmark: synthetic index of N files (default 100,000) -> build time, DB size, search latency, RAM.

usage: python scripts/bench.py [N_FILES] [--keep]
Writes only to a temp data dir (LAN_DATA_DIR); the real index is never touched. Files are rows only (no disk files),
so the file-permission check (can_read) is stubbed and measured separately on a real file.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import random
import shutil
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

N = int(next((a for a in sys.argv[1:] if a.isdigit()), 100_000))
KEEP = "--keep" in sys.argv
tmp = tempfile.mkdtemp(prefix="lan_bench_")
os.environ["LAN_DATA_DIR"] = tmp


def rss_mb() -> float:
    class PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]
    pmc = PMC()
    pmc.cb = ctypes.sizeof(pmc)
    k32, ps = ctypes.windll.kernel32, ctypes.windll.psapi
    k32.GetCurrentProcess.restype = wt.HANDLE
    ps.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), wt.DWORD]
    ps.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.WorkingSetSize / 1048576


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def main():
    from app.config import Settings
    from app.core import Core
    import app.retrieval.search as sm
    print(f"== bench: {N:,} files, data dir {tmp}")
    base_rss = rss_mb()
    core = Core(Settings(roots=["X:\\bench"], use_embeddings=False, use_llm=False))
    c = core.conn()
    rnd = random.Random(7)
    syl = list("가나다라마바사아자차카타파하고노도로모보소오조초코토포호구누두루무부수우주추쿠투푸후기니디리미비시이지치키티피히")
    vocab = ["".join(rnd.choice(syl) for _ in range(rnd.choice((2, 2, 3, 3, 4)))) for _ in range(6000)]
    exts = [".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".hwp", ".png"]

    t0 = time.time()
    c.execute("BEGIN")
    nfold = max(50, N // 50)
    fids = []
    for i in range(nfold):
        parent = fids[rnd.randrange(len(fids))] if fids and rnd.random() < 0.8 else None
        pp = c.execute("SELECT path FROM folders WHERE id=?", (parent,)).fetchone()[0] if parent else "X:\\bench"
        path = f"{pp}\\{rnd.choice(vocab)}{i}"
        fids.append(c.execute("INSERT INTO folders(parent_id,name,path) VALUES(?,?,?)", (parent, path.rsplit('\\', 1)[1], path)).lastrowid)
    folder_path = dict(c.execute("SELECT id,path FROM folders"))
    sample_names, sample_chunks = [], []
    nchunk = 0
    for i in range(N):
        fid_f = fids[rnd.randrange(len(fids))]
        ext = rnd.choice(exts)
        words = [rnd.choice(vocab) for _ in range(rnd.choice((1, 2, 3)))]
        name = "_".join(words) + f"_{i}" + ext
        status = rnd.choices(["indexed", "meta", "pending", "error"], [70, 18, 8, 4])[0]
        fid = c.execute("INSERT INTO files(folder_id,name,path,ext,size,mtime,sha256,status,parser_version,chunk_version,indexed_at)"
                        " VALUES(?,?,?,?,?,?,?,?,2,1,?)",
                        (fid_f, name, f"{folder_path[fid_f]}\\{name}", ext, rnd.randrange(1_000, 50_000_000),
                         time.time() - rnd.randrange(0, 5 * 365 * 86400), f"{i:064x}", status, time.time())).lastrowid
        c.execute("INSERT INTO files_fts(rowid,tokens) VALUES(?,?)", (fid, " ".join(words + [folder_path[fid_f].rsplit('\\', 1)[1]])))
        if i % 200 == 0:
            sample_names.append(words)
        if status == "indexed":
            for k in range(2):
                text_words = [rnd.choice(vocab) for _ in range(60)]
                cid = c.execute("INSERT INTO chunks(file_id,idx,location,text,embedded) VALUES(?,?,?,?,0)",
                                (fid, k, f"p.{k + 1}", " ".join(text_words))).lastrowid
                c.execute("INSERT INTO chunks_fts(rowid,tokens) VALUES(?,?)", (cid, " ".join(text_words)))
                nchunk += 1
                if i % 200 == 0 and k == 0:
                    sample_chunks.append(text_words[:3])
        if i % 20000 == 0 and i:
            print(f"   built {i:,}")
    c.commit()
    build = time.time() - t0
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    size_mb = sum(os.path.getsize(os.path.join(tmp, f)) for f in os.listdir(tmp) if f.startswith("navigator.db")) / 1048576
    print(f"build {build:.0f}s · {N:,} files · {nchunk:,} chunks · DB {size_mb:.0f}MB")

    real_file = os.path.join(ROOT, "README.md")
    real_can_read = sm.can_read
    t = time.time()
    for _ in range(30):
        real_can_read(real_file)
    per_check_ms = (time.time() - t) / 30 * 1000
    sm.can_read = lambda p: True
    srch = sm.Searcher(core)

    def bench(label, qs, **kw):
        lat = []
        hits_n = 0
        for q in qs:
            t = time.perf_counter()
            r = srch.search(q, **kw)
            lat.append((time.perf_counter() - t) * 1000)
            hits_n += bool(r)
        print(f"{label:<28} p50 {statistics.median(lat):7.1f} ms  p95 {pct(lat, .95):7.1f} ms  max {max(lat):7.1f} ms  hit-rate {hits_n / len(qs):.0%}")
        return lat

    nq = [" ".join(w[:2]) for w in sample_names][:150]
    cq = [" ".join(w) for w in sample_chunks][:150]
    srch.search("워밍업", content=True)       # load Kiwi once (counted in RAM, not in latency)
    rss_after_warm = rss_mb()
    bench("파일명 검색", nq, top_k=50, content=False)
    bench("문서 내용 검색(키워드)", cq, top_k=30, content=True)
    bench("파일명 + 필터(pdf, 1년)", nq, top_k=50, content=False,
          flt={"exts": {".pdf", ".docx"}, "since": time.time() - 365 * 86400})
    peak = rss_mb()
    print(f"can_read(real file) {per_check_ms:.2f} ms each  (x30 hits = +{per_check_ms * 30:.0f} ms worst case, local disk)")
    print(f"RAM working set: start {base_rss:.0f}MB · after Kiwi+warm {rss_after_warm:.0f}MB · after searches {peak:.0f}MB")
    if not KEEP:
        core.conn().close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
