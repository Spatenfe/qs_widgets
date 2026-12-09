#!/usr/bin/env python3
"""Push-to-talk dictation for Hyprland.

  dictate.py daemon   keep a speech-to-text model loaded, record and transcribe on request
  dictate.py start    start recording (on key press)
  dictate.py stop     stop recording -> final transcription is typed into the focused window
  dictate.py model    load / unload the model (bar click)
  dictate.py asktext QUESTION   ask Claude in text (sidebar): answered silently, in the history
  dictate.py paste ADDR TEXT    paste TEXT into window ADDR if it has focus ("" = any; sidebar)
  dictate.py clearhistory       empty the history

The model depends on the hardware (DICTATE_ENGINE=auto): with a usable NVIDIA GPU, Whisper
(DICTATE_MODEL, default large-v3-turbo, multilingual) on CUDA; without one, NVIDIA Parakeet TDT
0.6B v2 (English) int8 on the CPU via onnx-asr: ~0.8 GB RAM, a 7 s sentence in ~0.5 s, and more
accurate than Whisper small. On the CPU the model is unloaded after DICTATE_IDLE_UNLOAD seconds
without use (default 600; 0 = never) and loaded again (~2 s) on the next press, while recording.

While recording, the daemon re-transcribes the audio a few times a second and writes a
live preview to $XDG_RUNTIME_DIR/dictate.preview (shown in the bar). When the key is
released, a full-context, higher-accuracy pass is typed once no modifier key is held
(otherwise typed letters would turn into shortcuts). If the text ends with the word
"enter" (optionally followed by . ! ? ,), the word is dropped and Return is pressed.
"go to (the) start/beginning" jumps to the start of the field (Ctrl+Home) and types the
following words there; "go to (the) back/end" jumps back to the end (Ctrl+End). The current
target (front/back) is written to $XDG_RUNTIME_DIR/dictate.target for the bar. Every new
dictation starts at the back again: if the last one left the cursor at the front of the
same window, Ctrl+End is pressed first (unless the dictation starts with a jump itself).

dictate.sh creates $XDG_RUNTIME_DIR/dictate.rec on start and removes it on stop, so a
stop that overtakes its start still wins (the late start is ignored). The daemon also
watches the physical D key and stops as soon as it is released (Ctrl may go up first).

Hands-free: hold Ctrl and tap D twice quickly -> the recording is locked and keeps going
after the keys are released; the next Ctrl+D ends it.

A late "enter": the mic keeps listening while the text is typed and for ENTER_GRACE seconds
afterwards; if that tail is just the word "enter", Return is pressed.

Ask mode (dictate.py ask, Ctrl+Shift+D): the same push-to-talk, but the question goes to an
LLM CLI and the answer is spoken (see ask.py). Any new press, or a click on the pill,
interrupts the answer. A logged-out CLI is shown via $XDG_RUNTIME_DIR/dictate.auth.
The question carries the focused window, the selected text and the last dictation (if it was
plain text into the same window), so "translate this" or "fix the grammar" work; text the
model writes back is pasted over the selection, or replaces the last dictation (BackSpace
over it, then paste). The clipboard is restored afterwards and a chime plays
(DICTATE_DONE_SOUND, one of ~/.local/share/dictate/sounds, made by make_sounds.py).

State for the bar ($XDG_RUNTIME_DIR/dictate.state):
  loading | idle | listening | locked | transcribing | awaiting | thinking | speaking |
  unloaded | offline

Runs with the venv in ~/.local/share/dictate/.venv (see dictate.sh).
Env: DICTATE_ENGINE (auto | whisper | parakeet), DICTATE_MODEL (Whisper model, default
     large-v3-turbo), DICTATE_PARAKEET (onnx-asr model, default nemo-parakeet-tdt-0.6b-v2;
     ...-v3 understands 25 European languages), DICTATE_IDLE_UNLOAD (seconds),
     DICTATE_LANG (Whisper only; default: auto), DICTATE_DRY=1 (log the text instead of typing it).
"""
import array
import fcntl
import gc
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time

RUN = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/dictate-{os.getuid()}")
SOCK = os.path.join(RUN, "dictate.sock")
RECFLAG = os.path.join(RUN, "dictate.rec")  # managed by dictate.sh: exists while the key is held
STATE = os.path.join(RUN, "dictate.state")
PREVIEW = os.path.join(RUN, "dictate.preview")
TARGET = os.path.join(RUN, "dictate.target")  # front | back | "" (wherever the cursor is)
AUTH = os.path.join(RUN, "dictate.auth")  # "" or a "logged out, run ..." note for the bar
NOTES = os.path.join(RUN, "dictate.notes")  # notes recorder state for the bar (JSON)
LIVE = os.path.join(RUN, "dictate.notes-live.json")  # live bullets for their window
LIVE_OPEN = os.path.join(RUN, "dictate.notes-live.open")  # exists while the window is open
LIVE_EVERY = 60  # seconds between live bullet updates
NOTES_LOCK = threading.Lock()  # dictate.notes is written from several threads
NOTES_FOR = 600  # seconds after a notes recording that questions can be about the notes
PENDING = os.path.join(RUN, "dictate.pending")  # "" or "To Anna (Slack): … · say send" for the bar
MODE = os.path.join(RUN, "dictate.mode")  # type | ask (what the current recording is for)
ENGINE = os.environ.get("DICTATE_ENGINE", "auto")  # auto | whisper | parakeet
MODEL = os.environ.get("DICTATE_MODEL", "large-v3-turbo")  # Whisper model
PARAKEET = os.environ.get("DICTATE_PARAKEET", "nemo-parakeet-tdt-0.6b-v2")
IDLE_UNLOAD = os.environ.get("DICTATE_IDLE_UNLOAD")  # seconds; default 600 on the CPU, never on a GPU
LANG = os.environ.get("DICTATE_LANG") or None
RATE = 16000
DONE_SOUND = os.path.expanduser("~/.local/share/dictate/sounds/"
                                + os.environ.get("DICTATE_DONE_SOUND", "4-glass") + ".wav")
DOUBLE_TAP = 0.5  # a short tap followed by a press within this many seconds locks
TAP_MAX = 0.35  # a press shorter than this counts as a tap
ENTER_GRACE = 2.0  # keep listening this long after typing, for a late "enter"
ENTER_ONLY_RE = re.compile(r"\W*enter\W*", re.I)
PREVIEW_EVERY = 0.3  # minimum pause between preview passes; at least as long as the last pass,
                     # so a slow CPU stays at most half busy while it grows with the recording
# while a message waits: short replies that mean "send" (incl. how speech recognition mishears it)
CONFIRM_RE = re.compile(r"\W*(send|send it|send that|sent|yes|yes send|yes send it|yeah|yep|yup|sure|"
                        r"ok|okay|ok send|okay send|go|go ahead|do it|please|yes please|ja|senden|"
                        r"abschicken|sam|then|sand|zen|cent|scent|sense|sen|and send)\W*", re.I)
SEND_RE = re.compile(r"\W*(send|send it|send that|sent|send now|send it now)\W*", re.I)  # "send" alone
LAPSED_FOR = 300  # seconds a "send" for an expired message is still recognised
WATCH_EVERY = 60  # seconds between checks of watched JUPITER jobs
RESEND_FOR = 120  # ... and within this, it still sends that message
CANCEL_RE = re.compile(r"\W*(cancel|no|nope|don'?t send|don'?t|stop|nein|abbrechen|never mind|forget it)\W*", re.I)
ENTER_RE = re.compile(r"(?:^|[\s,;:]+)enter[\s.!?,;:]*$", re.IGNORECASE)


def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text + "\n")
    os.replace(tmp, path)


def set_state(state):
    write_atomic(STATE, state)


def session_action(session, draft):
    """"send" or "draft". A session waiting for approval shows a permission menu, where Return
    would pick "Yes": never press Return there, only paste (the user sends it themselves)."""
    return "draft" if draft or session.get("state") == "waiting" else "send"


def same_window(expected, active):
    """Is the focused window (address `active`) the one the user was in (`expected`)?
    No expectation: any focused window. Addresses compare with or without 0x."""
    norm = lambda a: (a or "").lower().removeprefix("0x")
    if not expected:
        return bool(active)
    return norm(expected) == norm(active)


def parse_command(raw):
    """Socket message -> (command, argument). The argument (e.g. a typed question) is everything
    after the first newline, kept as is."""
    cmd, _, arg = raw.decode("utf-8", "replace").partition("\n")
    return cmd.strip(), arg


def send(cmd, arg=""):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(SOCK)
    except OSError:
        print("dictate daemon not running (start: dictate.sh daemon)", file=sys.stderr)
        set_state("offline")
        return
    s.sendall((cmd + ("\n" + arg if arg else "")).encode())
    s.close()


# ---- key state (read straight from the keyboards; the user is in the `input` group) ----
MOD_KEYS = (29, 97, 42, 54, 56, 100, 125, 126)  # ctrl, shift, alt, super (left/right)
KEY_D = 32  # physical D key (same position on QWERTY and QWERTZ)
EVIOCGKEY = (2 << 30) | (96 << 16) | (ord("E") << 8) | 0x18  # 96 bytes = 768 key bits


_kbd = {"fds": [], "at": 0.0}


def _keyboards():
    """Open fds of keyboard devices only (opening every input device takes ~300 ms).
    Re-scanned every 10 s so a hot-plugged keyboard is picked up."""
    if time.time() - _kbd["at"] < 10 and _kbd["fds"]:
        return _kbd["fds"]
    for fd in _kbd["fds"]:
        os.close(fd)
    fds = []
    try:
        blocks = open("/proc/bus/input/devices").read().split("\n\n")
    except OSError:
        blocks = []
    for b in blocks:
        handlers = next((l for l in b.splitlines() if l.startswith("H: Handlers=")), "")
        ev = next((l for l in b.splitlines() if l.startswith("B: EV=")), "B: EV=0")
        if " kbd " not in handlers + " " or not int(ev[6:], 16) & 0x2:
            continue
        for h in handlers[12:].split():
            if h.startswith("event"):
                try:
                    fds.append(os.open(f"/dev/input/{h}", os.O_RDONLY | os.O_NONBLOCK))
                except OSError:
                    pass
    _kbd.update(fds=fds, at=time.time())
    return fds


def keys_down(keys):
    for fd in _keyboards():
        try:
            buf = array.array("B", bytes(96))
            fcntl.ioctl(fd, EVIOCGKEY, buf, True)
            if any(buf[k // 8] & (1 << (k % 8)) for k in keys):
                return True
        except OSError:
            _kbd["at"] = 0  # device gone: rescan next time
    return False


def wait_modifiers_released(timeout=3.0):
    end = time.time() + timeout
    while keys_down(MOD_KEYS) and time.time() < end:
        time.sleep(0.02)


JUMP_RE = re.compile(
    r"(?:^|(?<=[\s,.;:!?]))(?:go|jump|move)\s+to\s+(?:the\s+)?"
    r"(start|beginning|front|top|back|end|bottom)\b(?![\s,]*of\b)[\s.,!?;:]*",  # not "end of the list"
    re.IGNORECASE,
)
JUMP_KEY = {"start": "Home", "beginning": "Home", "front": "Home", "top": "Home",
            "back": "End", "end": "End", "bottom": "End"}


def plan(text):
    """Turn a transcript into typing actions.

    'go to (the) start/beginning/front/top' -> Ctrl+Home, 'go to (the) back/end/bottom' -> Ctrl+End,
    a trailing 'enter' -> Return. Returns (actions, preview) with actions like
    ("text", "Hello ") / ("jump", "Home") / ("enter", None).
    """
    text, enter = split_enter(text)
    actions, preview, pos = [], [], 0
    for m in list(JUMP_RE.finditer(text)) + [None]:
        chunk = text[pos : m.start() if m else len(text)].strip()
        if chunk:
            actions.append(["text", chunk])
            preview.append(chunk)
        if m:
            key = JUMP_KEY[m.group(1).lower()]
            actions.append(["jump", key])
            preview.append("⇤" if key == "Home" else "⇥")
            pos = m.end()
    for i, a in enumerate(actions):  # trailing space, except right before the final Return
        if a[0] == "text" and not (enter and i == len(actions) - 1):
            a[1] += " "
    if enter:
        actions.append(["enter", None])
        preview.append("⏎")
    return [tuple(a) for a in actions], " ".join(preview)


def target_after(actions, position):
    """front/back after the last jump in actions (or the unchanged position)."""
    for kind, arg in reversed(actions):
        if kind == "jump":
            return "front" if arg == "Home" else "back"
    return position


def active_window():
    try:
        out = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True, timeout=1)
        return json.loads(out.stdout).get("address")
    except Exception:
        return None


def split_enter(text):
    """'Hello there, enter.' -> ('Hello there', True)"""
    m = ENTER_RE.search(text)
    if not m:
        return text, False
    return text[: m.start()].rstrip(" ,;:"), True


class Recording:
    """One pw-cat capture; audio accumulates in self.chunks."""

    def __init__(self):
        self.chunks = []
        self.lock = threading.Lock()
        self.proc = subprocess.Popen(
            ["pw-cat", "--record", "--raw", "--rate", str(RATE), "--channels", "1",
             "--format", "s16", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        while buf := self.proc.stdout.read(3200):  # 0.1 s
            with self.lock:
                self.chunks.append(buf)

    def audio(self, np):
        with self.lock:
            raw = b"".join(self.chunks)
        raw = raw[: len(raw) // 2 * 2]
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    def finish(self):
        self.proc.send_signal(signal.SIGINT)
        try:
            self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.reader.join(timeout=1)


# ---- speech-to-text engines: engine(audio, final) -> (text, language or None) ----
def cuda_available():
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


class WhisperEngine:
    def __init__(self, cuda):
        from faster_whisper import WhisperModel
        self.cpu = not cuda
        self.name = f"whisper {MODEL} ({'cuda' if cuda else 'cpu'})"
        self.model = (WhisperModel(MODEL, device="cuda", compute_type="float16") if cuda
                      else WhisperModel(MODEL, device="cpu", compute_type="int8"))

    def __call__(self, audio, final):
        segments, info = self.model.transcribe(
            audio, language=LANG, vad_filter=True, condition_on_previous_text=False,
            beam_size=5 if final else 1, without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip(), info.language


class ParakeetEngine:
    cpu = True

    def __init__(self):
        import onnx_asr
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.enable_cpu_mem_arena = False  # the arena keeps ~0.7 GB extra resident
        so.enable_mem_pattern = False
        so.intra_op_num_threads = min(4, os.cpu_count() or 4)  # P-cores; more threads don't help
        self.name = f"{PARAKEET} (cpu)"
        self.model = onnx_asr.load_model(PARAKEET, quantization="int8", sess_options=so)

    def __call__(self, audio, final):
        # no language detection; v2 is English only (v3: say the language via DICTATE_LANG)
        return self.model.recognize(audio, sample_rate=RATE).strip(), LANG or "en"


def make_engine():
    engine = ENGINE
    if engine == "auto":
        engine = "whisper" if cuda_available() else "parakeet"
    if engine == "whisper":
        try:
            return WhisperEngine(cuda_available())
        except Exception as e:  # e.g. broken CUDA libraries
            print(f"whisper failed ({e}), using parakeet", file=sys.stderr, flush=True)
    return ParakeetEngine()


class Dictation:
    def __init__(self, np):
        self.np = np
        self.model = None
        self.ready = threading.Event()  # model loaded
        self.loading = False
        self.gpu = threading.Lock()  # one transcription (or unload) at a time
        self.cmd = threading.Lock()  # start/stop/load/unload are atomic
        self.typing = threading.Lock()  # never run two wtype at once
        self.discarded = 0  # bumped by a pill click while dictating (discard)
        self.rec = None
        self.locked = False  # hands-free recording: key release is ignored, next press ends it
        self.last_tap = 0.0  # when the last short tap ended (double-tap detection)
        self.busy = 0  # final passes in flight
        self.position = ""  # where the cursor was left: front | back | "" (unknown)
        self.window = None  # window the position belongs to
        self.last_lang = "en"  # language detected in the last transcription
        self.last_used = time.time()  # for unloading an idle CPU model
        self.last_typed = ""  # last dictation, if it was plain text (for "rewrite that" edits)
        self.typed_window, self.typed_at = None, 0.0
        from ask import Asker, SelectionWatch
        from history import History
        self.history = History()
        self.selection = SelectionWatch()
        self.notes = self.notes_ctx = None  # a running notes recording / the last one's files
        self.asker = Asker(np, on_state=self.asker_state_changed,
                           on_text=lambda t: write_atomic(PREVIEW, t),
                           on_auth=lambda note: write_atomic(AUTH, note),
                           get_context=self.context, on_write=self.write_text, history=self.history,
                           on_session=self.send_to_session, on_chat=self.chat_message, on_send=self.confirm_pending,
                           on_watch=self.watch_job)
        from chat import Pending
        self.pending = Pending()
        write_atomic(PENDING, "")
        # the voice (~0.2 GB, 0.5 s) is loaded on the first Ctrl+Shift+D, while the question is spoken

    def idle_state(self):
        if self.rec:
            return "locked" if self.locked else "listening"
        if self.busy:
            return "transcribing"
        if self.asker.state:
            return self.asker.state
        if self.loading:
            return "loading"
        return "idle" if self.model else "unloaded"

    # ---- model ----
    def load(self):
        with self.cmd:
            if self.model or self.loading:
                return
            self.loading = True
        if not self.rec:
            set_state("loading")
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        t0 = time.time()
        try:
            model = make_engine()
            model(self.np.zeros(RATE, dtype=self.np.float32), False)  # warm-up
        except Exception as e:
            print(f"model failed to load: {e}", file=sys.stderr, flush=True)
            with self.cmd:
                self.loading = False
            set_state(self.idle_state())
            return
        with self.cmd:
            self.model, self.loading = model, False
            self.last_used = time.time()
            self.ready.set()
        print(f"model loaded: {model.name} in {time.time() - t0:.1f}s", file=sys.stderr, flush=True)
        set_state(self.idle_state())

    def idle_unloader(self):
        """Free the RAM of a CPU model nobody has used for a while (GPU models stay loaded)."""
        while True:
            time.sleep(30)
            model = self.model
            limit = float(IDLE_UNLOAD) if IDLE_UNLOAD else (600 if model and model.cpu else 0)
            if model and limit > 0 and time.time() - self.last_used > limit and not self.asker.state:
                print("idle: unloading the model", file=sys.stderr, flush=True)
                self.unload()

    def unload(self):
        with self.cmd:
            if not self.model or self.rec or self.busy or getattr(self, "notes", None):
                return
            with self.gpu:
                self.ready.clear()
                self.model = None
        gc.collect()
        try:  # hand the freed model memory back to the system (glibc keeps it otherwise)
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass
        print("model unloaded", file=sys.stderr, flush=True)
        set_state(self.idle_state())

    def toggle_model(self):
        if self.asker.cancel():  # a click while answering just stops the answer
            write_atomic(PREVIEW, "")
            self.asker_state_changed()  # (also unmutes the notes recording)
            return
        self.unload() if self.model else self.load()

    # ---- the user's voice, for "Me" in notes (speakers.py) ----
    def get_segmenter(self):
        """The VAD + voice-embedding models, or None if they aren't installed."""
        if getattr(self, "segmenter", None) is None:
            try:
                import speakers
                self.segmenter = speakers.Segmenter()
            except Exception as e:
                print(f"speakers: {e}", file=sys.stderr, flush=True)
                self.segmenter = False
        return self.segmenter or None

    def learn_voice(self, audio):
        """A Ctrl+D dictation is always the user: add its voice to the profile."""
        seg = self.get_segmenter()
        if not seg:
            return
        emb = seg.embed(audio)
        if emb is not None:
            if getattr(self, "voice", None) is None:
                import speakers
                self.voice = speakers.VoiceProfile()
            self.voice.add(emb)

    def discard(self):
        """Pill click while dictating: stop recording and throw it away (nothing is typed or
        asked); a transcription already running is dropped as well."""
        with self.cmd:
            rec, self.rec = self.rec, None
            self.locked = False
            self.sync_notes_mutes()  # (hands-free: no key release follows to unmute)
            self.discarded = getattr(self, "discarded", 0) + 1
        if rec:
            rec.finish()
        print("discarded the recording", file=sys.stderr, flush=True)
        write_atomic(PREVIEW, "")
        write_atomic(TARGET, "")
        set_state(self.idle_state())

    def transcribe(self, audio, final):
        if not self.ready.wait(timeout=120):
            raise RuntimeError("model did not load")
        with self.gpu:
            text, lang = self.model(audio, final)
            self.last_lang = lang or self.last_lang
            self.last_used = time.time()
            return text

    # ---- recording ----
    def start(self, mode="type"):
        now = time.time()
        self.asker.cancel()  # any press interrupts a spoken answer
        with self.cmd:
            if self.rec and self.locked:  # press while hands-free: end it
                threading.Thread(target=self.stop, kwargs={"force": True}, daemon=True).start()
                return
            if self.rec:
                return
            if not os.path.exists(RECFLAG):  # stop overtook this start: it was a quick tap
                self.last_tap = now
                return
            locked = self.locked = now - self.last_tap < DOUBLE_TAP
            self.last_tap = 0.0
            rec = self.rec = Recording()
            self.sync_notes_mutes()  # notes: the mic side doesn't take this dictation
            rec.t0, rec.mode = now, mode
            self.last_used = now
        write_atomic(PREVIEW, "")
        write_atomic(TARGET, "")  # a new dictation always goes to the back; no chip until a jump
        write_atomic(MODE, mode)
        if mode == "ask":
            self.asker.warm()
        set_state("locked" if locked else "listening")
        print(f"start {mode}" + (" (locked)" if locked else ""), file=sys.stderr, flush=True)
        if not self.model:
            self.load()  # record right away, the model catches up
        threading.Thread(target=self._preview_loop, args=(rec,), daemon=True).start()
        if not locked:  # hands-free ignores the key until the next press
            threading.Thread(target=self._watch_key, args=(rec,), daemon=True).start()

    def _watch_key(self, rec):
        """Stop when the physical D key is let go, whatever happened to Ctrl."""
        seen, up, t0 = False, 0, time.time()
        while self.rec is rec:
            if keys_down((KEY_D,)):
                seen, up = True, 0
            else:
                up += 1
            if (seen and up >= 2) or (not seen and time.time() - t0 > 0.5):
                if os.path.exists(RECFLAG):
                    os.remove(RECFLAG)
                self.stop()
                return
            time.sleep(0.025)

    def _preview_loop(self, rec):
        last, took = "", 0.0
        while self.rec is rec:
            time.sleep(max(PREVIEW_EVERY, took))
            audio = rec.audio(self.np)
            if len(audio) < RATE * 0.6 or not self.ready.is_set():
                continue
            t0 = time.time()
            try:
                text = self.transcribe(audio, final=False)
            except Exception as e:
                print(f"preview: {e}", file=sys.stderr, flush=True)
                continue
            took = time.time() - t0
            if self.rec is rec and text != last:
                if rec.mode == "ask":
                    write_atomic(PREVIEW, text)
                else:
                    actions, preview = plan(text)
                    write_atomic(TARGET, target_after(actions, ""))
                    write_atomic(PREVIEW, preview)
                last = text

    def stop(self, force=False):
        with self.cmd:  # claim the recording, so a second stop is a no-op
            if self.locked and not force:  # hands-free: key releases don't stop it
                return
            rec, self.rec = self.rec, None
            self.sync_notes_mutes()
            if not rec:
                return
            tap = not force and time.time() - rec.t0 < TAP_MAX
            if tap:  # maybe the first half of a double-tap
                self.last_tap = time.time()
            self.locked = False
            self.busy += 1
            gen = getattr(self, "discarded", 0)  # a pill click meanwhile throws this away
        time.sleep(0.15)  # keep the tail of the last word
        ask = rec.mode == "ask"
        tail = None if tap or ask else Recording()  # keeps listening for a late "enter"
        rec.finish()
        print(f"stopped after {len(rec.audio(self.np)) / RATE:.1f}s", file=sys.stderr, flush=True)
        set_state("transcribing")
        try:
            audio = rec.audio(self.np)
            if ask and not tap and len(audio) >= RATE * 0.3:
                question = self.transcribe(audio, final=True)
                if getattr(self, "discarded", 0) != gen:
                    question = ""
                if question and self.answer_pending(question, "voice"):
                    question = ""
                if question:
                    lang = self.last_lang
                    with self.cmd:
                        self.busy -= 1  # done with the GPU; the answer has its own state
                        ask = "asked"
                    self.ask_about(question, lang, "voice", False)
            elif not tap and not ask and len(audio) >= RATE * 0.3:  # a tap is a key gesture
                actions, preview = plan(self.transcribe(audio, final=True))
                if getattr(self, "discarded", 0) != gen:
                    actions = []
                if actions:  # learn the user's voice on the side (notes: "Me")
                    threading.Thread(target=self.learn_voice, args=(audio,), daemon=True).start()
                if actions:
                    write_atomic(TARGET, target_after(actions, ""))
                    write_atomic(PREVIEW, preview)
                    # the last dictation left the cursor at the front: go back to the end first
                    if (self.position == "front" and actions[0][0] != "jump"
                            and active_window() == self.window):
                        actions = [("jump", "End")] + actions
                    dry = os.environ.get("DICTATE_DRY")  # debugging: log instead of typing
                    if dry:
                        print(f"[dry] would do {actions}", file=sys.stderr, flush=True)
                    else:
                        with self.typing:
                            wait_modifiers_released()
                            for kind, arg in actions:
                                if kind == "text":
                                    subprocess.run(["wtype", "-s", "30", "--", arg])
                                elif kind == "jump":  # Ctrl+Home / Ctrl+End
                                    subprocess.run(["wtype", "-M", "ctrl", "-k", arg, "-m", "ctrl"])
                                elif kind == "enter":
                                    subprocess.run(["wtype", "-k", "Return"])
                            self.position = target_after(actions, "")
                            self.window = active_window()
                            said = " ".join(arg.strip() for kind, arg in actions if kind == "text").strip()
                            if said:
                                w = window_info()
                                self.history.add("dictation", "voice",
                                                 f"{w.get('class', '')} — {w.get('title', '')}" if w else "", said)
                            plain = actions[1:] if actions[0] == ("jump", "End") else actions
                            if all(kind == "text" for kind, _ in plain):
                                self.last_typed = "".join(arg for _, arg in plain)
                                self.typed_window, self.typed_at = self.window, time.time()
                            else:  # jumped around or pressed Return: no safe way to edit it
                                self.last_typed = ""
                    if tail and actions[-1][0] != "enter":
                        self._late_enter(tail, dry)
        except Exception as e:
            print(e, file=sys.stderr, flush=True)
        finally:
            if tail:
                tail.finish()
            with self.cmd:
                if ask != "asked":
                    self.busy -= 1
            if not self.rec:  # a new recording may already be running
                write_atomic(PREVIEW, "")
                set_state(self.idle_state())

    # ---- ask mode: desktop context and writing back ----
    def context(self):
        w = window_info()
        ctx = {"window": f"{w.get('class', '?')} — {w.get('title', '')}" if w else "",
               "selection": self.selection.read(), "selection_at": self.selection.changed or None}
        if self.last_typed and w.get("address") == self.typed_window:
            ctx.update(dictation=self.last_typed, dictation_at=self.typed_at)
        return ctx

    def send_to_session(self, name, text, draft=False, source="voice"):
        """Paste a message into a running Claude Code session and send it (Return), then go back to
        the window that had focus. Only to live sessions from the status files (sessions.py)."""
        import sessions
        s = sessions.find(name, sessions.live())
        if not s:
            print(f"session: refused, no single live session matches {name!r}", file=sys.stderr, flush=True)
            return False
        waiting = s.get("state") == "waiting" and not draft
        draft = session_action(s, draft) == "draft"
        focus = lambda addr: subprocess.run(
            ["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{addr}" }})'], capture_output=True, timeout=2)
        with self.typing:
            wait_modifiers_released()
            before = window_info().get("address")
            focus(s["window"])
            time.sleep(0.25)
            w = window_info()
            if w.get("address") != s["window"]:
                print(f"session: could not focus {s['name']}", file=sys.stderr, flush=True)
                return False
            paste(text, w.get("class"))
            if not draft:
                time.sleep(0.15)
                subprocess.run(["wtype", "-k", "Return"])
            time.sleep(0.1)
            if before and before != s["window"] and not draft:  # a draft stays in view for checking
                focus(before)
        print(f"session: {'pasted into' if draft else 'sent to'} {s['name']}: {text!r}", file=sys.stderr, flush=True)
        note = ("  (not sent: the session is waiting for your approval; pasted for you to send)" if waiting
                else "  (draft, not sent)" if draft else "")
        self.history.add("session", source, s["name"] + (f" — {s['title']}" if s["title"] else ""), text + note)
        if os.path.exists(DONE_SOUND):
            subprocess.Popen(["pw-play", DONE_SOUND], stderr=subprocess.DEVNULL)
        return True

    # ---- chat messages (Slack / Discord), see chat.py ----
    def chat_message(self, app, to, text, confirm, source, files=""):
        """From the assistant's <chat> tag: send now if simple, else wait for "send"."""
        from chat import needs_confirm, CONFIRM_FOR
        label = {"slack": "Slack", "discord": "Discord"}.get(app, app or "?")
        hist = self.history.add("chat", source, f"{label} · {to}", text, answer="…", done=False)
        target, unique, note, attached = None, True, "", []
        if not to.strip():
            return self._chat_done(hist, "not sent: no recipient")
        if files:
            if app != "slack":
                return self._chat_done(hist, "not sent: attachments only work on Slack")
            import attachments
            try:
                attached = attachments.resolve(files)
            except (ValueError, OSError) as e:
                return self._chat_done(hist, f"not sent: {e}")
            desc = attachments.describe(attached)
            note = f" [📎 {desc}]"
            unique = False  # files always wait for "send", with their names shown
            self.history.update(hist, text=(text + "\n" if text else "") + "📎 " + desc, force=True)
        try:
            if app == "discord":
                import discord_typer
                unique = False  # Discord can't be asked who "Max" is: always confirm
                dropped = discord_typer.split_typable(text, discord_typer.active_keymap())[1]
                if dropped:  # emoji etc.: typed without them
                    note = f" ({''.join(dict.fromkeys(dropped))} left out: can't be typed)"
            elif app == "slack":
                import slack_client
                hits = slack_client.resolve(to)
                if len(hits) != 1:
                    return self._chat_done(hist, f"not sent: no single Slack person or channel matches “{to}”")
                target = hits[0]
                to = target["name"]
            elif app != "discord":
                return self._chat_done(hist, f"not sent: unknown chat app “{app}”")
        except Exception as e:
            return self._chat_done(hist, f"failed: {e}")
        if needs_confirm(text, confirm, unique):
            old = self.pending.set(app, to, text, hist, target, files=[p for p, _ in attached])
            if old:  # only one message waits at a time: the newer one replaces it
                self._chat_done(old["hist_id"], "cancelled (replaced)")
            self.history.update(hist, answer="waiting for send", done=False, force=True)
            write_atomic(PENDING, f"To {to} ({label}): {text}{note}")
            print(f"chat: waiting for send ({label} → {to})", file=sys.stderr, flush=True)
            timer = threading.Timer(CONFIRM_FOR + 1, self._expire_pending, args=(hist,))
            timer.daemon = True
            timer.start()
        else:
            self._chat_send({"app": app, "to": to, "text": text, "hist_id": hist, "target": target})

    def _chat_done(self, hist, answer):
        print(f"chat: {answer}", file=sys.stderr, flush=True)
        self.history.update(hist, answer=answer, done=True)
        return False

    def _chat_send(self, item):
        try:
            if item["app"] == "slack":
                import slack_client
                if item.get("files"):
                    slack_client.send_files(item["target"], item["text"], item["files"])
                else:
                    slack_client.send(item["target"], item["text"])
                result = "sent"
            else:
                import discord_typer
                with self.typing:  # no dictation typing into Discord while it has focus
                    result = discord_typer.send(item["to"], item["text"])
        except Exception as e:
            result = f"failed: {e}"
        self._chat_done(item["hist_id"], result)
        ok = result.startswith("sent")
        if ok and os.path.exists(DONE_SOUND):
            subprocess.Popen(["pw-play", DONE_SOUND], stderr=subprocess.DEVNULL)
        return ok

    def _expire_pending(self, hist):
        mine = self.pending.take(hist_id=hist)
        entry = next((e for e in self.history.entries() if e.get("id") == hist), None)
        if entry and entry["answer"] == "waiting for send":
            self._chat_done(hist, "not sent (no confirmation within a minute)")
            self.lapsed = (time.time(), mine)  # a late "send" is answered here, never by the model
        if mine or not self.pending.peek():
            write_atomic(PENDING, "")

    def _note(self, source, said, answer):
        print(f"chat: {answer}", file=sys.stderr, flush=True)
        self.history.add("ask", source, "", said, answer=answer)

    def _start_send(self, item):
        write_atomic(PENDING, "")
        threading.Thread(target=self._chat_send, args=(item,), daemon=True).start()

    def answer_pending(self, said, source, hist_id=None):
        """Replies to a waiting message, handled here. True if `said` was dealt with.
        Short "send"/"yes"/... sends it, "cancel"/"no" drops it, other one- or two-word replies
        keep it waiting. Longer replies go to the model with the message (ask_about), which can
        confirm it. hist_id: a Send / Cancel button, which acts only on its own message."""
        said = said.strip()
        p = self.pending.peek()
        if not p:
            if hist_id is not None:
                return True
            if SEND_RE.fullmatch(said):  # never answered by the model, which might claim "Sent."
                t, item = getattr(self, "lapsed", None) or (0, None)
                self.lapsed = None
                if item and time.time() - t < RESEND_FOR:
                    print("chat: \"send\" shortly after expiry: sending", file=sys.stderr, flush=True)
                    self._start_send(item)
                elif time.time() - t < LAPSED_FOR:
                    self._note(source, said, "That message had expired and was not sent. Ask again to send it.")
                else:
                    self._note(source, said, "No message is waiting to be sent.")
                return True
            return False
        if hist_id is not None and p["hist_id"] != hist_id:
            return True  # a button of an older message: that one is already closed
        if CONFIRM_RE.fullmatch(said):
            item = self.pending.take(hist_id=p["hist_id"])
            if item:
                self._start_send(item)
            return True
        if CANCEL_RE.fullmatch(said):
            if self.pending.take(hist_id=p["hist_id"]):
                write_atomic(PENDING, "")
                self._chat_done(p["hist_id"], "cancelled")
            return True
        if len(said.split()) <= 2:  # "hmm", a misheard word: keep waiting
            self._note(source, said, "Say “send” to send the message, or “cancel”.")
            return True
        return False

    # ---- notes (Ctrl+Alt+D): notes_session.py records, notes_files.py names and polishes ----
    def asker_state_changed(self):
        set_state(self.idle_state())
        self.sync_notes_mutes()

    def sync_notes_mutes(self):
        """Own sounds stay out of the notes: the mic side while dictating / asking, the computer
        side while the assistant speaks."""
        ns = getattr(self, "notes", None)
        if ns:
            speaking = getattr(getattr(self, "asker", None), "state", "") == "speaking"
            ns.mute_mic(self.rec is not None or speaking)  # laptop speakers reach the mic too
            ns.mute_monitor(speaking)

    def write_notes_state(self, recording=False, **popup):
        """dictate.notes for the bar: {"recording": {"started"} | None, "popup": {state, title, …}}.
        recording=False / no popup keys: that part stays as it is (a new recording and the previous
        one's popup are independent)."""
        with NOTES_LOCK:
            st = getattr(self, "_notes_st", None) or {"recording": None, "popup": {"state": ""}}
            if recording is not False:
                st["recording"] = recording
            if popup:
                st["popup"] = popup
            self._notes_st = st
            write_atomic(NOTES, json.dumps(st))

    def make_notes(self):
        import notes_audio, notes_session, speakers
        if not self.model:
            threading.Thread(target=self.load, daemon=True).start()
        voice = getattr(self, "voice", None) or speakers.VoiceProfile()
        self.voice = voice
        return notes_session.NotesSession(
            time.time(), lambda a: self.transcribe(a, final=True), self.get_segmenter(), voice.vector(),
            lambda name, source, on_chunk: notes_audio.StreamRecorder(name, source, on_chunk),
            audio=notes_audio.ffmpeg_writer)

    def polish_notes(self, raw, bullets, duration):
        import notes_files
        from claude_run import run_claude
        return notes_files.polish(raw, run_claude, live_bullets=bullets, duration_s=duration)

    def toggle_notes(self):
        """Ctrl+Alt+D: start a notes recording, or stop the running one."""
        with self.cmd:
            starting = self.notes is None
            if starting:
                ns = self.notes = self.make_notes()
        if not starting:
            return self.stop_notes()
        try:
            ns.start()
        except Exception as e:  # e.g. pw-cat missing: no half-started recording left behind
            print(f"notes: start failed: {e!r}", file=sys.stderr, flush=True)
            with self.cmd:
                if self.notes is ns:
                    self.notes = None
            try:
                ns.stop()
            except Exception:
                pass
            self.write_notes_state(recording=None, state="done", title="", path="", raw="", minutes=0,
                                   error=f"Couldn't start recording: {e}")
            return
        self.sync_notes_mutes()
        self.write_notes_state(recording={"started": ns.started})
        print("notes: recording", file=sys.stderr, flush=True)
        self.start_live_notes(ns)

    def stop_notes(self):
        """Stops the running recording (no-op if none); finishing happens in the background."""
        with self.cmd:
            ns, self.notes = self.notes, None
        if ns is None:
            return
        if os.path.exists(LIVE_OPEN):  # its live window closes now, not after finishing
            os.remove(LIVE_OPEN)
        self.write_notes_state(recording=None, state="polishing")
        print("notes: stopped, finishing", file=sys.stderr, flush=True)
        threading.Thread(target=self._finish_notes, args=(ns,), daemon=True).start()

    def close_notes_popup(self):
        """Done / Esc in the notes popup: it closes, and questions are no longer about the notes."""
        self.notes_ctx = None
        self.write_notes_state(state="")

    def _finish_notes(self, ns):
        try:
            self._finish_notes_inner(ns)
        except Exception as e:  # always leave a final state, never a stuck "polishing"
            print(f"notes: finishing failed: {e!r}", file=sys.stderr, flush=True)
            self.write_notes_state(state="done", title="", path="", raw="", minutes=0,
                                   error=f"Finishing the notes failed: {e}")

    def _finish_notes_inner(self, ns):
        raw = ns.stop()
        duration = time.time() - ns.started
        minutes = max(1, round(duration / 60))
        if not ns.lines:  # nothing was said: no note (and no recording of silence) in the vault
            import notes_files
            for path in (raw, notes_files.audio_path(raw)):
                try:
                    os.remove(path)
                except OSError:
                    pass
            self.write_notes_state(state="done", title="", path="", raw="", minutes=minutes,
                                   error="Nothing was transcribed, so no notes were saved.")
            print("notes: nothing transcribed", file=sys.stderr, flush=True)
            return
        try:
            polished, raw = self.polish_notes(raw, ns.bullets(), duration)
        except Exception as e:
            print(f"notes: polish: {e!r}", file=sys.stderr, flush=True)
            polished = None
        path = polished or raw
        title = os.path.splitext(os.path.basename(path))[0][17:] or "Notes"
        if not polished:
            title = "Notes (raw transcript only)"
        self.notes_ctx = {"path": path, "raw": raw, "t": time.time()}
        self.history.add("notes", "voice", f"Notes · {minutes} min", title, answer=path)
        self.write_notes_state(state="done", title=title, path=path, raw=raw, minutes=minutes,
                               error="" if polished else "Couldn't tidy the notes; the raw transcript is saved.")
        print(f"notes: saved {path}", file=sys.stderr, flush=True)
        if os.path.exists(DONE_SOUND):
            subprocess.Popen(["pw-play", DONE_SOUND], stderr=subprocess.DEVNULL)

    def make_live(self):
        import notes_live
        from claude_run import run_claude
        return notes_live.LiveBullets(LIVE, run_claude)

    def start_live_notes(self, ns):
        """Live bullets (notes_live.py): updated every LIVE_EVERY s, only while their window is open."""
        live = self.make_live()
        write_atomic(LIVE, json.dumps({"bullets": []}))  # a new recording starts with none
        self.live_wake = threading.Event()

        def loop():
            while self.notes is ns:
                self.live_wake.wait(LIVE_EVERY)
                self.live_wake.clear()
                if self.notes is not ns or not os.path.exists(LIVE_OPEN):
                    continue
                try:
                    live.update(ns.new_lines())
                    ns.live = live.bullets()
                except Exception as e:
                    print(f"notes: live: {e!r}", file=sys.stderr, flush=True)
        threading.Thread(target=loop, daemon=True).start()

    def toggle_live(self):
        """Pill click during a notes recording: open / close the live bullet window."""
        if os.path.exists(LIVE_OPEN):
            os.remove(LIVE_OPEN)
            return
        write_atomic(LIVE_OPEN, "1")
        if getattr(self, "live_wake", None):
            self.live_wake.set()  # bullets for what was said so far, right away

    # ---- JUPITER jobs the user asked about (read-only, job_watch.py) ----
    def watch_job(self, job_id, source="voice"):
        import job_watch
        if not getattr(self, "watcher", None):
            self.watcher = job_watch.Watcher()
        try:
            import jupiter_jobs
            jupiter_jobs.valid_job(job_id)
            name = self.job_name(job_id)
            hist = self.history.add("job", source, "Jupiter", f"Watching {name or 'your job'}",
                                    answer="watching", done=False)
            self.watcher.add(job_id, hist, name)
        except ValueError as e:
            print(f"watch: {e}", file=sys.stderr, flush=True)
            return
        print(f"watch: job {job_id}", file=sys.stderr, flush=True)
        self.start_watching()

    def start_watching(self):
        """One thread polls every WATCH_EVERY s while any job is watched (also after a restart)."""
        import job_watch
        if not getattr(self, "watcher", None):
            self.watcher = job_watch.Watcher()
        with self.cmd:
            if getattr(self, "watch_thread", None) and self.watch_thread.is_alive():
                return
            self.watch_thread = threading.Thread(target=self._watch_loop, daemon=True)
            self.watch_thread.start()

    def _watch_loop(self):
        while self.watcher.watched():
            time.sleep(WATCH_EVERY)
            for ev in self.watcher.poll():
                try:
                    self.job_event(ev)
                except Exception as e:
                    print(f"watch: {e!r}", file=sys.stderr, flush=True)

    def job_name(self, job_id):
        """The job's name (users know their jobs by name, not by number), or None."""
        try:
            import jupiter_jobs
            return (jupiter_jobs.states([job_id]).get(job_id) or {}).get("name") or None
        except Exception:
            return None

    def notify(self, title, body):
        subprocess.Popen(["notify-send", "-a", "Claude", title, body], stderr=subprocess.DEVNULL)

    def job_cause(self, ev):
        """One sentence on why a job failed, from the end of its logs (a separate Claude run)."""
        import jupiter_jobs
        from claude_run import run_claude
        tails = "\n".join(f"--- {w} ---\n{jupiter_jobs.log(ev['job'], w, lines=60)}" for w in ("err", "out"))
        return run_claude("A Slurm job ended as " + ev["state"] + ". From the end of its logs below, say in "
                          "ONE short spoken sentence why it most likely failed. No preamble.\n\n" + tails[-12000:],
                          model="haiku", timeout=120)

    def job_event(self, ev):
        import job_watch
        if ev.get("type") == "lost":
            self.notify("Jupiter", job_watch.lost_text(ev))
            return
        text = job_watch.alert_text(ev)
        if ev["state"] in job_watch.FAILED_STATES:
            try:
                text += " " + self.job_cause(ev).strip()
            except Exception as e:
                print(f"watch: cause: {e!r}", file=sys.stderr, flush=True)
        print(f"watch: {text}", file=sys.stderr, flush=True)
        if ev.get("hist_id"):
            self.history.update(ev["hist_id"], answer=text, done=True)
        self.notify("Jupiter", text)
        self.asker.say_when_idle(text)

    def confirm_pending(self, hist_id):
        """The model read the user's reply as "send it" (<send/>), for the message it was shown."""
        item = self.pending.take(hist_id=hist_id)
        if item:
            print("chat: confirmed in the reply", file=sys.stderr, flush=True)
            self._start_send(item)

    def ask_about(self, question, lang, source, silent):
        """Ask the assistant; a waiting message is shown to it, and dropped if the answer neither
        confirmed nor replaced it. Notes recorded in the last NOTES_FOR seconds are shown too."""
        p = self.pending.peek()
        n = getattr(self, "notes_ctx", None)
        ctx = n if n and time.time() - n["t"] < NOTES_FOR else None
        self.asker.ask(question, lang, source=source, silent=silent, pending=p, notes=ctx)
        if p and self.pending.take(hist_id=p["hist_id"]):
            write_atomic(PENDING, "")
            self._chat_done(p["hist_id"], "cancelled")

    def paste_text(self, arg):
        """Sidebar paste. arg = "ADDRESS\ntext": ADDRESS is the window that was active when the
        sidebar opened; if another window has focus now (that one closed), nothing is pasted."""
        expected, _, text = arg.partition("\n")
        with self.typing:
            wait_modifiers_released()
            w = window_info()
            if not same_window(expected.strip(), w.get("address")):
                print(f"paste: skipped, the window you were in ({expected}) is gone", file=sys.stderr, flush=True)
                return
            paste(text, w.get("class"))

    def write_text(self, target, text):
        """Type model output at the cursor, over the selection, or in place of the last dictation."""
        if os.environ.get("DICTATE_DRY"):
            print(f"[dry] would write ({target}) {text!r}", file=sys.stderr, flush=True)
            return
        with self.typing:
            wait_modifiers_released()
            w = window_info()
            if target == "dictation":
                if not self.last_typed or w.get("address") != self.typed_window:
                    print("write: no last dictation in this window, skipped", file=sys.stderr, flush=True)
                    return
                n = len(self.last_typed)
                subprocess.run(["wtype"] + ["-k", "BackSpace"] * n)
                if self.last_typed.endswith(" ") and not text.endswith((" ", "\n")):
                    text += " "
                self.last_typed = text
                self.typed_at = time.time()
            paste(text, w.get("class"))
        if os.path.exists(DONE_SOUND):  # instead of a spoken "Done"
            subprocess.Popen(["pw-play", DONE_SOUND], stderr=subprocess.DEVNULL)

    def _late_enter(self, tail, dry=False):
        """Listen ENTER_GRACE s more; press Return if the tail is just "enter"."""
        if not self.rec:
            set_state("awaiting")
        end = time.time() + ENTER_GRACE
        while time.time() < end:
            if self.rec:  # a new dictation started: it gets the mic and the keyboard
                return
            time.sleep(0.05)
        tail.finish()
        audio = tail.audio(self.np)
        if len(audio) < RATE * 0.3:
            return
        text = self.transcribe(audio, final=False)
        print(f"after typing: {text!r}", file=sys.stderr, flush=True)
        if ENTER_ONLY_RE.fullmatch(text) and not self.rec:
            if dry:
                print("[dry] would press Return", file=sys.stderr, flush=True)
                return
            with self.typing:
                wait_modifiers_released()
                if not self.rec:
                    subprocess.run(["wtype", "-k", "Return"])
                    self.last_typed = ""  # sent


TERMINALS = ("kitty", "foot", "alacritty", "wezterm", "ghostty", "konsole", "terminal")


def window_info():
    try:
        out = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True, text=True, timeout=1)
        return json.loads(out.stdout) or {}
    except Exception:
        return {}


def paste(text, wclass):
    """Paste text into the focused window via the clipboard, then restore the clipboard."""
    old = None  # only plain-text clipboards are restored
    try:
        types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=1).stdout
        if "text/plain" in types:
            old = subprocess.run(["wl-paste", "--no-newline", "--type", "text"],
                                 capture_output=True, timeout=1).stdout
    except (OSError, subprocess.SubprocessError):
        pass
    term = any(t in (wclass or "").lower() for t in TERMINALS)
    if term:  # a typed command must never run by itself
        text = text.rstrip("\n")
    subprocess.run(["wl-copy"], input=text.encode(), timeout=2)
    time.sleep(0.05)
    if term:
        # Ctrl+Shift+V typed by wtype never reaches the window (Ctrl+Shift combinations from the
        # virtual keyboard are dropped on the way), so Hyprland sends the shortcut to it directly
        r = subprocess.run(["hyprctl", "dispatch", 'hl.dsp.send_shortcut({ mods = "CTRL SHIFT", key = "V" })'],
                           capture_output=True, text=True, timeout=2)
        if r.stdout.strip() != "ok":
            print(f"paste: send_shortcut failed ({r.stdout.strip()}), trying wtype", file=sys.stderr, flush=True)
            subprocess.run(["wtype", "-M", "ctrl", "-M", "shift", "-k", "v", "-m", "ctrl", "-m", "shift"])
    else:
        subprocess.run(["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"])
    time.sleep(0.3)  # let the app read the clipboard before it is restored
    if old is not None:
        subprocess.run(["wl-copy"], input=old, timeout=2)


def daemon():
    set_state("loading")
    write_atomic(PREVIEW, "")
    write_atomic(TARGET, "")
    write_atomic(AUTH, "")
    write_atomic(MODE, "type")
    write_atomic(NOTES, json.dumps({"recording": None, "popup": {"state": ""}}))
    write_atomic(LIVE, json.dumps({"bullets": []}))
    if os.path.exists(LIVE_OPEN):
        os.remove(LIVE_OPEN)
    signal.signal(signal.SIGTERM, lambda *_: (set_state("offline"), sys.exit(0)))
    import numpy as np

    d = Dictation(np)
    import job_watch
    if os.path.exists(job_watch.WATCHED):  # jobs watched before a restart
        d.start_watching()
    for p in (SOCK, RECFLAG):
        if os.path.exists(p):
            os.remove(p)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o600)
    srv.listen(8)
    d.load()
    threading.Thread(target=d.idle_unloader, daemon=True).start()
    print("dictate daemon listening", file=sys.stderr, flush=True)

    while True:
        conn, _ = srv.accept()
        conn.settimeout(1)
        raw = b""
        try:
            while len(raw) < 65536 and (chunk := conn.recv(65536)):
                raw += chunk
        except OSError:
            pass
        conn.close()
        cmd, arg = parse_command(raw)
        if cmd == "start":
            d.start()
        elif cmd == "ask":
            d.start("ask")
        elif cmd == "stop":
            threading.Thread(target=d.stop, daemon=True).start()
        elif cmd == "notes":  # Ctrl+Alt+D: start / stop a notes recording
            threading.Thread(target=d.toggle_notes, daemon=True).start()
        elif cmd == "notesdo" and arg.strip():  # the notes popup: what to do with them
            d.write_notes_state(state="")  # the popup closes; the run still sees the notes
            threading.Thread(target=d.ask_about, args=(arg.strip(), "en", "typed", True), daemon=True).start()
        elif cmd == "noteslive":  # pill click while recording notes
            d.toggle_live()
        elif cmd == "notesstop":  # the live window's Stop: never starts a recording
            threading.Thread(target=d.stop_notes, daemon=True).start()
        elif cmd == "notesclose":
            d.close_notes_popup()
        elif cmd == "discard":  # pill click while dictating
            threading.Thread(target=d.discard, daemon=True).start()
        elif cmd == "model":
            threading.Thread(target=d.toggle_model, daemon=True).start()
        elif cmd == "paste" and arg:  # sidebar: paste an entry into the window focused now
            threading.Thread(target=d.paste_text, args=(arg,), daemon=True).start()
        elif cmd == "clearhistory":
            d.history.clear()
        elif cmd == "chatsend":  # sidebar Send button; arg: that message's history id
            d.answer_pending("send", "typed", hist_id=arg.strip() or None)
        elif cmd == "chatcancel":
            d.answer_pending("cancel", "typed", hist_id=arg.strip() or None)
        elif cmd == "asktext" and arg.strip() and not d.answer_pending(arg.strip(), "typed"):
            # typed in the sidebar: answered silently, as text
            threading.Thread(target=d.ask_about, args=(arg.strip(), "en", "typed", True),
                             daemon=True).start()
        elif cmd in ("load", "unload"):
            threading.Thread(target=getattr(d, cmd), daemon=True).start()


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "daemon":
        daemon()
    elif cmd == "paste":  # paste ADDRESS TEXT -> "ADDRESS\nTEXT"
        send(cmd, (sys.argv[2] if len(sys.argv) > 2 else "") + "\n" + " ".join(sys.argv[3:]))
    else:
        send(cmd, " ".join(sys.argv[2:]))
