@echo off
rem Qwen 3.5 (4 Bit) fuer die Videoanalyse: http://127.0.0.1:2222  (Beenden: Fenster schliessen)
rem Aufruf: start-videoanalyse.bat [4b^|2b]   (ohne Angabe: 4b, sonst 2b falls nur das da ist)
rem Ohne --gpu-layers: llama.cpp legt so viel auf die Grafikkarte, wie frei ist, den Rest in den RAM.
set "GROESSE=%~1"
if "%GROESSE%"=="" set "GROESSE=4b"
if "%~1"=="" if not exist "%~dp0models\qwen35-4b\*Q4_K_M.gguf" set "GROESSE=2b"
set "M=%~dp0models\qwen35-%GROESSE%"
title Qwen 3.5 %GROESSE% Videoanalyse (llama-server)
"%~dp0llama.cpp\llama-server.exe" ^
  --model "%M%\Qwen3.5-%GROESSE%-Q4_K_M.gguf" ^
  --mmproj "%M%\mmproj-Qwen3.5-%GROESSE%-BF16.gguf" ^
  --image-min-tokens 1024 ^
  --alias qwen3.5-%GROESSE% ^
  --ctx-size 32768 ^
  --parallel 1 ^
  --jinja ^
  --reasoning off ^
  --host 127.0.0.1 ^
  --port 2222
if errorlevel 1 pause
