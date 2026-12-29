# Installiert die Videoanalyse.
#   .\install.ps1                 (4B-Modell)
#   .\install.ps1 -Modell 2b      (kleines Modell)
# Erwartet die Dateien aus dem GitHub-Release im Unterordner "dist"
# (llama.cpp-win64-cuda.zip, WhisperDiktat-win64.zip, ggml-large-v3-turbo-q8_0.bin).
param([ValidateSet('2b', '4b')][string]$Modell = '4b')
$ErrorActionPreference = 'Stop'
$quelle = $PSScriptRoot
$dist = Join-Path $quelle 'dist'
$ziel = Join-Path $env:USERPROFILE 'videoanalyse'
$whisper = Join-Path $env:USERPROFILE 'WhisperDiktat'

foreach ($datei in 'llama.cpp-win64-cuda.zip', 'WhisperDiktat-win64.zip', 'ggml-large-v3-turbo-q8_0.bin') {
    if (-not (Test-Path (Join-Path $dist $datei))) { throw "Fehlt: dist\$datei (aus dem Release herunterladen)" }
}
foreach ($programm in 'python', 'ffmpeg', 'ffprobe') {
    if (-not (Get-Command $programm -ErrorAction SilentlyContinue)) { throw "$programm fehlt im PATH" }
}

# llama.cpp und Startdatei
New-Item -ItemType Directory -Force "$ziel\llama.cpp", "$ziel\models\qwen35-$Modell" | Out-Null
tar -xf "$dist\llama.cpp-win64-cuda.zip" -C "$ziel\llama.cpp"
if ($LASTEXITCODE -ne 0) { throw 'llama.cpp konnte nicht entpackt werden' }
Copy-Item "$quelle\start-videoanalyse.bat" $ziel -Force

# Whisper Diktat und Sprachmodell
New-Item -ItemType Directory -Force "$whisper\app\WhisperDiktat", "$whisper\models\ggml" | Out-Null
tar -xf "$dist\WhisperDiktat-win64.zip" -C "$whisper\app\WhisperDiktat"
if ($LASTEXITCODE -ne 0) { throw 'WhisperDiktat konnte nicht entpackt werden' }
Copy-Item "$dist\ggml-large-v3-turbo-q8_0.bin" "$whisper\models\ggml" -Force

# Qwen3.5 (4 Bit) von Hugging Face
$basis = "https://huggingface.co/unsloth/Qwen3.5-$($Modell.ToUpper())-GGUF/resolve/main"
$dateien = @{
    "Qwen3.5-$($Modell.ToUpper())-Q4_K_M.gguf" = "Qwen3.5-$($Modell.ToUpper())-Q4_K_M.gguf"
    "mmproj-BF16.gguf"                         = "mmproj-Qwen3.5-$($Modell.ToUpper())-BF16.gguf"
}
foreach ($eintrag in $dateien.GetEnumerator()) {
    $pfad = Join-Path "$ziel\models\qwen35-$Modell" $eintrag.Value
    if (Test-Path $pfad) { continue }
    Write-Host "Lade $($eintrag.Key) ..."
    curl.exe -L --fail -o "$pfad.teil" "$basis/$($eintrag.Key)"
    if ($LASTEXITCODE -ne 0) { throw "Download fehlgeschlagen: $($eintrag.Key)" }
    Move-Item "$pfad.teil" $pfad
}

# Skill fuer Claude Code
$skill = Join-Path $env:USERPROFILE '.claude\skills\videoanalyse'
New-Item -ItemType Directory -Force "$skill\scripts" | Out-Null
Copy-Item "$quelle\skills\videoanalyse\SKILL.md" $skill -Force
Copy-Item "$quelle\skills\videoanalyse\scripts\analyze_video.py" "$skill\scripts" -Force
Write-Host "Fertig. In Claude Code: /videoanalyse"
