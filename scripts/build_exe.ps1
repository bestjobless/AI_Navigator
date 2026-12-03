# Build Local_AI_Navigator.exe. Work dirs on C: (fast, avoids network-drive locks); output copied to .\dist
$py   = "C:\Users\user\lan_venv\Scripts\python.exe"
$root = Split-Path $PSScriptRoot -Parent
$work = if ($env:LAN_BUILD_DIR) { $env:LAN_BUILD_DIR } else { "C:\Users\user\lan_build" }
Set-Location $root
& $py -m PyInstaller --noconfirm --clean --windowed --name Local_AI_Navigator `
  --distpath "$work\dist" --workpath "$work\build" --specpath $work `
  --paths $root `
  --collect-all chromadb --collect-all kiwipiepy --collect-all kiwipiepy_model `
  --collect-all pypdfium2 --collect-submodules winrt --collect-submodules xlwings `
  --hidden-import app.parsers.xlsx_worker --hidden-import app.parsers.ocr `
  --exclude-module tkinter --exclude-module matplotlib `
  "$root\Local_AI_Navigator.py"
