# Videoanalyse

Claude-Code-Skill, der ein ganzes Video (MP4) lokal von **Qwen3.5** über llama.cpp ansehen lässt. Den Ton
transkribiert die Whisper-Engine aus **Whisper Diktat**. Nichts verlässt den Rechner.

## Voraussetzungen
Windows 11, NVIDIA-Grafikkarte, [Python](https://www.python.org/downloads/) und
[ffmpeg](https://ffmpeg.org/download.html) im PATH.

## Installation
1. Repo herunterladen.
2. Aus dem [neuesten Release](../../releases/latest) diese drei Dateien in den Unterordner `dist` legen:
   `llama.cpp-win64-cuda.zip`, `WhisperDiktat-win64.zip`, `ggml-large-v3-turbo-q8_0.bin`.
3. In PowerShell:

       powershell -ExecutionPolicy Bypass -File .\install.ps1            # 4B
       powershell -ExecutionPolicy Bypass -File .\install.ps1 -Modell 2b # 2B

Das Skript lädt auch das gewählte Modell herunter.

## Modelle (4 Bit)
| Modell | Download | Dazu nötig (Bild-Teil) |
|---|---|---|
| Qwen3.5 2B (1,3 GB) | [Qwen3.5-2B-Q4_K_M.gguf](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf) | [mmproj 2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/mmproj-BF16.gguf) |
| Qwen3.5 4B (2,7 GB) | [Qwen3.5-4B-Q4_K_M.gguf](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf) | [mmproj 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/mmproj-BF16.gguf) |

Von Hand: beide Dateien nach `%USERPROFILE%\videoanalyse\models\qwen35-2b` bzw. `qwen35-4b` legen und die
mmproj-Datei in `mmproj-Qwen3.5-2B-BF16.gguf` bzw. `mmproj-Qwen3.5-4B-BF16.gguf` umbenennen.

## Benutzen
In Claude Code `/videoanalyse` aufrufen, Video nennen und sagen, worauf es ankommt.

## Inhalt
- `skills/videoanalyse/` – der Skill samt Skript
- `start-videoanalyse.bat` – startet den llama-server auf Port 2222
- `whisperdiktat/` – Quellcode von Whisper Diktat (Bauen: `build.ps1`)

## Fremde Bestandteile im Release
[llama.cpp](https://github.com/ggml-org/llama.cpp) und [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
(MIT), Whisper large-v3-turbo (MIT), LLVM OpenMP, SDL2 (zlib) und die NVIDIA-CUDA-Laufzeitbibliotheken
(Bedingungen der [CUDA EULA](https://docs.nvidia.com/cuda/eula/index.html)).
