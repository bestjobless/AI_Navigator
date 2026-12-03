"""Shared context: settings, per-thread SQLite connections, lazy Chroma, Ollama."""
from __future__ import annotations

import logging
import threading

from .config import Settings, data_dir
from .database.db import connect, init_db
from .llm.ollama import OllamaClient


class Core:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings.load()
        self.data = data_dir()
        self.db_path = self.data / "navigator.db"
        self._local = threading.local()
        self._vectors = None
        self._vlock = threading.Lock()
        self.ollama = OllamaClient(self.settings)
        logdir = self.data / "logs"
        logdir.mkdir(exist_ok=True)
        logging.basicConfig(filename=str(logdir / "app.log"), level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                            encoding="utf-8")
        init_db(self.conn())

    def conn(self):
        c = getattr(self._local, "conn", None)
        if c is None:
            c = connect(self.db_path)
            self._local.conn = c
        return c

    @property
    def vectors(self):
        with self._vlock:
            if self._vectors is None:
                from .database.vectors import VectorStore
                try:
                    self._vectors = VectorStore(self.data / "chroma")
                except Exception:                                  # corrupted vector store: quarantine + rebuild from SQLite
                    logging.getLogger("core").exception("chroma open failed; rebuilding")
                    import shutil, time
                    bad = self.data / f"chroma_corrupt_{int(time.time())}"
                    shutil.move(str(self.data / "chroma"), str(bad))
                    self.conn().execute("UPDATE chunks SET embedded=0")
                    self.conn().commit()
                    self._vectors = VectorStore(self.data / "chroma")
            return self._vectors

    def apply_settings(self, settings: Settings) -> None:
        self.settings = settings
        self.ollama.s = settings
