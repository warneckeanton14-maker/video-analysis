@echo off
rem Qwen 3.5 (4-bit) for video analysis: http://127.0.0.1:2222  (close the window to stop)
rem Usage: start-video-analysis.bat [4b^|2b]   (default: 4b, or 2b if only that one is there)
rem No --gpu-layers: llama.cpp puts as much on the GPU as is free, the rest into RAM.
set "SIZE=%~1"
if "%SIZE%"=="" set "SIZE=4b"
if "%~1"=="" if not exist "%~dp0models\qwen35-4b\*Q4_K_M.gguf" set "SIZE=2b"
set "M=%~dp0models\qwen35-%SIZE%"
title Qwen 3.5 %SIZE% video analysis (llama-server)
"%~dp0llama.cpp\llama-server.exe" ^
  --model "%M%\Qwen3.5-%SIZE%-Q4_K_M.gguf" ^
  --mmproj "%M%\mmproj-Qwen3.5-%SIZE%-BF16.gguf" ^
  --image-min-tokens 1024 ^
  --alias qwen3.5-%SIZE% ^
  --ctx-size 32768 ^
  --parallel 1 ^
  --jinja ^
  --reasoning off ^
  --host 127.0.0.1 ^
  --port 2222
if errorlevel 1 pause
