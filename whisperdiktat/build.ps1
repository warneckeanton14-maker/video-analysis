# Baut WhisperDiktat.exe nach ..\app\WhisperDiktat\
$ErrorActionPreference = "Stop"
$src = $PSScriptRoot
$root = Split-Path $src
$py = Join-Path $root ".venv\Scripts\python.exe"
$sp = & $py -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"

# UI-Automation-Schnittstelle erzeugen (landet in comtypes.gen) und Icon bauen
& $py -c "import comtypes.client; comtypes.client.GetModule('UIAutomationCore.dll')"
& $py -c "import sys; sys.path.insert(0, r'$src'); import whisperdiktat as w; w.make_icon_image('#e01b24', 256).save(r'$src\icon.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"

# Laufzeit: whisper.cpp (whisper-server.exe, CUDA-Build mit CPU-Fallback) aus runtime\whispercpp
$wcpp = Join-Path $root "runtime\whispercpp"
if (-not (Test-Path "$wcpp\whisper-server.exe")) { throw "whisper.cpp fehlt in $wcpp" }
$null = $sp

& $py -m PyInstaller --noconfirm --clean --windowed --name WhisperDiktat `
    --icon "$src\icon.ico" `
    --distpath "$root\app" --workpath "$src\build" --specpath "$src\build" `
    --collect-submodules comtypes.gen --hidden-import comtypes.gen.UIAutomationClient `
    --hidden-import pystray._win32 `
    --exclude-module faster_whisper --exclude-module ctranslate2 --exclude-module onnxruntime `
    --exclude-module huggingface_hub --exclude-module torch `
    "$src\whisperdiktat.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller fehlgeschlagen" }
Copy-Item $wcpp "$root\app\WhisperDiktat\whispercpp" -Recurse -Force
"Fertig: $root\app\WhisperDiktat\WhisperDiktat.exe"

