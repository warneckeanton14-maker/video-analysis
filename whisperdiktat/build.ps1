# Builds WhisperDiktat.exe.
#   .\build.ps1 -WhisperCpp <folder with whisper-server.exe>
# Needs Python with the packages from requirements.txt. The whisper.cpp folder is the
# "whispercpp" folder of the release, or your own whisper.cpp build.
param(
    [Parameter(Mandatory = $true)][string]$WhisperCpp,
    [string]$Python = 'python',
    [string]$Out = "$PSScriptRoot\app"
)
if (-not (Test-Path "$WhisperCpp\whisper-server.exe")) { throw "whisper-server.exe not found in $WhisperCpp" }

# generate the UI Automation interface (ends up in comtypes.gen)
& $Python -c "import comtypes.client; comtypes.client.GetModule('UIAutomationCore.dll')"
if ($LASTEXITCODE -ne 0) { throw 'comtypes failed' }

& $Python -m PyInstaller --noconfirm --clean --windowed --name WhisperDiktat `
    --icon "$PSScriptRoot\icon.ico" `
    --distpath $Out --workpath "$PSScriptRoot\build" --specpath "$PSScriptRoot\build" `
    --collect-submodules comtypes.gen --hidden-import comtypes.gen.UIAutomationClient `
    --hidden-import pystray._win32 `
    --exclude-module faster_whisper --exclude-module ctranslate2 --exclude-module onnxruntime `
    --exclude-module huggingface_hub --exclude-module torch `
    "$PSScriptRoot\whisperdiktat.py"
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
Copy-Item $WhisperCpp "$Out\WhisperDiktat\whispercpp" -Recurse -Force
"Done: $Out\WhisperDiktat\WhisperDiktat.exe"
