# Video Analysis for Claude Code

**Let Claude understand a whole video, without burning your tokens on frames.**

Claude Code cannot watch video on its own. The usual workaround is to cut the video into dozens of screenshots and
feed them all to Claude, which is slow, expensive and fills up the context window.

This skill takes a different route: a small multimodal model (**Qwen3.5**, running on your own GPU with llama.cpp)
watches the video, the **Whisper** engine transcribes the audio, and Claude only receives the written answer.
In effect, Claude gains the multimodal video input you know from models such as GPT 6.3 Astra.

## Why use it
- **Saves a lot of tokens.** The frames are processed locally. A two-minute video costs the local model roughly
  28,000 tokens, while Claude only reads the answer (at most 3,500 tokens).
- **Works with smaller Claude models.** You do not need the biggest model: all Claude has to do is run a script
  and read text, so Sonnet handles it fine.
- **Picture and sound.** The transcript is put on the same timeline as the frames.
- **Long videos too.** If a video does not fit into the model's context, the script automatically makes a
  time-lapse copy of the *whole* video and converts the timestamps back.
- **Private.** Video and audio never leave your PC. Only the text answer goes to Claude.

## What you can ask
- "Summarize what happens, with timestamps."
- "Find the most exciting moments and the boring stretches I should cut."
- "When does the error message show up and what does it say?"
- "How is this video structured? What happens in the first ten seconds?"

## Limits
Claude gets a description from a small model, not the pixels themselves. For long videos only a few frames per
second (or fewer) are seen, so very short moments and tiny text can be missed.

## Requirements
- Windows 11 with an NVIDIA graphics card
- [Claude Code](https://claude.com/claude-code)
- [Python](https://www.python.org/downloads/) and [ffmpeg](https://ffmpeg.org/download.html) on your PATH

## Installation
1. Download this repository (green **Code** button, then **Download ZIP**) and unpack it.
2. Create a folder called `dist` inside it and put these three files from the
   [latest release](../../releases/latest) into it:
   `llama.cpp-win64-cuda.zip`, `WhisperDiktat-win64.zip`, `ggml-large-v3-turbo-q8_0.bin`.
3. Open PowerShell in the folder and run one of these:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Model 2b
```

The first installs the 4B model (better), the second the 2B model (smaller and faster). The script downloads the
chosen model for you and installs the skill into `%USERPROFILE%\.claude\skills`.

## Usage
In Claude Code, type `/video-analysis`, give it the path to your video and say what you want to know.

## Models (4-bit)
| Model | Download | Also required (vision part) |
|---|---|---|
| Qwen3.5 2B (1.3 GB) | [Qwen3.5-2B-Q4_K_M.gguf](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf) | [mmproj 2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/mmproj-BF16.gguf) |
| Qwen3.5 4B (2.7 GB) | [Qwen3.5-4B-Q4_K_M.gguf](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf) | [mmproj 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/mmproj-BF16.gguf) |

Manual download: put both files into `%USERPROFILE%\video-analysis\models\qwen35-2b` (or `qwen35-4b`) and rename
the mmproj file to `mmproj-Qwen3.5-2B-BF16.gguf` (or `mmproj-Qwen3.5-4B-BF16.gguf`).

## What is in this repository
- `skills/video-analysis/`: the skill and its Python script
- `start-video-analysis.bat`: starts the local model server on port 2222
- `whisperdiktat/`: source code of WhisperDiktat, a small local dictation app whose Whisper engine the skill uses
  (build it with `build.ps1`)

## Third-party components in the release
[llama.cpp](https://github.com/ggml-org/llama.cpp) and [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
(MIT), Whisper large-v3-turbo (MIT), LLVM OpenMP, SDL2 (zlib) and the NVIDIA CUDA runtime libraries
(see the [CUDA EULA](https://docs.nvidia.com/cuda/eula/index.html)).
