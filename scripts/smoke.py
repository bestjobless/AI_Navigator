"""Headless end-to-end check on a real folder: scan -> index (+Excel, +embeddings) -> search -> answer."""
import os, sys, tempfile, time
os.environ.setdefault("LAN_DATA_DIR", tempfile.mkdtemp(prefix="lan_smoke_"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import Settings
from app.core import Core
from app.service import IndexService
from app.retrieval.search import Searcher
from app.llm.answer import answer

root = sys.argv[1]
qs = sys.argv[2:] or ["AI 최신 동향", "수료증 어디 있어?"]
core = Core(Settings(roots=[root]))
svc = IndexService(core); t0 = time.time(); svc.start()
time.sleep(4)
while svc.q.qsize() or svc.current or svc.scanning or (core.settings.use_embeddings and core.ollama.available() and svc.stats()["embedded"] < svc.stats()["chunks"]):
    time.sleep(2)
    if time.time() - t0 > 900: break
print("elapsed %.0fs" % (time.time() - t0), svc.stats())
for p, e in svc.errors()[0]: print("ERR", os.path.basename(p), "->", e)
s = Searcher(core)
for q in qs:
    hits = s.search(q)
    print("\nQ:", q)
    for h in hits[:5]: print("  ", h.name, [l for l, _ in h.snippets], round(h.score, 4))
    print("  A:", answer(core, q, hits))
svc.stop()
