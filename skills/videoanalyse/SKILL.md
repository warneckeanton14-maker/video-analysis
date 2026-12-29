---
name: "videoanalyse"
description: Lässt das multimodale Modell Qwen3.5 lokal über llama.cpp ein ganzes Video (MP4) ansehen und nach der Vorgabe des Nutzers analysieren. Nutzen, wenn ein Video analysiert werden soll.
---

# Videoanalyse

Läuft nur über llama.cpp (`llama-server`), ohne Ollama. Die MP4 geht direkt an das Skript. Selbst nichts zerschneiden und keine Bilder öffnen. Ist ein Video zu lang für den Kontext, macht das Skript selbst eine Zeitraffer-Kopie des ganzen Videos.

1. Die Analyse-Vorgabe kommt in einem eigenen Prompt nach dem Video. Ist noch keine da, frage "Was soll analysiert werden?" und warte.
2. Eigener Server auf Port 2222. `curl.exe -s http://127.0.0.1:2222/health` prüfen; antwortet er nicht, starten und auf `ok` warten (ohne Argument 4B, mit `2b` das kleine Modell):

       Start-Process "$env:USERPROFILE\videoanalyse\start-videoanalyse.bat" -WindowStyle Minimized

   Hast du ihn selbst gestartet, beende ihn nach der Analyse wieder (nur den llama-server auf Port 2222), damit der Grafikspeicher frei wird.
3. Falls Ton vorhanden ist, zuerst transkribieren (siehe unten).
4. Ausführen:

       python "<Skill-Ordner>\scripts\analyze_video.py" "<Video>" --frage "<Vorgabe>" --transkript "$env:TEMP\ton.srt"

5. Gib die Antwort wieder und nenne die Zahl der Bilder aus der ersten Zeile. Bei langen Videos sieht das Modell nur wenige Bilder je Sekunde, kurze Momente und kleine Schrift können fehlen. Bei Fehlern nenne die Meldung im Wortlaut und gib keine Analyse aus. Nicht ohne Rückfrage auf Einzelbilder ausweichen.

## Ton (Whisper-Engine aus WhisperDiktat)

WhisperDiktat.exe nimmt selbst keine Dateien an. Nutze die mitgelieferte Engine direkt (PowerShell, ffmpeg nötig).

- Engine: `$env:USERPROFILE\WhisperDiktat\app\WhisperDiktat\whispercpp\whisper-server.exe`
- Modell: unter `$env:USERPROFILE\WhisperDiktat\models\ggml` (Datei `ggml-*.bin`, nicht das silero-Modell; bevorzugt large-v3-turbo)

Eigenen Server auf Port 8178 starten und nur diesen wieder beenden:

    ffmpeg -y -i "<Video>" -vn -ac 1 -ar 16000 "$env:TEMP\ton.wav"
    $s = Start-Process "<Engine>" -ArgumentList '-m "<Modell>" --host 127.0.0.1 --port 8178 -l de' -PassThru -WindowStyle Hidden
    # warten, bis http://127.0.0.1:8178/health antwortet
    curl.exe -s http://127.0.0.1:8178/inference -F "file=@$env:TEMP\ton.wav" -F response_format=srt -o "$env:TEMP\ton.srt"
    Stop-Process -Id $s.Id

Bei anderer Sprache `-l auto` nehmen. Ohne Tonspur oder bei Fehlern `--transkript` weglassen und sagen, dass der Ton fehlt.
