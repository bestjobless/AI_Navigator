"""Grounded Korean answer. Only permitted chunks are sent; paths are never given to the LLM."""
from __future__ import annotations

import datetime

SYSTEM = (
    "당신은 사내 문서 검색 도우미입니다. 아래 [근거]에 있는 내용만 사용해 한국어로 간결하게 답하세요. "
    "근거로 답할 수 없으면 '근거 부족'이라고 답하고 추측하지 마세요. "
    "파일 경로는 쓰지 말고, 출처는 [1] 처럼 번호로만 표기하세요."
)


def build_context(hits, max_sources: int = 4, max_chars: int = 700):
    src, parts = [], []
    for h in hits:
        label = h.name
        if h.snippets:
            for loc, text in h.snippets[:2]:
                if len(src) >= max_sources:
                    break
                src.append(h)
                parts.append(f"[{len(src)}] {label} ({loc}, 수정 {datetime.date.fromtimestamp(h.mtime)})\n{text[:max_chars]}")
        elif len(src) < max_sources:
            src.append(h)
            parts.append(f"[{len(src)}] {label} (파일명 일치, 내용 미색인)")
    return src, "\n\n".join(parts)


def answer_stream(core, query: str, hits):
    """Generator of answer pieces, or None when the LLM is unavailable/disabled."""
    s = core.settings
    if not s.use_llm or not core.ollama.available():
        return None
    _, ctx = build_context(hits)
    return core.ollama.chat_stream([
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"질문: {query}\n\n[근거]\n{ctx}"},
    ])


def answer(core, query: str, hits) -> str | None:
    """None = LLM unavailable/disabled; caller shows results only."""
    s = core.settings
    if not hits:
        return "관련 문서를 찾지 못했습니다."
    if not s.use_llm or not core.ollama.available():
        return None
    _, ctx = build_context(hits)
    try:
        return core.ollama.chat([
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"질문: {query}\n\n[근거]\n{ctx}"},
        ])
    except Exception as e:
        return f"(답변 생성 실패: {e})"
