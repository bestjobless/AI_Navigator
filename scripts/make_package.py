"""Build the offline distribution folder: app + portable Ollama + the two models + launcher scripts.

usage: python scripts/make_package.py <out_dir>
Requires: scripts/build_exe.ps1 already run (C:\\Users\\user\\lan_build\\dist\\Local_AI_Navigator),
Ollama installed on this PC with the models pulled.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DIST = Path(os.environ.get("LAN_BUILD_DIR", r"C:\Users\user\lan_build")) / "dist" / "Local_AI_Navigator"
OLLAMA = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Ollama"
MODELS = Path.home() / ".ollama" / "models"
WANT = [("qwen3-vl", "4b-instruct"), ("qwen3-embedding", "0.6b")]
PORT = 11435

RUN_CMD = r"""@echo off
chcp 65001 >nul
setlocal
set "BASE=%~dp0"
set "OLLAMA_MODELS=%BASE%ollama_models"
set "OLLAMA_HOST=127.0.0.1:__PORT__"
set "LAN_OLLAMA_URL=http://127.0.0.1:__PORT__"
powershell -NoProfile -Command "try{Invoke-WebRequest http://127.0.0.1:__PORT__/api/tags -UseBasicParsing -TimeoutSec 2 | Out-Null;exit 0}catch{exit 1}"
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -FilePath '%BASE%ollama\ollama.exe' -ArgumentList 'serve' -WindowStyle Hidden"
)
start "" "%BASE%app\Local_AI_Navigator.exe"
"""

SHORTCUT_CMD = r"""@echo off
chcp 65001 >nul
set "BASE=%~dp0"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Local AI Navigator.lnk');$s.TargetPath='%BASE%실행.cmd';$s.WorkingDirectory='%BASE%';$s.IconLocation='%BASE%app\Local_AI_Navigator.exe';$s.WindowStyle=7;$s.Save()"
echo 바탕화면에 바로가기를 만들었습니다.
pause
"""

README = """Local AI Navigator 오프라인 패키지

[실행]
  실행.cmd 더블클릭  (번들 Ollama를 자동으로 띄운 뒤 앱을 실행합니다. 설치 불필요)
  바탕화면 바로가기 만들기.cmd  (선택)

[폴더]
  app\\            앱 본체 (폴더째로 유지)
  ollama\\         포터블 Ollama (CPU, 포트 __PORT__ 사용 — 기존 Ollama와 충돌 없음)
  ollama_models\\  답변 모델 qwen3-vl:4b-instruct, 임베딩 모델 qwen3-embedding:0.6b

[첫 실행]
  설정 탭에서 검색 루트(폴더)를 추가하고 저장하세요. 색인은 PC마다 새로 만들어집니다.
  설정 파일/DB: %LOCALAPPDATA%\\LocalAINavigator

[별도로 필요한 것 (패키지에 포함되지 않음)]
  - Microsoft Excel: xlsx/xls 내용 색인에 필요. 없으면 해당 파일은 파일명 검색만 됩니다.
  - Windows 한국어 OCR 언어팩: 스캔 PDF/이미지 글자 인식에 필요.
  - Windows 10/11 64비트

[참고]
  - 앱을 닫아도 번들 Ollama(ollama.exe)는 백그라운드에 남습니다. 작업 관리자에서 종료할 수 있습니다.
  - 패키지 폴더를 이동하면 그대로 동작합니다(경로에 의존하지 않음).
""".replace("__PORT__", str(PORT))


def blobs_for(manifest: Path) -> list[str]:
    m = json.loads(manifest.read_text(encoding="utf-8"))
    ds = [m["config"]["digest"]] + [layer["digest"] for layer in m["layers"]]
    return [d.replace(":", "-") for d in ds]


def main(out: Path) -> None:
    for need in (DIST, OLLAMA / "ollama.exe", MODELS):
        if not need.exists():
            sys.exit(f"missing: {need}")
    out.mkdir(parents=True, exist_ok=True)

    def rc(src, dst, *extra):
        r = subprocess.run(["robocopy", str(src), str(dst), "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", *extra])
        if r.returncode >= 8:
            sys.exit(f"robocopy failed {r.returncode}: {src}")

    print("app ...")
    rc(DIST, out / "app")
    print("ollama ...")
    # GPU runtimes (CUDA/ROCm, ~2.7GB) are left out: the app runs on CPU. Remove this /XD to ship GPU support.
    rc(OLLAMA, out / "ollama", "/XF", "ollama app.exe", "unins000.*", "app.ico", "/XD", "cuda_v12", "cuda_v13", "rocm_v7_1")
    print("models ...")
    for name, tag in WANT:
        mf = MODELS / "manifests" / "registry.ollama.ai" / "library" / name / tag
        if not mf.exists():
            sys.exit(f"model manifest missing: {name}:{tag}")
        dst = out / "ollama_models" / "manifests" / "registry.ollama.ai" / "library" / name
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(mf, dst / tag)
        (out / "ollama_models" / "blobs").mkdir(parents=True, exist_ok=True)
        for b in blobs_for(mf):
            src = MODELS / "blobs" / b
            if not src.exists():
                sys.exit(f"blob missing: {b}")
            tgt = out / "ollama_models" / "blobs" / b
            if not tgt.exists() or tgt.stat().st_size != src.stat().st_size:
                shutil.copy2(src, tgt)
    (out / "실행.cmd").write_text(RUN_CMD.replace("__PORT__", str(PORT)), encoding="utf-8")
    (out / "바탕화면 바로가기 만들기.cmd").write_text(SHORTCUT_CMD, encoding="utf-8")
    (out / "README.txt").write_text(README, encoding="utf-8")
    print("done:", out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
