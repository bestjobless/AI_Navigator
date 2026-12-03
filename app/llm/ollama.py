"""Local Ollama client (127.0.0.1 only)."""
from __future__ import annotations

import json
import time

import requests


class OllamaClient:
    def __init__(self, settings):
        self.s = settings
        self.http = requests.Session()
        self.http.trust_env = False  # never go through a system proxy
        self._ok_until = 0.0
        self._ok = False

    @property
    def url(self) -> str:
        return self.s.ollama_url.rstrip("/")

    def models(self) -> list[str]:
        r = self.http.get(self.url + "/api/tags", timeout=3)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]

    def available(self, cache_sec: float = 15) -> bool:
        now = time.time()
        if now < self._ok_until:
            return self._ok
        try:
            self.models()
            self._ok = True
        except Exception:
            self._ok = False
        self._ok_until = now + cache_sec
        return self._ok

    def has_model(self, name: str) -> bool:
        try:
            names = self.models()
        except Exception:
            return False
        return name in names or f"{name}:latest" in names

    def embed(self, texts: list[str]) -> list[list[float]]:
        r = self.http.post(self.url + "/api/embed",
                           json={"model": self.s.embed_model, "input": texts}, timeout=300)
        r.raise_for_status()
        return r.json()["embeddings"]

    _OPTS = {"temperature": 0.2, "num_ctx": 4096, "num_predict": 450}

    def chat(self, messages: list[dict]) -> str:
        r = self.http.post(self.url + "/api/chat", json={
            "model": self.s.chat_model, "messages": messages, "stream": False, "think": False,
            "keep_alive": "30m", "options": self._OPTS,
        }, timeout=600)
        r.raise_for_status()
        return r.json()["message"]["content"].strip()

    def chat_stream(self, messages: list[dict]):
        """Yield answer text pieces as they are generated (first words appear in ~1s instead of waiting for all)."""
        with self.http.post(self.url + "/api/chat", json={
                "model": self.s.chat_model, "messages": messages, "stream": True, "think": False,
                "keep_alive": "30m", "options": self._OPTS}, stream=True, timeout=600) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                piece = d.get("message", {}).get("content", "")
                if piece:
                    yield piece
                if d.get("done"):
                    break

    def warm(self) -> None:
        """Load the chat model into memory ahead of the first question (best effort)."""
        try:
            self.http.post(self.url + "/api/generate", json={"model": self.s.chat_model, "prompt": "",
                                                              "keep_alive": "30m", "stream": False}, timeout=120)
        except Exception:
            pass
