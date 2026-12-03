import os
import shutil

import pytest

from app.config import Settings
from app.core import Core
from app.ingestion.indexer import index_file, mark_deleted, move_file
from app.retrieval.search import Searcher
from app.scanner.scan import reconcile
from app.security.access import mask_sensitive


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LAN_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "docs"
    root.mkdir()
    s = Settings(roots=[str(root)], use_embeddings=False, use_llm=False)
    return Core(s), root


def run_scan(core, root):
    todo, gone = reconcile(core, str(root))
    for p in todo:
        index_file(core, p)
    for p in gone:
        mark_deleted(core, p)
    return todo, gone


def make_docs(root):
    import docx
    from pptx import Presentation
    (root / "회의록_2026.txt").write_text("신규 차량 인포테인먼트 검증 일정을 논의했다. 담당자는 김철수.", encoding="utf-8")
    d = docx.Document()
    d.add_heading("테스트 계획서", 1)
    d.add_paragraph("블루투스 연결 시나리오와 재생 일시정지 검증 절차를 기술한다.")
    d.save(str(root / "테스트계획서.docx"))
    p = Presentation()
    sl = p.slides.add_slide(p.slide_layouts[1])
    sl.shapes.title.text = "분기 보고"
    sl.placeholders[1].text = "매출 증가와 품질 개선 현황"
    p.save(str(root / "분기보고.pptx"))
    (root / "demo.mp4").write_bytes(b"\x00" * 10)


def test_scan_and_search_korean(env):
    core, root = env
    make_docs(root)
    todo, _ = run_scan(core, root)
    assert len(todo) == 4
    s = Searcher(core)
    h = s.search("블루투스 연결 시나리오가 있는 문서")
    assert h and h[0].name == "테스트계획서.docx"
    assert h[0].snippets and h[0].snippets[0][0]
    h = s.search("인포테인먼트 일정")
    assert h[0].name == "회의록_2026.txt"
    h = s.search("분기보고")           # filename
    assert h[0].name == "분기보고.pptx"
    h = s.search("매출 증가")
    assert h[0].name == "분기보고.pptx" and h[0].snippets[0][0] == "슬라이드 1"
    assert s.search("demo.mp4")[0].name == "demo.mp4"      # name-only file
    assert s.search("존재하지않는단어xyz") == []


def test_change_detection(env):
    core, root = env
    make_docs(root)
    run_scan(core, root)
    assert run_scan(core, root) == ([], [])                 # nothing changed
    f = root / "회의록_2026.txt"
    f.write_text("완전히 다른 내용: 배터리 충전 시험", encoding="utf-8")
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 10))
    todo, _ = run_scan(core, root)
    assert [os.path.basename(p) for p in todo] == ["회의록_2026.txt"]
    s = Searcher(core)
    assert s.search("배터리 충전")[0].name == "회의록_2026.txt"
    assert not any("인포테인먼트" in t for h in s.search("인포테인먼트") for _, t in h.snippets)
    f.unlink()
    _, gone = run_scan(core, root)
    assert len(gone) == 1
    assert all(h.name != "회의록_2026.txt" for h in s.search("배터리 충전"))


def test_move_keeps_chunks(env):
    core, root = env
    make_docs(root)
    run_scan(core, root)
    src = root / "테스트계획서.docx"
    (root / "sub").mkdir()
    dst = root / "sub" / "계획서_이동.docx"
    shutil.move(src, dst)
    assert move_file(core, str(src), str(dst))
    h = Searcher(core).search("블루투스 연결")
    assert h[0].path == str(dst)


def test_unsupported_and_errors(env):
    core, root = env
    (root / "old.hwp").write_bytes(b"x")
    (root / "bad.pdf").write_bytes(b"not a pdf")
    run_scan(core, root)
    rows = dict(core.conn().execute("SELECT name,status FROM files").fetchall())
    assert rows == {"old.hwp": "meta", "bad.pdf": "error"}   # unsupported = name-only, not a failure
    assert Searcher(core).search("old.hwp")[0].name == "old.hwp"   # still findable by name


def test_unreadable_excluded(env, monkeypatch):
    core, root = env
    make_docs(root)
    run_scan(core, root)
    import app.retrieval.search as sm
    monkeypatch.setattr(sm, "can_read", lambda p: not p.endswith(".docx"))
    assert all(not h.name.endswith(".docx") for h in Searcher(core).search("블루투스 연결"))


def test_mask():
    assert mask_sensitive("주민 900101-1234567 카드 1234-5678-9012-3456") == "주민 900101-******* 카드 ****-****-****-****"


def test_chunker_table_header():
    from app.ingestion.chunker import chunk_segments
    from app.parsers.base import Segment
    text = "이름 | 값\n" + "\n".join(f"항목{i} | {i}" * 5 for i in range(200))
    ch = chunk_segments([Segment("시트 A", text, table=True)], 300)
    assert len(ch) > 3 and all(t.startswith("이름 | 값") for _, t in ch)


def _text_image(path):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1400, 400), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype("C:/Windows/Fonts/malgun.ttf", 64)
    d.text((40, 60), "배터리 충전 시험 성적서", fill="black", font=f)
    d.text((40, 200), "문서번호 QA-2026-0417", fill="black", font=f)
    img.save(path)


def test_ocr_image_and_scanned_pdf(env):
    core, root = env
    _text_image(root / "스캔이미지.png")
    from PIL import Image
    Image.open(root / "스캔이미지.png").save(root / "스캔문서.pdf")   # image-only PDF, no text layer
    run_scan(core, root)
    st = dict(core.conn().execute("SELECT name,status FROM files").fetchall())
    assert st == {"스캔이미지.png": "indexed", "스캔문서.pdf": "indexed"}, st
    s = Searcher(core)
    names = {h.name for h in s.search("배터리 충전 시험 성적서")}
    assert names == {"스캔이미지.png", "스캔문서.pdf"}
    assert s.search("QA-2026-0417")


def test_name_and_folder_before_content(env):
    core, root = env
    (root / "예산").mkdir()
    (root / "예산" / "자료.txt").write_text("완전 다른 내용입니다.", encoding="utf-8")        # folder name only
    (root / "메모.txt").write_text("올해 예산 계획 예산 검토 예산 예산 예산", encoding="utf-8")  # content only
    (root / "예산표.txt").write_text("숫자", encoding="utf-8")                                 # file name
    run_scan(core, root)
    names = [h.name for h in Searcher(core).search("예산")]
    assert names.index("예산표.txt") < names.index("자료.txt") < names.index("메모.txt")


def test_name_only_mode(env):
    core, root = env
    (root / "메모.txt").write_text("올해 예산 계획", encoding="utf-8")
    run_scan(core, root)
    assert Searcher(core).search("예산", content=False) == []
    assert [h.name for h in Searcher(core).search("예산", content=True)] == ["메모.txt"]


def test_filters(env):
    core, root = env
    (root / "보고서.txt").write_text("a", encoding="utf-8")
    (root / "보고서.md").write_text("a", encoding="utf-8")
    run_scan(core, root)
    s = Searcher(core)
    assert len(s.search("보고서", content=False)) == 2
    assert [h.name for h in s.search("보고서", content=False, flt={"exts": {".md"}})] == ["보고서.md"]
    assert s.search("보고서", content=False, flt={"roots": [str(root / "x")]}) == []


def test_nlq_dates():
    import datetime as dt
    from app.retrieval.nlq import parse
    now = dt.datetime(2026, 11, 5, 12, 0)
    q, flt, note = parse("작년에 작성한 차량 테스트 관련 보고서 찾아줘.", now)
    assert q == "차량 테스트 관련 보고서" and "2025" in note
    assert dt.datetime.fromtimestamp(flt["since"]).year == 2025 and dt.datetime.fromtimestamp(flt["until"]).year == 2025
    q, flt, _ = parse("수료증", now)
    assert q == "수료증" and flt == {}
    assert parse("최근 3개월 결과", now)[1]["since"] < now.timestamp()


def test_duplicates_versions_history(env):
    from app.database import userdata
    from app.retrieval import dupes
    core, root = env
    (root / "a").mkdir()
    (root / "b").mkdir()
    (root / "a" / "예산표_v1.txt").write_text("예산 5억", encoding="utf-8")
    (root / "b" / "예산표_v1.txt").write_text("예산 5억", encoding="utf-8")        # duplicate
    (root / "a" / "예산표_v2_최종.txt").write_text("예산 6억 변경", encoding="utf-8")  # newer version
    run_scan(core, root)
    d = dupes.duplicates(core)
    assert len(d) == 1 and len(d[0]["files"]) == 2
    vg = dupes.version_groups(core)
    assert len(vg) == 1 and len(vg[0]) == 3
    vs = dupes.versions_of(core, str(root / "a" / "예산표_v1.txt"))
    assert len(vs) == 3
    # change + move history
    p = root / "a" / "예산표_v1.txt"
    p.write_text("예산 7억 수정", encoding="utf-8")
    index_file(core, str(p))
    dst = root / "a" / "예산표_v1_이동.txt"
    p.rename(dst)
    move_file(core, str(p), str(dst))
    kinds = [k for _, k, _ in userdata.events_for(core.conn(), str(p))] + [k for _, k, _ in userdata.events_for(core.conn(), str(dst))]
    assert "modified" in kinds and "moved" in kinds


def test_history_and_favorites(env):
    from app.database import userdata
    core, root = env
    c = core.conn()
    userdata.add_history(c, "예산")
    userdata.add_history(c, "회의록")
    userdata.add_history(c, "예산")
    assert userdata.recent_history(c) == ["예산", "회의록"]
    assert userdata.toggle_favorite(c, str(root / "x.txt")) is True
    assert userdata.is_favorite(c, str(root / "x.txt"))
    assert userdata.toggle_favorite(c, str(root / "x.txt")) is False


def test_chat_context_and_filters(env):
    from app.llm import chat as llmchat
    core, root = env
    (root / "예산표.txt").write_text("2026년 예산 계획. 담당자는 김철수이다.", encoding="utf-8")
    (root / "회의록.txt").write_text("차량 테스트 회의 일정.", encoding="utf-8")
    run_scan(core, root)
    h = Searcher(core).search("예산", content=True)
    msgs, src = llmchat.with_hits(core, "담당자?", [("user", "이전 질문"), ("assistant", "이전 답")], h)
    assert src and "김철수" in msgs[-1]["content"] and msgs[1]["content"] == "이전 질문"
    assert str(root) not in msgs[-1]["content"]                      # paths never reach the LLM
    msgs, src = llmchat.summarize(core, h[0])
    assert "요약" in msgs[-1]["content"]
    assert Searcher(core).search("예산", content=True, flt={"until": 1.0}) == []   # date upper bound


def test_quality_classification(env):
    from app.parsers.quality import classify
    core, root = env
    (root / "empty.docx").write_bytes(b"")
    (root / "locked.docx").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"x" * 50)
    (root / "fake.xlsx").write_bytes(b"hello not office")
    (root / "bad.pdf").write_bytes(b"not a pdf")
    run_scan(core, root)
    got = {r[0]: classify(r[1]) for r in core.conn().execute("SELECT name,error FROM files")}
    assert got["empty.docx"] == "손상" and got["locked.docx"] == "암호화/보호"
    assert got["fake.xlsx"] == "손상" and got["bad.pdf"] == "손상"
    assert classify("PDF 파싱 실패: only Standard PDF encryption handler is available") == "암호화/보호"
    assert classify("이미지에서 글자 인식 안 됨") == "OCR 실패/글자 없음"
    assert classify("Excel 처리 시간 초과(120s): 암호/대화상자 가능") == "시간 초과"


def test_crash_recovery(tmp_path, monkeypatch):
    """Hard-kill the indexer mid-run; restart must repair leftovers, finish indexing, and never duplicate files."""
    import subprocess
    import sys
    import time
    from pathlib import Path
    from app.recovery import repair_sqlite
    data = tmp_path / "data"
    monkeypatch.setenv("LAN_DATA_DIR", str(data))
    root = tmp_path / "docs"
    root.mkdir()
    for i in range(600):
        (root / f"문서{i:03d}.txt").write_text(f"예산 계획 {i} " + "내용 " * 80, encoding="utf-8")
    child = Path(__file__).parent / "crash_child.py"
    proc = subprocess.Popen([sys.executable, str(child), str(root), str(Path(__file__).parents[1])],
                            env={**os.environ, "LAN_DATA_DIR": str(data)})
    import sqlite3
    t0 = time.time()
    while time.time() - t0 < 90:     # wait until content indexing is really under way, then pull the plug
        time.sleep(0.3)
        try:
            n = sqlite3.connect(data / "navigator.db").execute("SELECT COUNT(*) FROM files WHERE status='indexed'").fetchone()[0]
        except sqlite3.Error:
            continue
        if n >= 40:
            break
    proc.kill()                      # TerminateProcess: no cleanup, like a power cut
    proc.wait()
    done_before = sqlite3.connect(data / "navigator.db").execute("SELECT COUNT(*) FROM files WHERE status='indexed'").fetchone()[0]
    assert 0 < done_before < 600     # genuinely interrupted mid-run
    core = Core(Settings(roots=[str(root)], use_embeddings=False, use_llm=False))
    repair_sqlite(core.conn())
    run_scan(core, root)
    run_scan(core, root)             # second pass must be a no-op
    c = core.conn()
    assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 600
    assert c.execute("SELECT COUNT(DISTINCT path) FROM files").fetchone()[0] == 600
    assert c.execute("SELECT COUNT(*) FROM files WHERE status!='indexed'").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == c.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert len(Searcher(core).search("예산", content=True)) > 0


def test_sources_have_location_and_evidence(env):
    from app.llm import chat as llmchat
    core, root = env
    (root / "예산표.txt").write_text("2026년 예산 계획이다. 담당자는 김철수이다. 총액은 5억원이다.", encoding="utf-8")
    run_scan(core, root)
    h = Searcher(core).search("예산 담당자", content=True)
    msgs, srcs = llmchat.with_hits(core, "담당자는 누구야?", [], h)
    assert srcs and srcs[0].hit.name == "예산표.txt"
    assert "김철수" in srcs[0].evidence and srcs[0].location == "본문"
    assert "[1]" in msgs[-1]["content"]
    m2, s2 = llmchat.summarize(core, h[0])
    assert s2 and s2[0].hit.file_id == h[0].file_id


def test_huge_log_is_capped(env):
    """A 30MB log must not become tens of thousands of chunks: only the head is indexed, quickly."""
    core, root = env
    line = "01-01 12:00:00.000  1234  1234 I BluetoothA2dp: connection state changed to connected device 12:34\n"
    with open(root / "device_logcat.txt", "w", encoding="utf-8") as f:
        for _ in range(300_000):
            f.write(line)
    t0 = time.time() if "time" in globals() else __import__("time").time()
    run_scan(core, root)
    took = __import__("time").time() - t0
    c = core.conn()
    n = c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    assert 0 < n <= core.settings.max_chunks_per_file
    assert c.execute("SELECT status FROM files").fetchone()[0] == "indexed"
    assert took < 30


def test_rank_order_name_partial_path_content(env):
    """name(all words) > name(some words) > folder path > content only."""
    core, root = env
    (root / "테스트 가이드").mkdir()
    (root / "테스트 가이드" / "Manual.txt").write_text("무관한 내용", encoding="utf-8")          # path
    (root / "가이드라인_2024.txt").write_text("무관한 내용", encoding="utf-8")                  # name (some)
    (root / "테스트_가이드_KPI.txt").write_text("무관한 내용", encoding="utf-8")                # name (all)
    (root / "회의록.txt").write_text("테스트 가이드를 참고하세요 테스트 가이드 테스트 가이드", encoding="utf-8")  # content
    run_scan(core, root)
    names = [h.name for h in Searcher(core).search("테스트 가이드", content=True)]
    assert names.index("테스트_가이드_KPI.txt") < names.index("가이드라인_2024.txt") < names.index("Manual.txt") < names.index("회의록.txt")


def test_choseong_and_typo_name_search(env):
    core, root = env
    for n in ("보고서_2024.txt", "회의록_3월.txt", "예산표.txt", "신입사원 가이드.txt", "report_final.txt"):
        (root / n).write_text("x", encoding="utf-8")
    run_scan(core, root)
    s = Searcher(core)
    names = lambda q, **k: [h.name for h in s.search(q, content=False, **k)]
    assert names("ㅂㄱㅅ") == ["보고서_2024.txt"]                 # choseong
    assert "신입사원 가이드.txt" in names("ㅅㅇㅅㅇ ㄱㅇㄷ")        # choseong, two words
    assert names("보구서") == ["보고서_2024.txt"]                 # one vowel typo
    assert names("회이록")[0] == "회의록_3월.txt"
    assert names("reprot")[0] == "report_final.txt"              # latin typo
    assert names("ㅂㄱㅅ", flt={"exts": {".md"}}) == []          # filters still apply
    h = s.search("보구서", content=False)[0]
    assert h.fuzzy and h.name_match
    assert not s.search("보고서", content=False)[0].fuzzy        # exact stays exact
    assert names("전혀없는이름") == []


def test_fuzzy_speed_100k():
    import time
    from app.retrieval.fuzzy import NameIndex, Entry, to_jamo, to_choseong, _mask
    ni = NameIndex(None)
    base = ["보고서", "회의록", "예산표", "가이드", "테스트", "결과", "분석", "계획서", "매뉴얼", "견적서"]
    ents = []
    for i in range(100_000):
        n = f"{base[i % 10]}_{base[(i // 10) % 10]}_{i}.docx"
        j = to_jamo(n)
        ents.append(Entry(i, n, "C:/x/" + n, 0, 0, "indexed", to_choseong(n), j, _mask(j)))
    ni.entries, ni.sig, ni.built = ents, (0, 0, 0), time.time() + 1e9
    ni.ensure = lambda: None
    t0 = time.time()
    r = ni.find("계휙서 결과", 50)
    assert r and time.time() - t0 < 5
    print("fuzzy 100k:", round(time.time() - t0, 2), "s", len(r))


def test_cleanup_scan_and_delete(tmp_path):
    from app import cleanup
    root = tmp_path / "r"
    (root / "a" / "__pycache__").mkdir(parents=True)
    (root / "a" / "__pycache__" / "x.pyc").write_bytes(b"0" * 5000)
    (root / "a" / "~$보고서.docx").write_bytes(b"0" * 10)
    (root / "a" / "보고서.bak").write_bytes(b"0" * 300)
    (root / "a" / "보고서 - 복사본.docx").write_bytes(b"0" * 400)
    (root / "a" / "keep.docx").write_bytes(b"0" * 1000)
    (root / "b").mkdir()
    (root / "b" / "run.log").write_bytes(b"0" * (2 << 20))
    (root / "b" / "small.log").write_bytes(b"0" * 100)                 # < 1MB: not a candidate
    res = cleanup.scan([str(root)])
    by = {(c.cat, os.path.basename(c.path)) for c in res.cands}
    assert ("cache", "__pycache__") in by and ("temp", "~$보고서.docx") in by
    assert ("backup", "보고서.bak") in by and ("backup", "보고서 - 복사본.docx") in by
    assert ("log", "run.log") in by and not any(n == "small.log" for _, n in by)
    assert not any(n == "x.pyc" for _, n in by)                        # inside a cache dir: only the dir is listed
    assert res.dir_size[str(root / "a")] == 5000 + 10 + 300 + 400 + 1000
    assert res.total == res.dir_size[str(root)]
    paths = [c.path for c in res.cands if c.cat in ("cache", "temp")]
    outside = tmp_path / "out.tmp"
    outside.write_bytes(b"x")
    done, bad = cleanup.delete_paths(paths + [str(outside)], [str(root)], permanent=True)
    assert len(done) == 2 and [os.path.basename(p) for p, _ in bad] == ["out.tmp"]   # outside root refused
    assert outside.exists() and not (root / "a" / "__pycache__").exists() and (root / "a" / "keep.docx").exists()
