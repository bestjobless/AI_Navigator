"""Prompt builders for the AI assistant: follow-up questions, document summary, document comparison.
Only permitted (readable) documents are used; file paths are never sent to the LLM.
Every answer carries Sources (file + page/location + the evidence sentence) so it can be verified."""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass

from ..database.tokens import query_tokens
from ..retrieval.search import Hit, Searcher

SYSTEM = (
    "당신은 사내 문서 검색 도우미입니다. 아래 [근거]에 있는 내용만 사용해 한국어로 간결하게 답하세요. "
    "근거로 답할 수 없으면 '근거 부족'이라고 답하고 추측하지 마세요. "
    "파일 경로는 쓰지 말고, 답변에 사용한 근거마다 문장 끝에 [1] 처럼 번호를 표기하세요. 이전 대화가 있으면 이어서 답하세요."
)
MAX_HISTORY = 6          # last N messages kept in the prompt


@dataclass
class Source:
    hit: Hit
    location: str = ""       # "p.3", "슬라이드 2", "시트 Sheet1" ...
    evidence: str = ""       # the sentence of the document that best matches the question

    @property
    def page(self) -> int | None:
        m = re.match(r"p\.(\d+)", self.location or "")
        return int(m[1]) if m else None


def doc_chunks(core, file_id: int, max_chars: int, limit: int = 60) -> list[tuple]:
    """Leading chunks [(location, text)] of a document within a character budget."""
    out, n = [], 0
    for loc, t in core.conn().execute("SELECT location,text FROM chunks WHERE file_id=? ORDER BY idx LIMIT ?", (file_id, limit)):
        if n + len(t) > max_chars:
            if max_chars - n > 80:
                out.append((loc, t[:max_chars - n]))
            break
        out.append((loc, t))
        n += len(t)
    return out


def doc_text(core, file_id: int, max_chars: int) -> str:
    return "\n".join(t for _, t in doc_chunks(core, file_id, max_chars)).strip()


_SENT = re.compile(r"(?<=[.!?。])\s+|\n+")


def best_evidence(chunks: list[tuple], words: list[str], max_len: int = 170) -> tuple[str, str]:
    """-> (location, sentence) of the sentence that overlaps the question words most."""
    words = [w.lower() for w in words if len(w) >= 2]
    best, best_sc = ("", ""), -1
    for loc, text in chunks:
        for s in _SENT.split(text):
            s = s.strip()
            if len(s) < 6:
                continue
            sc = sum(1 for w in words if w in s.lower())
            if sc > best_sc:
                best, best_sc = (loc, s), sc
    loc, s = best
    if len(s) > max_len:
        low = s.lower()
        pos = min((low.find(w) for w in words if low.find(w) >= 0), default=0)
        start = max(0, pos - 40)
        s = ("…" if start else "") + s[start:start + max_len] + "…"
    return loc, s


def context(core, hits: list[Hit], question: str = "", max_docs: int = 4, per_doc: int = 900):
    """-> (ctx_text, [Source]). Uses search snippets when present, else the document's leading chunks."""
    words = query_tokens(question) if question else []
    srcs, parts = [], []
    for h in hits:
        if len(srcs) >= max_docs:
            break
        chunks = list(h.snippets[:2]) if h.snippets else doc_chunks(core, h.file_id, per_doc, limit=3)
        chunks = [(loc, t[:per_doc]) for loc, t in chunks if t]
        if not chunks:
            continue
        loc, ev = best_evidence(chunks, words)
        srcs.append(Source(h, loc or chunks[0][0], ev))
        body = "\n".join(f"({loc_}) {t}" for loc_, t in chunks)
        parts.append(f"[{len(srcs)}] {h.name} (수정 {datetime.date.fromtimestamp(h.mtime or 0)})\n{body}")
    return "\n\n".join(parts), srcs


def _messages(question: str, history: list[tuple], ctx: str):
    msgs = [{"role": "system", "content": SYSTEM}]
    for role, text in history[-MAX_HISTORY:]:
        msgs.append({"role": role, "content": text})
    msgs.append({"role": "user", "content": f"질문: {question}\n\n[근거]\n{ctx or '(관련 문서를 찾지 못했습니다)'}"})
    return msgs


def ask(core, question: str, history: list[tuple], selected: list[Hit], max_docs: int = 4):
    """Follow-up question: selected docs first, then fresh content search for the question.
    -> (messages, [Source]). history = [(role, text)] of previous plain turns."""
    pool: list[Hit] = list(selected)
    seen = {h.file_id for h in pool}
    try:
        for h in Searcher(core).search(question, top_k=6, content=True):
            if h.file_id not in seen:
                pool.append(h)
                seen.add(h.file_id)
    except Exception:
        pass
    ctx, srcs = context(core, pool, question, max_docs)
    return _messages(question, history, ctx), srcs


def with_hits(core, question: str, history: list[tuple], hits: list[Hit], max_docs: int = 4):
    """Answer a question using exactly these (already searched) hits."""
    ctx, srcs = context(core, hits, question, max_docs)
    return _messages(question, history, ctx), srcs


def summarize(core, hit: Hit):
    chunks = doc_chunks(core, hit.file_id, 3500)
    if not chunks:
        return None, []
    text = "\n".join(t for _, t in chunks)
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"다음 문서를 핵심 위주로 5줄 이내로 요약하세요.\n\n[근거]\n[1] {hit.name}\n{text}"}]
    return msgs, [Source(hit, chunks[0][0], best_evidence(chunks[:2], [])[1])]


def compare(core, hits: list[Hit]):
    parts, srcs = [], []
    for h in hits[:4]:
        chunks = doc_chunks(core, h.file_id, 1500)
        if chunks:
            srcs.append(Source(h, chunks[0][0], best_evidence(chunks[:2], [])[1]))
            parts.append(f"[{len(srcs)}] {h.name} (수정 {datetime.date.fromtimestamp(h.mtime or 0)})\n" + "\n".join(t for _, t in chunks))
    if len(srcs) < 2:
        return None, srcs
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": "다음 문서들을 비교하세요. 공통점, 차이점, 최신/변경 사항을 항목별로 간결하게 정리하세요.\n\n[근거]\n"
             + "\n\n".join(parts)}]
    return msgs, srcs
