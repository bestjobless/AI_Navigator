# Local AI Navigator

설계: `../Local_AI_Navigator_Design_v1.1.md`. 외부 통신 없음(Ollama 127.0.0.1만).

## 실행
- 개발: `scripts\run.cmd` (또는 `python Local_AI_Navigator.py`), venv = `C:\Users\user\lan_venv`
- EXE: `scripts\build_exe.ps1` → `dist\Local_AI_Navigator\Local_AI_Navigator.exe`
- 데이터/설정/로그: `%LOCALAPPDATA%\LocalAINavigator` (`config.json`, `navigator.db`, `chroma\`, `logs\`)
- 테스트: `python -m pytest tests -q` / 실폴더 점검: `python scripts\smoke.py <폴더> <질문...>`

## 이 PC 기준 차이점
- 답변 모델: 설계 `qwen3.5:4b` 미설치 → `qwen3-vl:4b-instruct` 사용(CPU에서 qwen3:8b보다 약 2배 빠름, 설정에서 변경). 설치 시 `ollama pull qwen3.5:4b`.
- DOCX/PPTX: Docling 대신 python-docx / python-pptx (경량). 복잡한 표·레이아웃 필요 시 Docling 교체.
- OCR(스캔 PDF/이미지), HWP 변환: 미구현 → 오류 목록에 사유 기록, 파일명 검색은 가능.

## 품질·성능 점검 도구
- `python scripts/eval_search.py --auto 150` : 색인에서 질문을 자동 생성해 검색 성공률(1위/3위/10위 적중, MRR) 측정.
  실제 질문은 `scripts/eval_questions_template.csv` 형식(question, expected, mode)으로 작성해 `--questions 파일.csv`로 평가.
- `python scripts/bench.py 100000` : 합성 10만 파일 색인으로 검색 속도(p50/p95)와 RAM 측정 (임시 폴더만 사용, 실제 색인은 건드리지 않음).
- 복구: 앱 시작 3초 후 `app/recovery.py`가 고아 FTS/청크/벡터를 정리. 데이터 폴더당 1개 인스턴스만 실행(app.lock).
- 대용량 문서(로그 등)는 앞부분만 색인(`max_chunks_per_file`=300, `max_text_read_kb`=1024).
