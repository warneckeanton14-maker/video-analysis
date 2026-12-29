# Installs the video analysis skill.
#   .\install.ps1                 (4B model)
#   .\install.ps1 -Model 2b       (small model)
# Expects the files of the GitHub release in the subfolder "dist"
# (llama.cpp-win64-cuda.zip, WhisperDiktat-win64.zip, ggml-large-v3-turbo-q8_0.bin).
param([ValidateSet('2b', '4b')][string]$Model = '4b')
$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot
$dist = Join-Path $source 'dist'
$target = Join-Path $env:USERPROFILE 'video-analysis'
$whisper = Join-Path $env:USERPROFILE 'WhisperDiktat'

foreach ($file in 'llama.cpp-win64-cuda.zip', 'WhisperDiktat-win64.zip', 'ggml-large-v3-turbo-q8_0.bin') {
    if (-not (Test-Path (Join-Path $dist $file))) { throw "Missing: dist\$file (download it from the release)" }
}
foreach ($tool in 'python', 'ffmpeg', 'ffprobe') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool is not on the PATH" }
}

# llama.cpp and start file
New-Item -ItemType Directory -Force "$target\llama.cpp", "$target\models\qwen35-$Model" | Out-Null
tar -xf "$dist\llama.cpp-win64-cuda.zip" -C "$target\llama.cpp"
if ($LASTEXITCODE -ne 0) { throw 'llama.cpp could not be unpacked' }
Copy-Item "$source\start-video-analysis.bat" $target -Force

# WhisperDiktat and speech model
New-Item -ItemType Directory -Force "$whisper\app\WhisperDiktat", "$whisper\models\ggml" | Out-Null
tar -xf "$dist\WhisperDiktat-win64.zip" -C "$whisper\app\WhisperDiktat"
if ($LASTEXITCODE -ne 0) { throw 'WhisperDiktat could not be unpacked' }
Copy-Item "$dist\ggml-large-v3-turbo-q8_0.bin" "$whisper\models\ggml" -Force

# Qwen3.5 (4-bit) from Hugging Face
$base = "https://huggingface.co/unsloth/Qwen3.5-$($Model.ToUpper())-GGUF/resolve/main"
$files = @{
    "Qwen3.5-$($Model.ToUpper())-Q4_K_M.gguf" = "Qwen3.5-$($Model.ToUpper())-Q4_K_M.gguf"
    "mmproj-BF16.gguf"                         = "mmproj-Qwen3.5-$($Model.ToUpper())-BF16.gguf"
}
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path "$target\models\qwen35-$Model" $entry.Value
    if (Test-Path $path) { continue }
    Write-Host "Downloading $($entry.Key) ..."
    curl.exe -L --fail -o "$path.part" "$base/$($entry.Key)"
    if ($LASTEXITCODE -ne 0) { throw "Download failed: $($entry.Key)" }
    Move-Item "$path.part" $path
}

# skill for Claude Code
$skill = Join-Path $env:USERPROFILE '.claude\skills\video-analysis'
New-Item -ItemType Directory -Force "$skill\scripts" | Out-Null
Copy-Item "$source\skills\video-analysis\SKILL.md" $skill -Force
Copy-Item "$source\skills\video-analysis\scripts\analyze_video.py" "$skill\scripts" -Force
Write-Host "Done. In Claude Code, type /video-analysis"
