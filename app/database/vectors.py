"""ChromaDB: embeddings + (file_id, chunk_id) only. Paths always come from SQLite."""
from __future__ import annotations

import chromadb
from chromadb.config import Settings as CSettings


class VectorStore:
    def __init__(self, path):
        self.client = chromadb.PersistentClient(
            path=str(path), settings=CSettings(anonymized_telemetry=False))
        self.col = self._open()

    def _open(self):
        return self.client.get_or_create_collection("chunks", metadata={"hnsw:space": "cosine"})

    def count(self) -> int:
        return self.col.count()

    def add(self, ids, embeddings, metadatas) -> None:
        self.col.upsert(ids=ids, embeddings=embeddings, metadatas=metadatas)

    def delete_file(self, file_id: int) -> None:
        self.col.delete(where={"file_id": file_id})

    def query(self, embedding, n: int = 40) -> list[int]:
        if self.col.count() == 0:
            return []
        r = self.col.query(query_embeddings=[embedding], n_results=min(n, self.col.count()))
        return [m["chunk_id"] for m in r["metadatas"][0]]

    def reset(self) -> None:
        self.client.delete_collection("chunks")
        self.col = self._open()
