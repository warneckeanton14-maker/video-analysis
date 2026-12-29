"""Whisper Diktat - lokale Spracherkennung (whisper.cpp) mit Hotkey,
Tray-Symbol, Einstellungsfenster, Modell-Katalog und schwebendem Mikrofon-Button.

Standard: Caps Lock druecken = Aufnahme starten, nochmal druecken = stoppen und einfuegen.
"""
import ctypes
import ctypes.wintypes
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import wave
import winsound

APP = "Whisper Diktat"
DATA = os.path.join(os.path.expanduser("~"), "WhisperDiktat")
MODELS_DIR = os.path.join(DATA, "models")
CONFIG_PATH = os.path.join(DATA, "config.json")
FROZEN = getattr(sys, "frozen", False)
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(MODELS_DIR, exist_ok=True)

SAMPLE_RATE = 16000
HOLD_DELAY = 0.2      # nur bei reinen Modifier-Kombis (z. B. Strg+Alt) im Halten-Modus
MIN_AUDIO = 0.4
VK_MASK = 0xE8        # unbelegte Taste: verhindert, dass Alt-Loslassen das Menue oeffnet
MODIFIER_SCANS = {29, 42, 54, 56, 91, 92}   # Strg, Shift l/r, Alt, Win l/r
SCAN_ALIAS = {54: 42, 92: 91}               # rechte Shift/Win wie linke behandeln
NICE_NAMES = {58: "Caps Lock", 29: "Strg", 42: "Shift", 56: "Alt", 91: "Win",
              57: "Leertaste", 15: "Tab", 1: "Esc", 28: "Enter"}

# Laufzeit: whisper.cpp (whisper-server.exe) - CUDA, sonst automatisch CPU.
# Modelle: GGML-Dateien aus ggerganov/whisper.cpp auf Hugging Face.
HF_BASE = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
GGML_DIR = os.path.join(MODELS_DIR, "ggml")
# id, Anzeigename, GGML-Name, Beschreibung, 5-Bit-Typ, {Stufe: MB}
CATALOG = [
    ("turbo", "Turbo V3", "large-v3-turbo", "Schnell und sehr genau (empfohlen)", "q5_0",
     {"16": 1549, "8": 834, "5": 547}),
    ("large-v3", "Large V3", "large-v3", "Höchste Genauigkeit, langsamer", "q5_0",
     {"16": 2952, "5": 1031}),
    ("medium", "Medium", "medium", "Gut, mittelschnell", "q5_0", {"16": 1463, "8": 785, "5": 514}),
    ("small", "Small", "small", "Schnell, für schwächere PCs und Handys", "q5_1",
     {"16": 465, "8": 252, "5": 181}),
    ("base", "Base", "base", "Sehr schnell, ungenauer", "q5_1", {"16": 141, "8": 78, "5": 57}),
    ("tiny", "Tiny", "tiny", "Am schnellsten, am ungenauesten", "q5_1", {"16": 74, "8": 42, "5": 31}),
]
CAT = {c[0]: c for c in CATALOG}
# Quantisierung: id, Anzeige, GGML-Typ (None = 5-Bit-Typ des Modells), Hinweis
PRECISIONS = [
    ("16", "16 Bit", "f16", "volle Qualität (Standard)"),
    ("8", "8 Bit", "q8_0", "kaum Verlust, halb so groß"),
    ("5", "5 Bit", None, "kleiner, gut fürs Handy"),
    ("4", "4 Bit", "q4_0", "kleinste Datei, ungenauer"),
]
PREC = {p[0]: p for p in PRECISIONS}
# Kleine Modelle brauchen nicht alle Stufen
MODEL_PRECS = {"tiny": ("16", "8"), "base": ("16", "8", "5")}


def precs_for(mid):
    return MODEL_PRECS.get(mid, tuple(PREC))
LANGS = [("de", "Deutsch"), ("en", "Englisch"), ("auto", "Automatisch erkennen")]

DEFAULTS = {
    "hotkey": [58], "hotkey_label": "Caps Lock", "mode": "toggle",
    "model": "turbo", "precision": "16", "language": "de", "device": "", "beeps": True,
    "float_button": True, "float_only_text": True, "float_pos": None,
}
STARTUP_LNK = os.path.join(os.environ.get("APPDATA", ""),
                           r"Microsoft\Windows\Start Menu\Programs\Startup\Whisper Diktat.lnk")

# Als EXE ohne Konsole sind stdout/stderr None -> Bibliotheken, die darauf schreiben, stuerzen ab
if sys.stdout is None or sys.stderr is None:
    _devnull = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _devnull
    if sys.stderr is None:
        sys.stderr = _devnull
_HAS_CONSOLE = not getattr(sys, "frozen", False)
logging.basicConfig(filename=os.path.join(DATA, "diktat.log"), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
log = logging.getLogger("diktat")
for _noisy in ("comtypes", "PIL"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
if _HAS_CONSOLE:
    log.addHandler(logging.StreamHandler(sys.stdout))

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# whisper.cpp liegt neben der EXE (Build) bzw. unter ~/WhisperDiktat/runtime (Entwicklung)
_wcpp_candidates = [os.path.join(os.path.dirname(sys.executable), "whispercpp")] if FROZEN else []
_wcpp_candidates.append(os.path.join(DATA, "runtime", "whispercpp"))
WCPP_DIR = next((d for d in _wcpp_candidates if os.path.isfile(os.path.join(d, "whisper-server.exe"))),
                _wcpp_candidates[0])
VAD_MODEL = os.path.join(WCPP_DIR, "ggml-silero-v5.1.2.bin")
NO_WINDOW = 0x08000000

import keyboard  # noqa: E402
import numpy as np  # noqa: E402
import pyperclip  # noqa: E402
import sounddevice as sd  # noqa: E402


# ---------------- Hilfen ----------------
def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:  # noqa: BLE001
        log.warning("config.json unlesbar (%s), nehme Standard.", e)
    return cfg


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_PATH)


def ggml_type(mid, prec):
    return PREC[prec][2] or CAT[mid][4]


def model_path(mid, prec):
    return os.path.join(GGML_DIR, f"ggml-{CAT[mid][2]}-{ggml_type(mid, prec)}.bin")


def is_downloaded(mid, prec):
    return os.path.isfile(model_path(mid, prec))


def hf_file(mid, prec):
    """Dateiname auf Hugging Face, oder None, wenn die Stufe lokal umgerechnet wird."""
    if prec not in CAT[mid][5]:
        return None
    t = ggml_type(mid, prec)
    return f"ggml-{CAT[mid][2]}.bin" if t == "f16" else f"ggml-{CAT[mid][2]}-{t}.bin"


def approx_mb(mid, prec):
    sizes = CAT[mid][5]
    if prec in sizes:
        return sizes[prec]
    return {"8": sizes["16"] * 0.54, "4": sizes["5"] * 0.77}[prec]


def downloaded_precs(mid):
    return [p for p in precs_for(mid) if is_downloaded(mid, p)]


def wav_bytes(audio):
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def save_wav(path, audio):
    with open(path, "wb") as f:
        f.write(wav_bytes(audio))



def send_mask_key():
    user32.keybd_event(VK_MASK, 0, 0, 0)
    user32.keybd_event(VK_MASK, 0, 2, 0)


def norm_scan(sc):
    return SCAN_ALIAS.get(sc, sc)


def input_devices():
    """Eingabegeraete der Standard-Host-API (wie Windows sie zeigt)."""
    try:
        default_in = sd.default.device[0]
        api = sd.query_devices(default_in)["hostapi"] if default_in is not None and default_in >= 0 else 0
        names = []
        for d in sd.query_devices():
            if d["max_input_channels"] > 0 and d["hostapi"] == api and d["name"] not in names:
                names.append(d["name"])
        return api, names
    except Exception as e:  # noqa: BLE001
        log.warning("Geraeteliste: %s", e)
        return 0, []


def resolve_device(name):
    if not name:
        return None
    api, _ = input_devices()
    for i, d in enumerate(sd.query_devices()):
        if d["name"] == name and d["hostapi"] == api and d["max_input_channels"] > 0:
            return i
    log.warning("Mikrofon '%s' nicht gefunden, nehme Standard.", name)
    return None


def autostart_target():
    if FROZEN:
        return sys.executable, "--autostart"
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pyw, f'"{os.path.abspath(__file__)}" --autostart'


def set_autostart(on):
    if on:
        exe, args = autostart_target()
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
              "$s.TargetPath=$env:EXE;$s.Arguments=$env:ARGS;"
              "$s.WorkingDirectory=(Split-Path $env:EXE);$s.Save()")
        env = dict(os.environ, LNK=STARTUP_LNK, EXE=exe, ARGS=args)
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env,
                       creationflags=0x08000000, check=False)
    else:
        try:
            os.remove(STARTUP_LNK)
        except FileNotFoundError:
            pass
    return os.path.exists(STARTUP_LNK)


# ---------------- Modelle ----------------
class ModelManager:
    """Laedt GGML-Dateien von Hugging Face; 4 Bit (und fehlende 8 Bit) werden
    lokal aus der 16-Bit-Datei erzeugt."""

    def __init__(self):
        self.progress = {}   # "mid:prec" -> (fertig, gesamt, Phase)
        self.errors = {}

    @staticmethod
    def key(mid, prec):
        return f"{mid}:{prec}"

    def downloading(self, mid, prec):
        return self.key(mid, prec) in self.progress

    def start(self, mid, prec, on_done=None):
        k = self.key(mid, prec)
        if k in self.progress or is_downloaded(mid, prec):
            return
        self.errors.pop(k, None)
        self.progress[k] = (0, 1, "Lädt")
        threading.Thread(target=self._run, args=(mid, prec, on_done), daemon=True).start()

    def _fetch(self, k, fname, dest):
        import urllib.request
        part = dest + ".part"
        log.info("Lade %s herunter ...", fname)
        req = urllib.request.Request(HF_BASE + fname, headers={"User-Agent": "WhisperDiktat"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0) or 1
            done = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                self.progress[k] = (done, total, "Lädt")
        if total > 1 and done != total:
            raise IOError(f"Download unvollständig ({done} von {total} Bytes)")
        os.replace(part, dest)

    def _run(self, mid, prec, on_done):
        k = self.key(mid, prec)
        dest = model_path(mid, prec)
        os.makedirs(GGML_DIR, exist_ok=True)
        tmp_src = None
        try:
            fname = hf_file(mid, prec)
            if fname:
                self._fetch(k, fname, dest)
            else:
                src = model_path(mid, "16")
                if not os.path.isfile(src):
                    self._fetch(k, hf_file(mid, "16"), src)
                    tmp_src = src
                out = dest + ".part"
                self.progress[k] = (0, 1, "Rechne um")
                log.info("Erzeuge %s aus %s ...", os.path.basename(dest), os.path.basename(src))
                r = subprocess.run([os.path.join(WCPP_DIR, "whisper-quantize.exe"), src, out,
                                    ggml_type(mid, prec)], capture_output=True, text=True,
                                   errors="replace", creationflags=NO_WINDOW)
                if r.returncode != 0 or not os.path.isfile(out):
                    raise RuntimeError("whisper-quantize: " + (r.stdout + r.stderr).strip()[-300:])
                os.replace(out, dest)
            log.info("Modell %s (%s Bit) bereit: %s", mid, prec, dest)
        except Exception as e:  # noqa: BLE001
            log.exception("Download/Umrechnung %s fehlgeschlagen", k)
            self.errors[k] = str(e)
            for p in (dest + ".part", model_path(mid, "16") + ".part"):
                try:
                    os.remove(p)
                except OSError:
                    pass
        finally:
            if tmp_src:   # 16-Bit-Datei nur als Zwischenschritt geladen
                try:
                    os.remove(tmp_src)
                except OSError:
                    pass
            self.progress.pop(k, None)
            if on_done:
                on_done(mid, prec)

    @staticmethod
    def delete(mid, prec):
        try:
            os.remove(model_path(mid, prec))
        except FileNotFoundError:
            pass


# ---------------- whisper.cpp-Server ----------------
def _kill_on_close_job():
    """Job-Objekt: whisper-server.exe endet automatisch mit der App (auch bei Absturz)."""
    class BASIC(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", ctypes.c_uint32),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", ctypes.c_uint32),
                    ("f", ctypes.c_size_t), ("g", ctypes.c_uint32), ("h", ctypes.c_uint32)]

    class EXT(ctypes.Structure):
        _fields_ = [("basic", BASIC), ("io", ctypes.c_uint64 * 6), ("i", ctypes.c_size_t),
                    ("j", ctypes.c_size_t), ("k", ctypes.c_size_t), ("l", ctypes.c_size_t)]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job = kernel32.CreateJobObjectW(None, None)
    info = EXT()
    info.basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    return job


class WhisperServer:
    def __init__(self, model_file, gpu=True):
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        args = [os.path.join(WCPP_DIR, "whisper-server.exe"), "-m", model_file,
                "--host", "127.0.0.1", "--port", str(self.port), "-l", "auto", "-bs", "5",
                "-t", str(max(2, min(8, (os.cpu_count() or 4) - 2)))]
        if os.path.isfile(VAD_MODEL):
            args += ["--vad", "-vm", VAD_MODEL]
        if not gpu:
            args.append("-ng")
        env = dict(os.environ, CUDA_CACHE_MAXSIZE="4294967296")  # Blackwell: JIT-Kernel cachen
        self.log_path = os.path.join(DATA, "whisper-server.log")
        self._logf = open(self.log_path, "w", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(args, cwd=WCPP_DIR, env=env, stdout=self._logf,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW)
        try:
            kernel32.AssignProcessToJobObject(_JOB, int(self.proc._handle))
        except Exception:  # noqa: BLE001
            log.warning("Job-Objekt nicht zugewiesen")
        self.url = f"http://127.0.0.1:{self.port}"
        self.where = "?"

    def wait_ready(self, timeout=180):
        import urllib.request
        t_end = time.time() + timeout
        while time.time() < t_end:
            if self.proc.poll() is not None:
                raise RuntimeError(f"whisper-server beendet (Code {self.proc.returncode}): {self.tail()}")
            try:
                urllib.request.urlopen(self.url + "/health", timeout=1).read()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        else:
            raise RuntimeError("whisper-server antwortet nicht")
        self._logf.flush()
        with open(self.log_path, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        self.where = "GPU" if "using CUDA" in txt or "using Vulkan" in txt else "CPU"

    def tail(self, n=400):
        try:
            self._logf.flush()
            with open(self.log_path, encoding="utf-8", errors="replace") as f:
                return f.read()[-n:].strip()
        except OSError:
            return ""

    def transcribe(self, audio, lang):
        import urllib.request
        import uuid
        b = uuid.uuid4().hex
        fields = {"response_format": "json", "language": lang or "auto", "temperature": "0.0",
                  "temperature_inc": "0.2"}
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
                "Content-Type: audio/wav\r\n\r\n").encode() + wav_bytes(audio) + b"\r\n"
        for k, v in fields.items():
            body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        body += f"--{b}--\r\n".encode()
        req = urllib.request.Request(self.url + "/inference", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={b}"})
        with urllib.request.urlopen(req, timeout=300) as r:
            res = json.loads(r.read().decode("utf-8", "replace"))
        if "error" in res:
            raise RuntimeError(res["error"])
        return res.get("text", "").strip()

    def stop(self):
        try:
            self.proc.terminate()
            self.proc.wait(5)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._logf.close()
        except Exception:  # noqa: BLE001
            pass


_JOB = _kill_on_close_job()


# ---------------- Diktat-Kern ----------------
class Dictation:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.load_lock = threading.Lock()
        self.model = None
        self.model_id = None
        self.model_prec = None
        self.model_status = "Kein Modell geladen"
        self.loading = False
        self.pressed = set()
        self.combo_active = False
        self.combo_dirty = False
        self.armed = False
        self.recording = False
        self.busy = 0
        self.frames = []
        self.stream = None
        self.timer = None
        self.capture = None       # Callback beim Aufnehmen eines neuen Hotkeys
        self.jobs = queue.Queue()
        self.apply_hotkey()
        threading.Thread(target=self._worker, daemon=True).start()

    # --- Zustand ---
    @property
    def state(self):
        if self.recording:
            return "rec"
        if self.busy:
            return "busy"
        return "idle"

    def beep(self, freq, ms):
        if self.cfg.get("beeps", True):
            threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()

    # --- Modell ---
    def load_model_async(self, mid=None, prec=None):
        mid = mid or self.cfg["model"]
        self.loading = True
        threading.Thread(target=self._load_model, args=(mid, prec), daemon=True).start()

    def _load_model(self, mid, prec=None):
        with self.load_lock:
            try:
                self._load_model_locked(mid, prec or self.cfg.get("precision", "16"))
            finally:
                self.loading = False

    def _load_model_locked(self, mid, prec):
        name = CAT[mid][1]
        prec = prec if prec in PREC else "16"
        bits = f"{prec} Bit"
        if not is_downloaded(mid, prec):
            self.model_status = f"{name} ({bits}) ist nicht heruntergeladen"
            log.warning(self.model_status)
            return
        if not os.path.isfile(os.path.join(WCPP_DIR, "whisper-server.exe")):
            self.model_status = f"whisper.cpp fehlt in {WCPP_DIR}"
            log.error(self.model_status)
            return
        self.loading = True
        self.model_status = f"Lade {name} ({bits}) …"
        log.info("Lade Modell %s (%s) mit whisper.cpp ...", mid, bits)
        path = model_path(mid, prec)
        warm = os.path.join(WCPP_DIR, "warmup.wav")
        with self.lock:
            old, self.model = self.model, None
            self.model_id = self.model_prec = None
        if old:
            old.stop()
        try:
            srv = None
            for gpu in (True, False):
                try:
                    srv = WhisperServer(path, gpu=gpu)
                    srv.wait_ready()
                    # Probelauf: beim allerersten Start uebersetzt der Treiber die GPU-Kernel (kann dauern)
                    self.model_status = f"Lade {name} ({bits}) – erster Start auf der Grafikkarte dauert länger …"
                    t0 = time.time()
                    if os.path.isfile(warm):
                        with wave.open(warm) as w:
                            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
                        srv.transcribe(a.astype(np.float32) / 32768, self.lang() or "de")
                    log.info("Probelauf %.1fs", time.time() - t0)
                    break
                except Exception as e:  # noqa: BLE001
                    tail = srv.tail() if srv else ""
                    if srv:
                        srv.stop()
                    srv = None
                    if not gpu:
                        raise
                    log.warning("Start mit GPU fehlgeschlagen (%s), nehme CPU. %s", e, tail[-300:])
            with self.lock:
                self.model, self.model_id, self.model_prec = srv, mid, prec
            self.model_status = f"{name} bereit ({srv.where}, {bits})"
            log.info("Modell %s auf %s geladen (%s, %s).", mid, srv.where, bits, os.path.basename(path))
        except Exception as e:  # noqa: BLE001
            log.exception("Modell %s laden fehlgeschlagen", mid)
            self.model_status = f"Fehler beim Laden von {name}: {e}"
        finally:
            self.loading = False

    def shutdown(self):
        with self.lock:
            m, self.model = self.model, None
        if m:
            m.stop()

    def lang(self):
        lg = self.cfg.get("language", "de")
        return None if lg == "auto" else lg

    # --- Hotkey ---
    def apply_hotkey(self):
        with self.lock:
            self.combo = {norm_scan(s) for s in self.cfg["hotkey"]}
            self.mod_only = self.combo <= MODIFIER_SCANS
            # einzelne normale Taste (z. B. Caps Lock) wird geschluckt
            self.suppress = len(self.combo) == 1 and not self.mod_only
            self.pressed.clear()
            self.combo_active = False

    def on_key(self, e):
        """keyboard-Hook (blockierend). True = Taste durchlassen."""
        if e.scan_code == -VK_MASK or e.scan_code <= 0:
            return True
        sc = norm_scan(e.scan_code)
        down = e.event_type == "down"
        if self.capture is not None:
            self.capture(e, sc, down)
            return False
        if sc in self.combo:
            with self.lock:
                if down:
                    if sc not in self.pressed:
                        self.pressed.add(sc)
                        if self.pressed >= self.combo and not self.combo_active:
                            self.combo_active = True
                            self.combo_dirty = False
                            self._combo_down()
                else:
                    self.pressed.discard(sc)
                    if self.combo_active:
                        self.combo_active = False
                        self._combo_up()
            return not self.suppress
        if down and self.combo_active and not self.combo_dirty:
            with self.lock:
                self.combo_dirty = True
                if self.cfg["mode"] == "hold" and self.mod_only:
                    self._cancel()
        return True

    def _combo_down(self):
        if self.cfg["mode"] == "toggle":
            if not self.mod_only:
                self.toggle()
        else:
            self._arm(HOLD_DELAY if self.mod_only else 0)

    def _combo_up(self):
        if self.cfg["mode"] == "toggle":
            if self.mod_only and not self.combo_dirty:
                self.toggle()
        else:
            self._release()

    # --- Aufnahme ---
    def _cb(self, indata, frames, t, status):
        self.frames.append(indata.copy())

    def _open_stream(self):
        self.frames = []
        self.stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                     device=resolve_device(self.cfg.get("device")),
                                     dtype="float32", callback=self._cb)
        self.stream.start()

    def _close_stream(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:  # noqa: BLE001
                pass
            self.stream = None

    def _can_record(self):
        if self.model is None:
            log.warning("Aufnahme abgelehnt: %s", self.model_status)
            self.beep(200, 300)
            return False
        return True

    def toggle(self):
        with self.lock:
            if self.recording:
                self._finish()
            else:
                self._begin()

    def _begin(self):
        if not self._can_record():
            return
        try:
            self._open_stream()
        except Exception as ex:  # noqa: BLE001
            log.error("Mikrofon: %s", ex)
            self.beep(200, 300)
            return
        self.recording = True
        if 56 in self.combo:
            send_mask_key()
        self.beep(1000, 60)

    def _finish(self):
        self.recording = False
        self._close_stream()
        frames, self.frames = self.frames, []
        if frames:
            self.beep(600, 60)
            self.busy += 1
            self.jobs.put(np.concatenate(frames)[:, 0])

    def _arm(self, delay):
        if not self._can_record():
            return
        try:
            self._open_stream()
        except Exception as ex:  # noqa: BLE001
            log.error("Mikrofon: %s", ex)
            self.beep(200, 300)
            return
        self.armed = True
        if delay <= 0:
            self._start_hold()
        else:
            self.timer = threading.Timer(delay, self._start_hold)
            self.timer.start()

    def _start_hold(self):
        with self.lock:
            if self.armed:
                self.recording = True
                if 56 in self.combo:
                    send_mask_key()
                self.beep(1000, 60)

    def _cancel(self):
        if self.timer:
            self.timer.cancel()
        if self.recording:
            self.beep(300, 80)
        self.armed = False
        self.recording = False
        self._close_stream()
        self.frames = []

    def _release(self):
        if self.timer:
            self.timer.cancel()
        was_rec = self.armed and self.recording
        self.armed = False
        if was_rec:
            self._finish()
        else:
            self.recording = False
            self._close_stream()
            self.frames = []

    # --- Transkription ---
    def _worker(self):
        while True:
            audio = self.jobs.get()
            try:
                self._transcribe(audio)
            except Exception:  # noqa: BLE001
                log.exception("Worker-Fehler")
            finally:
                self.busy -= 1

    def _transcribe(self, audio):
        dur = len(audio) / SAMPLE_RATE
        peak = float(np.abs(audio).max()) if len(audio) else 0.0
        rms = float(np.sqrt((audio ** 2).mean())) if len(audio) else 0.0
        save_wav(os.path.join(DATA, "letzte_aufnahme.wav"), audio)
        if dur < MIN_AUDIO:
            log.info("%.1fs Audio zu kurz, verworfen.", dur)
            return
        if peak < 0.001:
            log.warning("%.1fs Audio ist stumm (Spitze %.4f) - Mikrofon stumm/falsches Geraet?", dur, peak)
            self.beep(200, 300)
            return
        if peak < 0.5:
            audio = audio * min(0.8 / peak, 50.0)
        t0 = time.time()
        srv = self.model
        if srv is None:
            log.warning("Kein Modell geladen, Aufnahme verworfen.")
            self.beep(200, 300)
            return
        text = " ".join(srv.transcribe(audio, self.lang()).split())
        log.info("%.1fs Audio (Spitze %.3f, RMS %.4f) -> %.2fs [%s %s Bit]: %s",
                 dur, peak, rms, time.time() - t0, self.model_id, self.model_prec, text)
        if text:
            self._paste(text + " ")
        else:
            self.beep(300, 150)

    @staticmethod
    def _modifiers_down():
        return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C))

    def _paste(self, text):
        t_end = time.time() + 3
        while self._modifiers_down() and time.time() < t_end:
            time.sleep(0.02)
        try:
            old = pyperclip.paste()
        except Exception:  # noqa: BLE001
            old = None
        pyperclip.copy(text)
        time.sleep(0.05)
        keyboard.send("ctrl+v")
        time.sleep(0.3)
        if old is not None:
            pyperclip.copy(old)


# ---------------- Textfeld-Erkennung ----------------
class FocusWatcher:
    """Prueft regelmaessig, ob gerade ein Textfeld den Fokus hat (UI Automation + Caret)."""
    EDIT, DOCUMENT, COMBO = 50004, 50030, 50003
    VALUE_PATTERN = 10002

    def __init__(self):
        self.text_focus = False
        self.enabled = True
        threading.Thread(target=self._run, daemon=True).start()

    def _caret(self):
        class GUITHREADINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                        ("hwndActive", ctypes.c_void_p), ("hwndFocus", ctypes.c_void_p),
                        ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
                        ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p),
                        ("rcCaret", ctypes.wintypes.RECT)]
        gi = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        fg = user32.GetForegroundWindow()
        tid = user32.GetWindowThreadProcessId(fg, None)
        if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(gi)):
            return bool(gi.hwndCaret)
        return False

    def _run(self):
        uia = None
        try:
            import comtypes
            import comtypes.client
            comtypes.CoInitialize()
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen.UIAutomationClient import (CUIAutomation, IUIAutomation,
                                                         IUIAutomationValuePattern)
            uia = comtypes.CoCreateInstance(CUIAutomation._reg_clsid_, interface=IUIAutomation,
                                            clsctx=comtypes.CLSCTX_INPROC_SERVER)
        except Exception as e:  # noqa: BLE001
            log.warning("UI Automation nicht verfuegbar (%s), nutze nur Caret.", e)
        while True:
            time.sleep(0.3)
            if not self.enabled:
                continue
            found = False
            try:
                if uia is not None:
                    el = uia.GetFocusedElement()
                    ct = el.CurrentControlType
                    if ct in (self.EDIT, self.DOCUMENT, self.COMBO):
                        try:
                            vp = el.GetCurrentPattern(self.VALUE_PATTERN)
                            if vp:
                                vp = vp.QueryInterface(IUIAutomationValuePattern)
                                found = not vp.CurrentIsReadOnly
                        except Exception:  # noqa: BLE001
                            pass
                        if not found and ct == self.EDIT:
                            found = bool(el.CurrentIsKeyboardFocusable)
            except Exception:  # noqa: BLE001
                pass
            if not found:
                try:
                    found = self._caret()
                except Exception:  # noqa: BLE001
                    pass
            self.text_focus = found


# ---------------- Oberflaeche ----------------
COLORS = {"rec": "#e01b24", "busy": "#ff9900", "idle": "#3a3f47"}
KEY = "#010101"


def make_icon_image(color="#3a3f47", size=64):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 64
    d.ellipse([2 * s, 2 * s, 62 * s, 62 * s], fill=color, outline="white", width=max(1, int(3 * s)))
    d.rounded_rectangle([25 * s, 13 * s, 39 * s, 38 * s], radius=7 * s, fill="white")
    d.arc([18 * s, 22 * s, 46 * s, 46 * s], 0, 180, fill="white", width=max(1, int(3 * s)))
    d.line([32 * s, 46 * s, 32 * s, 52 * s], fill="white", width=max(1, int(3 * s)))
    d.line([25 * s, 52 * s, 39 * s, 52 * s], fill="white", width=max(1, int(3 * s)))
    return img


def make_noactivate(win):
    win.update_idletasks()
    hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
    style = user32.GetWindowLongW(hwnd, -20)
    # TOOLWINDOW | NOACTIVATE | TOPMOST
    user32.SetWindowLongW(hwnd, -20, style | 0x80 | 0x08000000 | 0x8)
    return hwnd


class CursorDot:
    """Punkt am Mauszeiger waehrend Aufnahme (rot) und Erkennung (orange)."""
    SIZE = 16

    def __init__(self, root, d):
        import tkinter as tk
        self.d = d
        self.w = tk.Toplevel(root)
        self.w.withdraw()
        self.w.overrideredirect(True)
        self.w.attributes("-topmost", True)
        self.w.configure(bg=KEY)
        self.w.attributes("-transparentcolor", KEY)
        s = self.SIZE
        self.c = tk.Canvas(self.w, width=s + 4, height=s + 4, bg=KEY, highlightthickness=0)
        self.c.pack()
        self.dot = self.c.create_oval(2, 2, s + 2, s + 2, fill=COLORS["rec"], outline="white", width=2)
        self.w.deiconify()
        hwnd = make_noactivate(self.w)
        style = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20)   # LAYERED | TRANSPARENT
        self.w.withdraw()
        self.shown = False

    def update(self):
        st = self.d.state
        if st in ("rec", "busy"):
            pt = ctypes.wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            self.c.itemconfigure(self.dot, fill=COLORS[st])
            self.w.geometry(f"+{pt.x + 14}+{pt.y + 18}")
            if not self.shown:
                self.w.deiconify()
                self.w.attributes("-topmost", True)
                self.shown = True
        elif self.shown:
            self.w.withdraw()
            self.shown = False


class FloatButton:
    """Schwebender Mikrofon-Button. Klick = Aufnahme starten/stoppen, ziehen = verschieben.
    Er nimmt den Fokus nicht weg, der Text landet im aktiven Textfeld."""
    SIZE = 52

    def __init__(self, root, app):
        import tkinter as tk
        from PIL import ImageTk
        self.app = app
        self.d = app.d
        self.w = tk.Toplevel(root)
        self.w.withdraw()
        self.w.overrideredirect(True)
        self.w.attributes("-topmost", True)
        self.w.configure(bg=KEY)
        self.w.attributes("-transparentcolor", KEY)
        self.imgs = {k: ImageTk.PhotoImage(make_icon_image(v, self.SIZE)) for k, v in COLORS.items()}
        self.c = tk.Canvas(self.w, width=self.SIZE, height=self.SIZE, bg=KEY,
                           highlightthickness=0, cursor="hand2")
        self.c.pack()
        self.img_id = self.c.create_image(0, 0, anchor="nw", image=self.imgs["idle"])
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        self.c.bind("<ButtonRelease-1>", self._release)
        pos = app.cfg.get("float_pos")
        if not pos:
            sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            pos = [sw - 110, sh - 190]
        self.x, self.y = pos
        self.w.geometry(f"+{self.x}+{self.y}")
        self.w.deiconify()
        make_noactivate(self.w)
        self.w.withdraw()
        self.shown = False
        self.cur = "idle"
        self._start = None

    def _press(self, e):
        self._start = (e.x_root, e.y_root, self.x, self.y)
        self._moved = False

    def _drag(self, e):
        if not self._start:
            return
        dx, dy = e.x_root - self._start[0], e.y_root - self._start[1]
        if abs(dx) + abs(dy) > 4:
            self._moved = True
        if self._moved:
            self.x, self.y = self._start[2] + dx, self._start[3] + dy
            self.w.geometry(f"+{self.x}+{self.y}")

    def _release(self, e):
        if self._start and not self._moved:
            threading.Thread(target=self.d.toggle, daemon=True).start()
        elif self._moved:
            self.app.cfg["float_pos"] = [self.x, self.y]
            save_config(self.app.cfg)
        self._start = None

    def update(self):
        cfg = self.app.cfg
        st = self.d.state
        want = cfg.get("float_button") and (
            not cfg.get("float_only_text") or st != "idle" or self.app.focus.text_focus
            or self._start is not None)
        if want and not self.shown:
            self.w.deiconify()
            self.w.attributes("-topmost", True)
            self.shown = True
        elif not want and self.shown:
            self.w.withdraw()
            self.shown = False
        if st != self.cur:
            self.cur = st
            self.c.itemconfigure(self.img_id, image=self.imgs[st])


class SettingsWindow:
    def __init__(self, app):
        import tkinter as tk
        from tkinter import ttk
        self.app = app
        self.d = app.d
        cfg = app.cfg
        self.w = tk.Toplevel(app.root)
        self.w.title(f"{APP} – Einstellungen")
        self.w.resizable(False, False)
        self.w.protocol("WM_DELETE_WINDOW", self.close)
        try:
            from PIL import ImageTk
            self._icon = ImageTk.PhotoImage(make_icon_image(COLORS["rec"], 32))
            self.w.iconphoto(False, self._icon)
        except Exception:  # noqa: BLE001
            pass
        pad = {"padx": 10, "pady": 6}
        main = ttk.Frame(self.w, padding=12)
        main.pack(fill="both", expand=True)

        # --- Hotkey ---
        hk = ttk.LabelFrame(main, text="Tastenkürzel", padding=10)
        hk.grid(row=0, column=0, sticky="ew", **pad)
        ttk.Label(hk, text="Taste:").grid(row=0, column=0, sticky="w")
        self.hk_label = ttk.Label(hk, text=cfg["hotkey_label"], font=("Segoe UI", 10, "bold"), width=22)
        self.hk_label.grid(row=0, column=1, sticky="w", padx=6)
        self.hk_btn = ttk.Button(hk, text="Ändern …", command=self.capture_hotkey)
        self.hk_btn.grid(row=0, column=2, padx=4)
        ttk.Button(hk, text="Caps Lock", command=lambda: self.set_hotkey([58], "Caps Lock")).grid(
            row=0, column=3, padx=4)
        self.mode = tk.StringVar(value=cfg["mode"])
        ttk.Radiobutton(hk, text="Umschalten (drücken = Start, nochmal drücken = Stopp)",
                        variable=self.mode, value="toggle", command=self.save_mode).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Radiobutton(hk, text="Halten (gedrückt halten, loslassen = Stopp)",
                        variable=self.mode, value="hold", command=self.save_mode).grid(
            row=2, column=0, columnspan=4, sticky="w")

        # --- Modelle ---
        mf = ttk.LabelFrame(main, text="Modelle", padding=10)
        mf.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Label(mf, text="Modell anklicken, darunter die Quantisierung wählen, dann „Verwenden“.   "
                           "Laufzeit: whisper.cpp", foreground="#555").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        cols = ("name", "size", "desc", "status")
        self.tree = ttk.Treeview(mf, columns=cols, show="headings", height=len(CATALOG), selectmode="browse")
        for c, t, wdt in (("name", "Modell", 100), ("size", "Größe", 80), ("desc", "Beschreibung", 270),
                          ("status", "Status", 190)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=wdt, anchor="w")
        act_m, act_p = cfg["model"], cfg.get("precision", "16")
        # gewaehlte Stufe je Modell: aktive, sonst groesste vorhandene, sonst 16 Bit
        self.choice = {}
        for c in CATALOG:
            mid = c[0]
            have = downloaded_precs(mid)
            self.choice[mid] = act_p if mid == act_m else (have[0] if have else "16")
            self.tree.insert("", "end", iid=mid, values=(c[1], "", c[3], ""))
        self.tree.grid(row=1, column=0, columnspan=4, sticky="ew")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        self.tree.bind("<Double-1>", lambda e: self.use_model())

        qf = ttk.Frame(mf)
        qf.grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Label(qf, text="Quantisierung:").pack(side="left")
        self.prec = tk.StringVar(value=act_p)
        self.prec_btns = {}
        for p in PRECISIONS:
            b = ttk.Radiobutton(qf, text=p[1], variable=self.prec, value=p[0], command=self.on_prec)
            b.pack(side="left", padx=(8, 0))
            self.prec_btns[p[0]] = b
        self.prec_hint = ttk.Label(qf, text="", foreground="#555")
        self.prec_hint.pack(side="left", padx=(14, 0))

        self.b_dl = ttk.Button(mf, text="Herunterladen", command=self.download)
        self.b_use = ttk.Button(mf, text="Verwenden", command=self.use_model)
        self.b_del = ttk.Button(mf, text="Löschen", command=self.delete_model)
        self.b_dl.grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.b_use.grid(row=3, column=1, sticky="w", pady=(8, 0), padx=6)
        self.b_del.grid(row=3, column=2, sticky="w", pady=(8, 0))
        self.pbar = ttk.Progressbar(mf, length=200, mode="determinate")
        self.pbar.grid(row=3, column=3, sticky="e", pady=(8, 0))
        self.model_status = ttk.Label(mf, text="", wraplength=640)
        self.model_status.grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.tree.selection_set(act_m)
        self.tree.see(act_m)

        # --- Sprache / Mikrofon ---
        gf = ttk.LabelFrame(main, text="Aufnahme", padding=10)
        gf.grid(row=2, column=0, sticky="ew", **pad)
        ttk.Label(gf, text="Sprache:").grid(row=0, column=0, sticky="w")
        self.lang = ttk.Combobox(gf, state="readonly", width=28, values=[n for _, n in LANGS])
        self.lang.current([c for c, _ in LANGS].index(cfg.get("language", "de")))
        self.lang.bind("<<ComboboxSelected>>", self.save_lang)
        self.lang.grid(row=0, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(gf, text="Mikrofon:").grid(row=1, column=0, sticky="w")
        _, self.devs = input_devices()
        self.dev = ttk.Combobox(gf, state="readonly", width=45, values=["Windows-Standard"] + self.devs)
        cur = cfg.get("device") or ""
        self.dev.current(self.devs.index(cur) + 1 if cur in self.devs else 0)
        self.dev.bind("<<ComboboxSelected>>", self.save_dev)
        self.dev.grid(row=1, column=1, sticky="w", padx=6, pady=2)
        # Mausrad darf Sprache/Mikrofon nicht versehentlich umstellen
        for cb in (self.lang, self.dev):
            cb.bind("<MouseWheel>", lambda e: "break")

        # --- Button / Sonstiges ---
        of = ttk.LabelFrame(main, text="Anzeige und Start", padding=10)
        of.grid(row=3, column=0, sticky="ew", **pad)
        self.v_float = tk.BooleanVar(value=cfg.get("float_button", True))
        self.v_only = tk.BooleanVar(value=cfg.get("float_only_text", True))
        self.v_beeps = tk.BooleanVar(value=cfg.get("beeps", True))
        self.v_auto = tk.BooleanVar(value=os.path.exists(STARTUP_LNK))
        ttk.Checkbutton(of, text="Schwebenden Mikrofon-Button anzeigen (ziehen zum Verschieben)",
                        variable=self.v_float, command=self.save_flags).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(of, text="    … nur wenn gerade ein Textfeld aktiv ist",
                        variable=self.v_only, command=self.save_flags).grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(of, text="Töne bei Start/Stopp", variable=self.v_beeps,
                        command=self.save_flags).grid(row=2, column=0, sticky="w")
        ttk.Checkbutton(of, text="Mit Windows starten", variable=self.v_auto,
                        command=self.save_auto).grid(row=3, column=0, sticky="w")

        bf = ttk.Frame(main)
        bf.grid(row=4, column=0, sticky="ew", padx=10, pady=(4, 0))
        ttk.Button(bf, text="Log öffnen", command=lambda: os.startfile(os.path.join(DATA, "diktat.log"))).pack(
            side="left")
        ttk.Button(bf, text="Schließen", command=self.close).pack(side="right")
        ttk.Button(bf, text="Beenden", command=app.quit).pack(side="right", padx=6)

        self.refresh()
        self.w.update_idletasks()
        sw, sh = self.w.winfo_screenwidth(), self.w.winfo_screenheight()
        self.w.geometry(f"+{(sw - self.w.winfo_width()) // 2}+{(sh - self.w.winfo_height()) // 3}")
        self.show()

    # --- Fenster ---
    def show(self):
        self.w.deiconify()
        self.w.lift()
        self.w.attributes("-topmost", True)
        self.w.after(200, lambda: self.w.attributes("-topmost", False))
        self.w.focus_force()

    def close(self):
        if self.d.capture is not None:
            self.d.capture = None
        self.w.withdraw()

    def alive(self):
        try:
            return bool(self.w.winfo_exists())
        except Exception:  # noqa: BLE001
            return False

    # --- Hotkey ---
    def capture_hotkey(self):
        self.hk_label.configure(text="Taste(n) drücken …")
        self.hk_btn.state(["disabled"])
        held, combo, names = set(), [], []

        def cb(e, sc, down):
            if down and sc not in held:
                held.add(sc)
                if sc not in combo:
                    combo.append(sc)
                    nm = NICE_NAMES.get(sc) or (e.name or f"#{sc}").title()
                    names.append(nm)
            elif not down:
                held.discard(sc)
                if not held and combo:
                    self.d.capture = None
                    self.app.call(lambda: self.set_hotkey(list(combo), "+".join(names)))
        self.d.capture = cb

    def set_hotkey(self, scans, label):
        self.app.cfg["hotkey"], self.app.cfg["hotkey_label"] = scans, label
        save_config(self.app.cfg)
        self.d.apply_hotkey()
        self.hk_label.configure(text=label)
        self.hk_btn.state(["!disabled"])
        log.info("Neuer Hotkey: %s %s", label, scans)

    def save_mode(self):
        self.app.cfg["mode"] = self.mode.get()
        save_config(self.app.cfg)
        self.d.apply_hotkey()

    # --- Modelle ---
    def sel(self):
        """(markiertes Modell, gewählte Stufe)."""
        s = self.tree.selection()
        if not s:
            return None, None
        return s[0], self.choice[s[0]]

    def on_select(self):
        mid, prec = self.sel()
        if mid:
            self.prec.set(prec)
        self.refresh()

    def on_prec(self):
        mid, _ = self.sel()
        if mid and self.prec.get() in precs_for(mid):
            self.choice[mid] = self.prec.get()
        self.refresh()

    def download(self):
        mid, prec = self.sel()
        if mid and prec:
            self.app.mm.start(mid, prec)
            self.refresh()

    def use_model(self):
        mid, prec = self.sel()
        if not mid or not prec:
            return
        if not is_downloaded(mid, prec):
            self.app.mm.start(mid, prec, on_done=lambda m, p: self.app.call(lambda: self._after_dl_use(m, p)))
            self.refresh()
            return
        self.app.cfg["model"], self.app.cfg["precision"] = mid, prec
        save_config(self.app.cfg)
        self.d.load_model_async(mid, prec)
        self.refresh()

    def _after_dl_use(self, mid, prec):
        if is_downloaded(mid, prec) and self.sel() == (mid, prec):
            self.use_model()

    def is_active(self, mid, prec):
        return mid == self.d.model_id and prec == self.d.model_prec

    def delete_model(self):
        from tkinter import messagebox
        mid, prec = self.sel()
        if not mid or not prec or not is_downloaded(mid, prec):
            return
        if self.is_active(mid, prec):
            messagebox.showinfo(APP, "Diese Datei ist gerade aktiv. Wähle erst eine andere aus.", parent=self.w)
            return
        if messagebox.askyesno(APP, f"{CAT[mid][1]} ({prec} Bit) von der Festplatte löschen?", parent=self.w):
            self.app.mm.delete(mid, prec)
            self.refresh()

    def save_lang(self, _=None):
        self.app.cfg["language"] = LANGS[self.lang.current()][0]
        save_config(self.app.cfg)

    def save_dev(self, _=None):
        i = self.dev.current()
        self.app.cfg["device"] = "" if i <= 0 else self.devs[i - 1]
        save_config(self.app.cfg)

    def save_flags(self):
        c = self.app.cfg
        c["float_button"], c["float_only_text"], c["beeps"] = (
            self.v_float.get(), self.v_only.get(), self.v_beeps.get())
        save_config(c)

    def save_auto(self):
        self.v_auto.set(set_autostart(self.v_auto.get()))

    def _row_status(self, mid):
        mm = self.app.mm
        for p in precs_for(mid):
            if mm.downloading(mid, p):
                done, total, phase = mm.progress[mm.key(mid, p)]
                return f"{phase} {p} Bit … {min(99, int(done * 100 / max(total, 1)))} %"
        if self.d.loading and mid == self.app.cfg["model"]:
            return f"wird geladen ({self.app.cfg.get('precision')} Bit) …"
        have = downloaded_precs(mid)
        if mid == self.d.model_id:
            rest = [p for p in have if p != self.d.model_prec]
            return f"● aktiv ({self.d.model_prec} Bit)" + (f", auch {', '.join(rest)}" if rest else "")
        if have:
            return "vorhanden: " + ", ".join(have) + " Bit"
        if any(mm.key(mid, p) in mm.errors for p in precs_for(mid)):
            return "Fehler beim Download"
        return "—"

    def _set_row(self, iid, values):
        if list(self.tree.item(iid, "values")) != list(values):
            self.tree.item(iid, values=values)

    @staticmethod
    def _size(mid, p):
        mb = approx_mb(mid, p)
        size = f"{mb / 1024:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB"
        return ("ca. " + size) if hf_file(mid, p) is None else size

    def refresh(self):
        mm = self.app.mm
        for c in CATALOG:
            mid = c[0]
            self._set_row(mid, (c[1], self._size(mid, self.choice[mid]), c[3], self._row_status(mid)))
        mid, p = self.sel()
        allowed = precs_for(mid) if mid else ()
        for pid, b in self.prec_btns.items():
            b.state(["!disabled"] if pid in allowed else ["disabled"])
        if p:
            have = "vorhanden" if is_downloaded(mid, p) else "nicht heruntergeladen"
            self.prec_hint.configure(text=f"{PREC[p][3]} · {self._size(mid, p)} · {have}")
        else:
            self.prec_hint.configure(text="")
        k = mm.key(mid, p) if p else None
        dl = bool(p) and is_downloaded(mid, p)
        busy = bool(p) and mm.downloading(mid, p)
        active = bool(p) and self.is_active(mid, p)
        self.b_dl.state(["disabled"] if (not p or dl or busy) else ["!disabled"])
        self.b_use.state(["disabled"] if (not p or busy or active) else ["!disabled"])
        self.b_del.state(["disabled"] if (not dl or active) else ["!disabled"])
        if busy:
            done, total, _ = mm.progress[k]
            self.pbar.configure(value=done * 100 / max(total, 1))
        else:
            self.pbar.configure(value=100 if dl else 0)
        status = self.d.model_status
        if k in mm.errors:
            status = f"Download-Fehler: {mm.errors[k][:160]}"
        elif p and not dl and not busy:
            status += ("   ·   „Verwenden“ lädt diese Datei herunter und schaltet um."
                       if hf_file(mid, p) else
                       f"   ·   {p} Bit wird aus der 16-Bit-Datei lokal erzeugt („Verwenden“).")
        self.model_status.configure(text=status)


class App:
    def __init__(self, show_settings):
        import tkinter as tk
        self.cfg = load_config()
        if self.cfg["model"] not in CAT:
            self.cfg["model"] = "turbo"
        if self.cfg.get("precision") not in precs_for(self.cfg["model"]):
            self.cfg["precision"] = "16"
        self.calls = queue.Queue()
        self.root = tk.Tk()
        self.root.withdraw()
        self.d = Dictation(self.cfg)
        self.mm = ModelManager()
        self.focus = FocusWatcher()
        self.dot = CursorDot(self.root, self.d)
        self.fbtn = FloatButton(self.root, self)
        self.settings = None
        self.tray = None
        self.tray_state = None
        self.show_event = kernel32.CreateEventW(None, False, False, "WhisperDiktatShowSettings")
        keyboard.hook(self.d.on_key, suppress=True)
        self.d.load_model_async()
        self._start_tray()
        if show_settings or not os.path.exists(CONFIG_PATH) or not is_downloaded(self.cfg["model"],
                                                                                self.cfg["precision"]):
            self.call(self.open_settings)
        if not os.path.exists(CONFIG_PATH):
            save_config(self.cfg)
        log.info("Bereit: %s (%s) zum Diktieren.", self.cfg["hotkey_label"], self.cfg["mode"])
        self.root.after(30, self.tick)

    def call(self, fn):
        self.calls.put(fn)

    def _start_tray(self):
        try:
            import pystray
            self.tray_imgs = {k: make_icon_image(v) for k, v in COLORS.items()}
            menu = pystray.Menu(
                pystray.MenuItem("Einstellungen", lambda: self.call(self.open_settings), default=True),
                pystray.MenuItem("Aufnahme starten/stoppen",
                                 lambda: threading.Thread(target=self.d.toggle, daemon=True).start()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Beenden", lambda: self.call(self.quit)))
            self.tray = pystray.Icon("WhisperDiktat", self.tray_imgs["idle"], APP, menu)
            self.tray.run_detached()
        except Exception:  # noqa: BLE001
            log.exception("Tray-Symbol fehlgeschlagen")

    def open_settings(self):
        if self.settings and self.settings.alive():
            self.settings.refresh()
            self.settings.show()
        else:
            self.settings = SettingsWindow(self)

    def quit(self):
        log.info("Beende.")
        self.d.shutdown()
        try:
            keyboard.unhook_all()
        except Exception:  # noqa: BLE001
            pass
        if self.tray:
            self.tray.stop()
        self.root.destroy()
        os._exit(0)

    def tick(self):
        try:
            while True:
                self.calls.get_nowait()()
        except queue.Empty:
            pass
        if kernel32.WaitForSingleObject(self.show_event, 0) == 0:
            self.open_settings()
        self.dot.update()
        self.fbtn.update()
        self.focus.enabled = bool(self.cfg.get("float_button") and self.cfg.get("float_only_text"))
        st = self.d.state
        if self.tray and st != self.tray_state:
            self.tray_state = st
            self.tray.icon = self.tray_imgs[st]
            self.tray.title = {"rec": f"{APP}: Aufnahme läuft", "busy": f"{APP}: erkenne …"}.get(
                st, f"{APP} – {self.cfg['hotkey_label']}")
        if self.settings and self.settings.alive() and self.settings.w.state() == "normal":
            self._ref = getattr(self, "_ref", 0) + 1
            if self._ref % 10 == 0:
                self.settings.refresh()
        self.root.after(30, self.tick)

    def run(self):
        self.root.mainloop()


def main():
    mutex = kernel32.CreateMutexW(None, False, "WhisperDiktatMutex")  # noqa: F841
    if kernel32.GetLastError() == 183:
        ev = kernel32.OpenEventW(0x0002, False, "WhisperDiktatShowSettings")  # EVENT_MODIFY_STATE
        if ev:
            kernel32.SetEvent(ev)
        sys.exit(0)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        pass
    App(show_settings="--autostart" not in sys.argv).run()


if __name__ == "__main__":
    main()
