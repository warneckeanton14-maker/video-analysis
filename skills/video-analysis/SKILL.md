---
name: "video-analysis"
description: Lets the multimodal model Qwen3.5 watch a whole video (MP4) locally through llama.cpp and analyze it according to the user's instructions. Use when a video should be analyzed, summarized or searched.
---

# Video analysis

Runs only through llama.cpp (`llama-server`), no Ollama. The MP4 goes straight into the script. Do not cut the video or open frames yourself: that is what costs tokens. If a video is too long for the context, the script makes a time-lapse copy of the whole video on its own.

1. The analysis instruction comes in its own prompt after the video. If there is none yet, ask "What should I analyze?" and wait.
2. The skill has its own server on port 2222. Check `curl.exe -s http://127.0.0.1:2222/health`; if it does not answer, start it and wait for `ok` (no argument for 4B, `2b` for the small model):

       Start-Process "$env:USERPROFILE\video-analysis\start-video-analysis.bat" -WindowStyle Minimized

   If you started it yourself, stop it after the analysis (only the llama-server on port 2222) to free the video memory.
3. If the video has sound, transcribe it first (see below).
4. Run:

       python "<skill folder>\scripts\analyze_video.py" "<video>" --question "<instruction>" --transcript "$env:TEMP\audio.srt"

5. Pass on the answer in the user's language and state the number of frames from the first line. With long videos the model sees only a few frames per second, so short moments and small text can be missing. On errors, quote the message and give no analysis. Do not fall back to single frames without asking.

## Audio (Whisper engine from WhisperDiktat)

WhisperDiktat.exe does not accept files. Use its bundled engine directly (PowerShell, ffmpeg required).

- Engine: `$env:USERPROFILE\WhisperDiktat\app\WhisperDiktat\whispercpp\whisper-server.exe`
- Model: in `$env:USERPROFILE\WhisperDiktat\models\ggml` (a `ggml-*.bin` file, not the silero one; prefer large-v3-turbo)

Start your own server on port 8178 and stop only that one again:

    ffmpeg -y -i "<video>" -vn -ac 1 -ar 16000 "$env:TEMP\audio.wav"
    $s = Start-Process "<engine>" -ArgumentList '-m "<model>" --host 127.0.0.1 --port 8178 -l auto' -PassThru -WindowStyle Hidden
    # wait until http://127.0.0.1:8178/health answers
    curl.exe -s http://127.0.0.1:8178/inference -F "file=@$env:TEMP\audio.wav" -F response_format=srt -o "$env:TEMP\audio.srt"
    Stop-Process -Id $s.Id

Without an audio track, or on errors, leave out `--transcript` and say that the audio is missing.
