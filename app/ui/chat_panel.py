"""AI assistant: follow-up questions, document summary / comparison, conversation memory. Streams answers."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout, QWidget

import re

from ..llm import chat as llmchat
from ..llm.chat import Source
from .common import StreamTask, esc, open_path, panel
from .icons import icon, pixmap

WELCOME = ("검색 결과를 선택하고 질문해 보세요. 예) \"이 문서 요약해줘\", \"두 문서 차이점은?\", "
           "\"담당자가 누구야?\". 이전 질문을 이어서 대화할 수 있습니다.")


def build_chat_panel(core, selected_fn, related_cb):
    """Returns the framed widget; the controller is attached as .chat"""
    box, v = panel("AI 어시스턴트", "robot")
    c = Chat(core, selected_fn, related_cb)
    v.addWidget(c, 1)
    box.chat = c
    return box


class Chat(QWidget):
    source_clicked = Signal(object, int)      # (Hit, page or 0): show it in the preview

    def __init__(self, core, selected_fn, related_cb):
        super().__init__()
        self.core, self.selected_fn, self.related_cb = core, selected_fn, related_cb
        self.msgs: list[dict] = []          # display: {'role','text','src':[Source]}
        self.history: list[tuple] = []      # prompt memory: (role, plain text)
        self.task: StreamTask | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.document().setDefaultStyleSheet("a { color: #58a6ff; }")
        self.view.anchorClicked.connect(self._link)
        self.welcome = self._build_welcome()
        lay.addWidget(self.welcome, 1)
        lay.addWidget(self.view, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(3)
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.setSpacing(4)
        for text, fn in (("요약", self.summarize), ("비교", self.compare), ("관련 자료", lambda: self.related_cb()),
                         ("새 대화", self.reset)):
            b = QPushButton(text)
            b.setObjectName("chip")
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        irow = QHBoxLayout()
        self.inp = QLineEdit()
        self.inp.setPlaceholderText("검색된 문서에 대해 질문하세요")
        self.inp.returnPressed.connect(self.send)
        self.send_btn = QPushButton()
        self.send_btn.setIcon(icon("send", "#ffffff", 18))
        self.send_btn.setIconSize(QSize(18, 18))
        self.send_btn.setFixedWidth(46)
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self.send)
        irow.addWidget(self.inp, 1)
        irow.addWidget(self.send_btn)
        lay.addLayout(irow)
        self.render()

    def _build_welcome(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        v.setSpacing(10)
        robot = QLabel()
        robot.setPixmap(pixmap("robot", "#38bdf8", 64))
        robot.setAlignment(Qt.AlignCenter)
        v.addWidget(robot)
        bubble = QLabel("안녕하세요!" + chr(10) + "무엇을 도와드릴까요?" + chr(10) + "문서에 대해 궁금한 점을 질문해 보세요.")
        bubble.setAlignment(Qt.AlignCenter)
        bubble.setWordWrap(True)
        bubble.setStyleSheet("background: rgba(255,255,255,14); border: 1px solid rgba(120,160,255,60); border-radius: 14px; padding: 14px; color: #e6eefb;")
        v.addWidget(bubble)
        for ic, text, fn in (("file", "선택한 문서 요약해줘", self.summarize), ("compare", "선택한 문서끼리 비교해줘", self.compare),
                             ("link", "관련 문서 더 찾아줘", lambda: self.related_cb()),
                             ("search", "담당자가 누구야?", lambda: self.ask("담당자가 누구야?"))):
            b = QPushButton("  " + text)
            b.setObjectName("suggest")
            b.setIcon(icon(ic, "#60a5fa", 18))
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            v.addWidget(b)
        v.addStretch(1)
        return w

    # ---- rendering
    def _sources_html(self, mi: int, m: dict) -> str:
        srcs = m.get("src") or []
        text = m["text"]
        if not srcs or "근거 부족" in text:
            return ""
        cited = sorted({int(x) - 1 for x in re.findall(r"\[(\d+)\]", text)})
        cited = [i for i in cited if 0 <= i < len(srcs)]
        show = cited or list(range(len(srcs)))           # no explicit citation: list everything that was provided
        out = ["<br><br><span style='color:#7f93ad'>근거 " + ("(인용된 출처)" if cited else "(제공된 문서)") + "</span>"]
        for i in show:
            s = srcs[i]
            loc = f" · {esc(s.location)}" if s.location else ""
            out.append(f"<br><a href='src:{mi}:{i}'>[{i + 1}] {esc(s.hit.name)}{loc}</a> <a href='open:{mi}:{i}'>열기</a>")
            if s.evidence:
                out.append(f"<br><span style='color:#8aa0ba'>“{esc(s.evidence)}”</span>")
        return "".join(out)

    def render(self):
        self.welcome.setVisible(not self.msgs)
        self.view.setVisible(bool(self.msgs))
        if not self.msgs:
            return
        h = []
        for mi, m in enumerate(self.msgs):
            text = esc(m["text"]).replace(chr(10), "<br>")
            if m["role"] == "user":
                h.append("<table width='100%'><tr><td align='right'><table><tr><td bgcolor='#1f6feb' style='padding:7px 10px;color:#ffffff'>"
                         f"{text}</td></tr></table></td></tr></table>")
            else:
                h.append("<table width='100%'><tr><td align='left'><table><tr><td bgcolor='#172433' style='padding:7px 10px'>"
                         f"{text or '...'}{self._sources_html(mi, m)}</td></tr></table></td></tr></table>")
        self.view.setHtml("<div style='line-height:140%'>" + "<br>".join(h) + "</div>")
        sb = self.view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _link(self, url):
        kind, mi, i = (url.toString().split(":") + ["0", "0"])[:3]
        try:
            s = self.msgs[int(mi)]["src"][int(i)]
        except (ValueError, IndexError, KeyError):
            return
        if kind == "open":
            try:
                open_path(s.hit.path)
            except OSError:
                pass
        elif kind == "src":
            self.source_clicked.emit(s.hit, s.page or 0)

    def say(self, text: str, src=None):
        """Local (non-LLM) assistant message. src: hits or Sources."""
        srcs = [x if isinstance(x, Source) else Source(x) for x in (src or [])]
        self.msgs.append({"role": "assistant", "text": text, "src": srcs})
        self.render()

    def reset(self):
        if self.task:
            self.task.cancelled = True
        self.msgs, self.history = [], []
        self.bar.hide()
        self.render()

    # ---- asking
    def _unavailable(self) -> bool:
        s = self.core.settings
        if not s.use_llm or not self.core.ollama.available():
            self.say("LLM(Ollama)을 사용할 수 없습니다. 설정 탭의 환경 점검을 확인하세요. 검색 결과는 그대로 사용할 수 있습니다.")
            return True
        return False

    def send(self):
        q = self.inp.text().strip()
        if q:
            self.inp.clear()
            self.ask(q)

    def ask(self, question: str):
        if self.task and self.task.isRunning():
            return
        self.msgs.append({"role": "user", "text": question})
        if self._unavailable():
            return
        sel = self.selected_fn()
        self._run(question, lambda: llmchat.ask(self.core, question, self.history, sel))

    def ask_with_hits(self, question: str, hits):
        """AI search: answer the query from exactly these hits."""
        if self.task and self.task.isRunning():
            self.task.cancelled = True
        self.msgs.append({"role": "user", "text": question})
        if self._unavailable():
            return
        if not hits:
            self.say("관련 문서를 찾지 못했습니다.")
            return
        self._run(question, lambda: llmchat.with_hits(self.core, question, self.history, hits))

    def summarize(self):
        sel = self.selected_fn()
        if not sel:
            self.say("요약할 문서를 결과 목록에서 선택하세요.")
            return
        h = sel[0]
        self.msgs.append({"role": "user", "text": f"'{h.name}' 요약해줘"})
        if self._unavailable():
            return
        self._run(f"'{h.name}' 요약", lambda: llmchat.summarize(self.core, h), remember=False)

    def compare(self):
        sel = self.selected_fn()
        if len(sel) < 2:
            self.say("비교하려면 결과 목록에서 문서 2개 이상을 선택하세요 (Ctrl+클릭).")
            return
        self.msgs.append({"role": "user", "text": "선택한 문서 " + str(len(sel)) + "개 비교해줘"})
        if self._unavailable():
            return
        self._run("선택 문서 비교", lambda: llmchat.compare(self.core, sel), remember=False)

    def _run(self, label: str, builder, remember: bool = True):
        msg = {"role": "assistant", "text": "", "src": []}
        self.msgs.append(msg)
        self.bar.show()
        self.render()
        user_text = next(m["text"] for m in reversed(self.msgs) if m["role"] == "user")

        def gen():
            msgs, src = builder()
            msg["src"] = src
            if not msgs:
                yield "내용이 색인된 문서가 없어 답할 수 없습니다. (내용 색인 대기 중이거나 지원하지 않는 형식일 수 있습니다)"
                return
            yield from self.core.ollama.chat_stream(msgs)

        t = StreamTask(gen)
        self.task = t

        def on_chunk(p):
            if t.cancelled:
                return
            msg["text"] += p
            self.render()

        def on_done():
            self.bar.hide()
            if t.cancelled:
                return
            if remember and msg["text"]:
                self.history += [("user", user_text), ("assistant", msg["text"])]
            self.render()

        def on_fail(m):
            self.bar.hide()
            msg["text"] = f"(답변 생성 실패: {m})"
            self.render()

        t.chunk.connect(on_chunk)
        t.done.connect(on_done)
        t.failed.connect(on_fail)
        t.start()
