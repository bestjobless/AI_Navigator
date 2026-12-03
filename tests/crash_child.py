"""Child process for the crash-recovery test: index a folder until the parent kills it."""
import sys
import time

sys.path.insert(0, sys.argv[2])
from app.config import Settings
from app.core import Core
from app.service import IndexService

core = Core(Settings(roots=[sys.argv[1]], use_embeddings=False, use_llm=False))
svc = IndexService(core)
svc.start()
time.sleep(60)
