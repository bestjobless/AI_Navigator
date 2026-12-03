"""Fill the 2-slide internal project plan template with AI Navigator content (keeps template formatting)."""
import copy, sys
from pptx import Presentation

SRC, OUT = sys.argv[1], sys.argv[2]
p = Presentation(SRC)


def put(slide, shape_id, lines):
    sh = next(s for s in slide.shapes if s.shape_id == shape_id)
    para = sh.text_frame.paragraphs[0]
    runs = para.runs
    base = runs[0]
    rpr = copy.deepcopy(base._r.rPr)
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    for br in para._p.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}br"):
        para._p.remove(br)
    base.text = lines[0]
    for ln in lines[1:]:
        para.add_line_break()
        r = para.add_run()
        r.text = ln
        if rpr is not None:
            old = r._r.find("{http://schemas.openxmlformats.org/drawingml/2006/main}rPr")
            if old is not None:
                r._r.remove(old)
            r._r.insert(0, copy.deepcopy(rpr))


s1, s2 = p.slides
put(s1, 3, ["AI 네비게이터 프로젝트 계획 | 제안"])
put(s1, 4, ["PROJECT PROPOSAL  ·  사내 문서를 한국어로 묻고, 위치와 근거를 바로 받는 로컬 AI 검색"])
put(s1, 9, ["손관식"])
put(s1, 11, ["2026.11.04  ~  2026.12.30 (8주)"])
put(s1, 13, ["AI 네비게이터"])
put(s1, 19, ["• 현재 상황 / 문제: 공유 폴더 문서를 일일이 탐색", "• 프로젝트 목적: 질문 한 번에 문서 위치·핵심 안내"])
put(s1, 25, ["• 핵심 기능 1: SQLite 인덱스 기반 문서·경로 검색", "• 핵심 기능 2: FTS5+벡터 하이브리드 검색·요약", "• 핵심 기능 3: 변경 감지 및 PySide6 앱(EXE)"])
put(s1, 31, ["동작하는 Windows 앱(EXE)·검색 엔진·시연 영상,", "설계서 v1.1·실행 가이드·소스 코드"])
put(s1, 37, ["• 활용 기술 / 도구: Ollama, ChromaDB, PySide6", "• 새롭게 확보할 역량: 로컬 RAG·하이브리드 검색", "• 기술 선택 이유: 외부 API 없이 사내 보안 준수"])
put(s1, 39, ["프로젝트 요약  |  CPU·RAM 32GB 환경에서 외부 통신 없이 동작하는 오프라인 문서 검색 앱 (경로는 DB 조회값만 사용, 접근 권한 없는 문서 제외)"])

put(s2, 3, ["AI 네비게이터 프로젝트 계획 | 실행 및 성과"])
put(s2, 11, ["단계별 목표와 확인 가능한 산출물"])
put(s2, 14, ["설계서 v1.1 확정", "환경 점검(Ollama·Excel)"])
put(s2, 17, ["SQLite 색인·문서 파서", "FTS5 검색 PoC"])
put(s2, 20, ["벡터 검색·Ollama 답변", "UI·변경 감지 연동"])
put(s2, 23, ["정확도·권한·오프라인 검증", "EXE 패키징·최종 시연"])
put(s2, 29, ["• 완료 기준: 질문→경로·페이지/시트 근거 답변 시연", "• 성과 지표: Top-5 적중률·응답시간 (질의 20건)"])
put(s2, 35, ["• 활용 시나리오: 팀 공유 폴더 문서 검색·요약", "• 기대 효과: 탐색 시간 단축, 문서 재사용 증가"])
put(s2, 41, ["개인 PC(32GB) / 문서 샘플 / Ollama 모델 / Excel / 폴더 읽기 권한"])
put(s2, 47, ["• 예상 리스크: CPU 추론 지연, 스캔 PDF 미지원", "• 대응 방안: 키워드 검색 우선, OCR/HWP는 2차"])
put(s2, 48, ["비고  |  임베딩 모델 변경 시 전체 재임베딩 · 다중 사용자 공유 DB·트레이 상주는 MVP 이후 확장"])
p.save(OUT)
