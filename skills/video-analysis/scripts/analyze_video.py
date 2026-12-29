"""Hands a whole video to Qwen3.5 in a running llama-server (llama.cpp).

The server reads the video itself (input_video) and takes 4 frames per second.
If that does not fit into its context, a time-lapse copy of the WHOLE video is
made first (no cuts), so that fewer frames are produced.
"""
import argparse
import base64
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

FPS = 4                  # server default (--video-fps)
TOKENS_PER_SECOND = 240  # measured at 640x360; adjusted if needed
ANSWER_TOKENS = 3500
TIMESTAMP = r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})([,.]\d{3})?"


def rescale(text, factor, only_in_brackets):
    """Multiplies timestamps by factor (time-lapse <-> original)."""
    def new(m):
        sec = int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3])
        sec = round((sec + float((m[4] or "0").replace(",", "."))) * factor)
        h, rest = divmod(sec, 3600)
        return (f"{h}:" if h else "") + f"{rest // 60:02d}:{rest % 60:02d}"
    if only_in_brackets:
        # only brackets that hold nothing but a time or a time range: [..] or (..)
        time = r"(?:\d{1,2}:)?\d{1,2}:\d{2}"
        bracket = rf"[\[(]\s*{time}(?:\s*(?:-|–|to)\s*{time})?\s*[\])]"
        return re.sub(bracket, lambda k: re.sub(TIMESTAMP, new, k[0]), text)
    return re.sub(TIMESTAMP, new, text)


def http(url, body=None, timeout=900):
    req = urllib.request.Request(url, json.dumps(body).encode() if body else None,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def duration(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def timelapse(video, target, factor, folder):
    out = Path(folder) / "timelapse.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-an",
                    "-vf", f"setpts=PTS/{factor},fps={FPS}", "-t", f"{target:.2f}",
                    "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video", type=Path)
    p.add_argument("--question", required=True)
    p.add_argument("--transcript", type=Path)
    p.add_argument("--server", default="http://127.0.0.1:2222")
    a = p.parse_args()
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    if not a.video.is_file():
        sys.exit(f"Video not found: {a.video}")

    try:
        props = http(a.server + "/props", timeout=10)
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"llama-server at {a.server} is not reachable: {e}")
    if not props.get("modalities", {}).get("video"):
        sys.exit("This llama-server cannot read video (mmproj and ffmpeg required).")
    ctx = props["default_generation_settings"]["n_ctx"]
    model = props.get("model_alias", "?")

    text = a.question + ("\n\n(Format: Answer the question in full sentences and keep it compact, "
                      "in the language of the question. If you mention times from the video, put them in square brackets, "
                      "e.g. [00:12].)")
    speech = a.transcript.read_text(encoding="utf-8-sig") if a.transcript else ""
    length = duration(a.video)
    free = ctx - ANSWER_TOKENS - (len(text) + len(speech)) // 3 - 500
    if free < 2000:
        sys.exit(f"Question and transcript are too long for the context of {ctx} tokens.")
    target = min(length, free / TOKENS_PER_SECOND)

    with tempfile.TemporaryDirectory() as folder:
        for _ in range(4):
            factor = length / target
            file = a.video
            if factor > 1.01:
                file = timelapse(a.video, target, factor, folder)
            else:
                factor = 1.0
            prompt = text
            if speech:  # put the audio on the same timeline as the picture
                prompt += "\n\nTranscript of the audio:\n" + rescale(speech, 1 / factor, False)
            body = {"messages": [{"role": "user", "content": [
                        {"type": "input_video",
                         "input_video": {"data": base64.b64encode(file.read_bytes()).decode()}},
                        {"type": "text", "text": prompt}]}],
                    "max_tokens": ANSWER_TOKENS,
                    "chat_template_kwargs": {"enable_thinking": False}}
            try:
                r = http(a.server + "/v1/chat/completions", body)
                break
            except urllib.error.HTTPError as e:
                message = e.read().decode("utf-8", "replace")
                if "context" not in message.lower():
                    sys.exit(f"llama-server error {e.code}: {message}")
                m = re.search(r'"n_prompt_tokens"\s*:\s*(\d+)', message)
                target *= min(0.9, 0.9 * free / int(m.group(1))) if m else 0.6
        else:
            sys.exit(f"Video does not fit into the context, even shortened: {message}")

    frames = int(min(length, target) * FPS)
    print(f"[{model} | {length:.0f} s video | about {frames} frames | "
          f"{r['usage']['prompt_tokens']} input tokens]", file=sys.stderr)
    choice = r["choices"][0]
    print(rescale(choice["message"]["content"], factor, True))
    if choice.get("finish_reason") == "length":
        print("[answer cut off at the length limit]", file=sys.stderr)


if __name__ == "__main__":
    main()
