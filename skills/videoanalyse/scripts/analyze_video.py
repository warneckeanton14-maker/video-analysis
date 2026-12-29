"""Gibt ein ganzes Video an Qwen3.5 in einem laufenden llama-server (llama.cpp).

Der Server liest das Video selbst (input_video) und nimmt dabei 4 Bilder je Sekunde.
Passt das nicht in seinen Kontext, wird vorher eine Zeitraffer-Kopie des GANZEN
Videos erzeugt (ohne Schnitte), damit weniger Bilder entstehen.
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

FPS = 4                  # Standard des Servers (--video-fps)
TOKENS_JE_SEKUNDE = 240  # gemessen bei 640x360; wird bei Bedarf nachgeregelt
ANTWORT_TOKENS = 3500
ZEIT = r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})([,.]\d{3})?"


def umrechnen(text, faktor, nur_in_klammern):
    """Multipliziert Zeitangaben mit faktor (Zeitraffer <-> Original)."""
    def neu(m):
        sek = int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3])
        sek = round((sek + float((m[4] or "0").replace(",", "."))) * faktor)
        h, rest = divmod(sek, 3600)
        return (f"{h}:" if h else "") + f"{rest // 60:02d}:{rest % 60:02d}"
    if nur_in_klammern:
        # Nur Klammern, in denen allein eine Zeit oder Zeitspanne steht: [..] oder (..)
        zeit = r"(?:\d{1,2}:)?\d{1,2}:\d{2}"
        klammer = rf"[\[(]\s*{zeit}(?:\s*(?:-|–|bis)\s*{zeit})?\s*[\])]"
        return re.sub(klammer, lambda k: re.sub(ZEIT, neu, k[0]), text)
    return re.sub(ZEIT, neu, text)


def http(url, body=None, timeout=900):
    req = urllib.request.Request(url, json.dumps(body).encode() if body else None,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def dauer(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def zeitraffer(video, ziel, faktor, ordner):
    aus = Path(ordner) / "zeitraffer.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-an",
                    "-vf", f"setpts=PTS/{faktor},fps={FPS}", "-t", f"{ziel:.2f}",
                    "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p", str(aus)], check=True)
    return aus


def main():
    p = argparse.ArgumentParser()
    p.add_argument("video", type=Path)
    p.add_argument("--frage", required=True)
    p.add_argument("--transkript", type=Path)
    p.add_argument("--server", default="http://127.0.0.1:2222")
    a = p.parse_args()
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    if not a.video.is_file():
        sys.exit(f"Video nicht gefunden: {a.video}")

    try:
        props = http(a.server + "/props", timeout=10)
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"llama-server unter {a.server} nicht erreichbar: {e}")
    if not props.get("modalities", {}).get("video"):
        sys.exit("Der llama-server kann keine Videos (mmproj und ffmpeg nötig).")
    ctx = props["default_generation_settings"]["n_ctx"]
    modell = props.get("model_alias", "?")

    text = a.frage + ("\n\n(Format: Beantworte die Frage inhaltlich in ganzen Sätzen und kompakt. "
                      "Nur falls du dabei Zeiten aus dem Video nennst, setze sie in eckige Klammern, "
                      "z. B. [00:12].)")
    ton = a.transkript.read_text(encoding="utf-8-sig") if a.transkript else ""
    laenge = dauer(a.video)
    frei = ctx - ANTWORT_TOKENS - (len(text) + len(ton)) // 3 - 500
    if frei < 2000:
        sys.exit(f"Frage und Transkript sind zu lang für den Kontext von {ctx} Tokens.")
    ziel = min(laenge, frei / TOKENS_JE_SEKUNDE)

    with tempfile.TemporaryDirectory() as ordner:
        for _ in range(4):
            faktor = laenge / ziel
            datei = a.video
            if faktor > 1.01:
                datei = zeitraffer(a.video, ziel, faktor, ordner)
            else:
                faktor = 1.0
            frage = text
            if ton:  # Ton auf dieselbe Zeitachse wie das Bild bringen
                frage += "\n\nTranskript des Tons:\n" + umrechnen(ton, 1 / faktor, False)
            body = {"messages": [{"role": "user", "content": [
                        {"type": "input_video",
                         "input_video": {"data": base64.b64encode(datei.read_bytes()).decode()}},
                        {"type": "text", "text": frage}]}],
                    "max_tokens": ANTWORT_TOKENS,
                    "chat_template_kwargs": {"enable_thinking": False}}
            try:
                r = http(a.server + "/v1/chat/completions", body)
                break
            except urllib.error.HTTPError as e:
                meldung = e.read().decode("utf-8", "replace")
                if "context" not in meldung.lower():
                    sys.exit(f"llama-server Fehler {e.code}: {meldung}")
                m = re.search(r'"n_prompt_tokens"\s*:\s*(\d+)', meldung)
                ziel *= min(0.9, 0.9 * frei / int(m.group(1))) if m else 0.6
        else:
            sys.exit(f"Video passt auch gekürzt nicht in den Kontext: {meldung}")

    bilder = int(min(laenge, ziel) * FPS)
    print(f"[{modell} | {laenge:.0f} s Video | ca. {bilder} Bilder | "
          f"{r['usage']['prompt_tokens']} Eingabe-Tokens]", file=sys.stderr)
    wahl = r["choices"][0]
    print(umrechnen(wahl["message"]["content"], faktor, True))
    if wahl.get("finish_reason") == "length":
        print("[Antwort an der Längengrenze abgeschnitten]", file=sys.stderr)


if __name__ == "__main__":
    main()
