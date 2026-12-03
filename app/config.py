"""Settings + user data folder (DB, vectors, logs live outside install dir)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

PARSER_VERSION = 2
CHUNK_VERSION = 1

# content is parsed for these; every other file is indexed by name/path only
PARSE_EXTS = {
    ".pdf", ".docx", ".pptx", ".xlsx", ".xlsm", ".xls", ".hwpx", ".hwp",
    ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff",
    ".txt", ".md", ".csv", ".log", ".json", ".xml", ".py", ".yml", ".yaml", ".ini",
}


def data_dir() -> Path:
    base = os.environ.get("LAN_DATA_DIR") or str(
        Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LocalAINavigator"
    )
    d = Path(base)
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Settings:
    roots: list = field(default_factory=list)
    exclude_dirs: list = field(default_factory=lambda: [
        "$RECYCLE.BIN", "System Volume Information", ".git", "node_modules",
        "__pycache__", ".venv", "venv",
    ])
    ollama_url: str = "http://127.0.0.1:11434"
    chat_model: str = "qwen3-vl:4b-instruct"   # ~2x faster than qwen3:8b on CPU; installed on this PC
    embed_model: str = "qwen3-embedding:0.6b"
    use_embeddings: bool = True
    use_llm: bool = True
    scan_interval_min: int = 1440          # local disks
    network_scan_interval_min: int = 60    # shared folders (events may be missed)
    mask_sensitive: bool = True
    max_file_mb: int = 200
    max_chunks_per_file: int = 300        # a 200MB log must not become 300k chunks (DB bloat); only the head is indexed
    max_text_read_kb: int = 1024          # plain text/CSV: read at most this much from the start
    chunk_chars: int = 900
    chunk_overlap: float = 0.12
    top_k: int = 10
    excel_timeout_sec: int = 120
    ocr_enabled: bool = True
    ocr_vision_model: str = ""   # optional Ollama vision fallback, e.g. qwen3-vl:4b-instruct
    ocr_max_pages: int = 200

    @staticmethod
    def path() -> Path:
        return data_dir() / "config.json"

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        p = cls.path()
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8-sig"))
                names = {f.name for f in fields(cls)}
                for k, v in raw.items():
                    if k in names:
                        setattr(s, k, v)
            except Exception:
                pass
        if os.environ.get("LAN_OLLAMA_URL"):          # portable package: bundled Ollama on its own port
            s.ollama_url = os.environ["LAN_OLLAMA_URL"]
        return s

    def save(self) -> None:
        d = asdict(self)
        if os.environ.get("LAN_OLLAMA_URL"):          # don't persist the env-only override
            d["ollama_url"] = Settings().ollama_url
        self.path().write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
