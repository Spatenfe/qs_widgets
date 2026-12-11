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
TIMERS_STATE = os.path.join(RUN, "dictate.timers")  # {"next": {"label", "at"} | null} for the bar
TIMER_EVERY = 30  # the timer thread looks at the store at least this often
REMIND_LATE = 60  # a reminder later than this says when it was due
ACTION_LATE = 30 * 60  # a timed action later than this never runs
JOB_NOTICE = 30 * 60  # a job-triggered action runs only if the job's end is noticed within this
TIP = os.path.join(RUN, "dictate.tip")  # {"text", "t"} while a tip is shown in the pill, else empty
TIP_EVERY = 60  # the tip thread looks this often (10 s with DICTATE_TIP_DEBUG=1)
STATUS = os.path.join(RUN, "dictate.status")  # auto Slack status for the bar chip (JSON, see write_status)
STATUS_SAVED = os.path.expanduser("~/.local/share/dictate/status.json")  # {"enabled", "last_auto"}
STATUS_EVERY = int(os.environ.get("DICTATE_STATUS_EVERY") or 300)  # seconds between samples (env: for testing)
PRESENCE_EVERY = 60  # seconds between reads of Slack presence / do-not-disturb (the chip's dot)
STATUS_PROPOSE = 6 * STATUS_EVERY  # seconds between proposal attempts (six samples: 30 min)
STATUS_SHOT_EVERY = 2 * STATUS_EVERY  # a screenshot of the focused window with every second sample (10 min)
STATUS_LAPSE = 600  # an unanswered proposal goes away after this
STATUS_FOR = STATUS_PROPOSE * 3 // 2  # an accepted auto status expires (Slack's own expiration) after this:
# 45 min, so it outlives the next proposal round instead of vanishing just as it comes
STATUS_SHOT = 1024  # long edge of a sample screenshot
# layer surfaces that may cover the focused window with something private (no screenshot then); on this
# system notifications are "quickshell:notificationPopup", the bar's popups (answers, tooltips)
# "quickshell:popup"; mako, dunst, swaync, fnott in case one of them runs instead
STATUS_COVER_NS = re.compile(r"notif|popup|mako|dunst|swaync|fnott", re.I)
IDLE_POLL, IDLE_WAIT = 5, 10 * 60  # typing actions wait for an idle user: poll every 5 s, up to 10 min
NO_SESSION_POLL, NO_SESSION_WAIT = 60, 30 * 60  # cluster actions without a session: retry every 60 s, 30 min
RESEND_FOR = 120  # ... and within this, it still sends that message
CANCEL_RE = re.compile(r"\W*(cancel|no|nope|don'?t send|don'?t|stop|nein|abbrechen|never mind|forget it)\W*", re.I)
# the same, word by word: speech recognition adds commas and full stops ("Yes, please.", "No, cancel.")
CONFIRM_WORDS = {"send", "sent", "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "go", "do", "please",
                 "ja", "senden", "abschicken", "sam", "then", "sand", "zen", "cent", "scent", "sense", "sen"}
CONFIRM_FILLER = {"it", "that", "now", "ahead", "and", "just", "the", "message", "bitte", "es", "ab", "schick"}
CANCEL_WORDS = {"cancel", "no", "nope", "don't", "dont", "stop", "nein", "abbrechen", "never", "forget", "nicht"}
CANCEL_FILLER = {"send", "it", "that", "mind", "please", "the", "message", "do", "just", "now", "and",
                 "schick", "es", "ab"}


def reply_words(said):
    return re.findall(r"[a-zäöüß']+", said.lower().replace("’", "'"))


def is_confirm(said):
    """A short reply that means "send it" (and nothing else)."""
    w = reply_words(said)
    return (bool(CONFIRM_RE.fullmatch(said.strip())) or
            (0 < len(w) <= 6 and set(w) <= CONFIRM_WORDS | CONFIRM_FILLER and bool(set(w) & CONFIRM_WORDS)))


def is_cancel(said):
    """A short reply that means "don't send it"; wins over a "send" in the same reply."""
    w = reply_words(said)
    return (bool(CANCEL_RE.fullmatch(said.strip())) or
            (0 < len(w) <= 6 and set(w) <= CANCEL_WORDS | CANCEL_FILLER | CONFIRM_WORDS
             and bool(set(w) & CANCEL_WORDS)))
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


def _hhmm(epoch):
    return time.strftime("%H:%M", time.localtime(epoch))


def _ended_how(state, exit_code):
    """How a job ended, as words after its name ("failed", "was cancelled")."""
    code = (exit_code or "0:0").split(":")[0]
    if state == "COMPLETED":
        return "finished" if exit_code == "0:0" else f"failed (exit {code})"
    return {"FAILED": "failed", "TIMEOUT": "ran out of time", "OUT_OF_MEMORY": "ran out of memory",
            "CANCELLED": "was cancelled"}.get(state, f"ended ({(state or '?').lower().replace('_', ' ')})")


class Dictation:
    clock = staticmethod(time.time)  # timers: replaced by fakes in tests
    sleep = staticmethod(time.sleep)
    tip_shown_at, tip_idle_since = None, 0.0  # (tests build Dictation without __init__)
    st_lock = None  # auto Slack status: set up by status_init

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
                           on_watch=self.watch_job, on_cluster=self.cluster_command,
                           on_timer=self.timer_request, on_untimer=self.cancel_timer,
                           on_status=self.status_request)
        from chat import Pending
        self.pending = Pending()
        self.runners = {"chat": self._chat_send, "cluster": self._cluster_run, "status": self._status_set,  # kind -> function run in a thread on "yes"
                        "timer": self._timer_add}
        from timers import Timers
        self.timers = Timers()
        import tips
        self.tips = tips
        self.tip_on = os.environ.get("DICTATE_TIPS", "1") != "0"
        self.tip_debug = bool(os.environ.get("DICTATE_TIP_DEBUG"))
        self.tip_counts, self.tip_last = tips.load()
        self.tip_idle_since = self.clock()  # last recording / answer end
        self.tip_shown_at = None
        write_atomic(PENDING, "")
        write_atomic(TIP, "")
        self.status_init()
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
            loaded = model is not None
            del model  # a reference kept across the sleep would keep an unloaded model in RAM
            if not loaded:  # memory freed since (a finished transcription, an answer) goes back too
                idle = time.time() - self.last_used > (float(IDLE_UNLOAD) if IDLE_UNLOAD else 600)
                if idle and not self.asker.state and self.asker.voice.unload():
                    print("idle: unloading the voices", file=sys.stderr, flush=True)
                trim_memory()
            if loaded and limit > 0 and time.time() - self.last_used > limit and not self.asker.state:
                print("idle: unloading the model", file=sys.stderr, flush=True)
                self.unload()

    def unload(self):
        with self.cmd:
            if not self.model or self.rec or self.busy or getattr(self, "notes", None):
                return
            with self.gpu:
                self.ready.clear()
                self.model = None
        trim_memory()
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
        self.tip_activity()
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
            self.marked = None
            threading.Thread(target=self._copy_marked, args=(rec,), daemon=True).start()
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
            if rec:
                self.tip_activity()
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
    def _copy_marked(self, rec):
        """Ask mode in a browser: copy what is marked now (see copy_marked)."""
        w = window_info()
        if not any(b in (w.get("class") or "").lower() for b in BROWSERS) or not w.get("address"):
            return
        if NO_GRAB_TITLE.search(w.get("title") or ""):  # Ctrl+C there stops the running process
            return
        sel = getattr(self, "selection", None)
        if sel and time.time() - (sel.changed or 0) < GRAB_SELECTION_FRESH:  # the watcher has it already
            return
        text = copy_marked(w["address"])
        if text.strip() and self.rec is rec:
            self.marked = (text, time.time(), w["address"])
            print(f"copy marked: {len(text)} chars", file=sys.stderr, flush=True)

    def context(self):
        w = window_info()
        ctx = {"window": f"{w.get('class', '?')} — {w.get('title', '')}" if w else "",
               "selection": self.selection.read(), "selection_at": self.selection.changed or None}
        marked = getattr(self, "marked", None)
        if marked and marked[2] == w.get("address") and time.time() - marked[1] < 120:
            ctx.update(selection=marked[0], selection_at=marked[1])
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
    def chat_message(self, app, to, text, confirm, source, files="", confirmed=False, target=None):
        """From the assistant's <chat> tag: send now if simple, else wait for "send".
        confirmed: the user already said yes (a timed message): never waits, and a recipient that
        isn't one clear match is not guessed. target: the Slack recipient chosen when the timer
        was set. Returns None when sent or waiting, else why not ("not sent: …", "failed: …")."""
        from chat import needs_confirm, CONFIRM_FOR
        label = {"slack": "Slack", "discord": "Discord"}.get(app, app or "?")
        hist = self.history.add("chat", source, f"{label} · {to}", text, answer="…", done=False)
        unique, note, attached = True, "", []

        def fail(answer, speak=True, ask=False):
            # a fired timer (confirmed) tells the user itself (fire_timer → _didnt)
            self._chat_failed(hist, answer, source, ask=ask, speak=speak, notify=not confirmed)
            return answer
        if not to.strip():
            return fail("not sent: no recipient", speak=False)
        if files:
            if app != "slack":
                return fail("not sent: attachments only work on Slack", speak=False)
            import attachments
            try:
                attached = attachments.resolve(files)
            except (ValueError, OSError) as e:
                return fail(f"not sent: {e}", speak=False)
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
            elif app == "slack" and target:  # chosen (and confirmed) when the timer was set
                to = target.get("name") or to
            elif app == "slack":
                import slack_client
                hits = slack_client.resolve(to)
                if not hits:
                    ask = source != "timer"  # a timer's: nobody is there to answer
                    return fail(f"not sent: no Slack person or channel matches “{to}”"
                                + (". Who did you mean" if ask else ""), ask=ask)
                if confirmed and (len(hits) > 1 or hits[0].get("rank", 0) > 1):  # nobody to ask: no guessing
                    return fail(f"not sent: “{to}” is not one clear Slack match ("
                                + ", ".join(h["name"] for h in hits[:4]) + ")")
                target = hits[0]
                if len(hits) > 1:  # a tie: the first, but only with the user's yes, the others named
                    unique = False
                    note += " (also matches: " + ", ".join(h["name"] for h in hits[1:4]) + ")"
                elif hits[0].get("rank", 0) > 1:  # only part of a name, or a channel: check it
                    unique = False
                said, to = to, target["name"]
                if said.strip().lower() != to.lower():
                    self.history.update(hist, window=f"{label} · {to}", force=True)
            elif app != "discord":
                return fail(f"not sent: unknown chat app “{app}”")
        except Exception as e:
            return fail(f"not sent: {e}")
        if needs_confirm(text, confirm, unique) and not confirmed:
            if not self.wait_for_yes({"kind": "chat", "app": app, "to": to, "text": text, "target": target,
                                      "files": [p for p, _ in attached], "hist_id": hist,
                                      "label": f"To {to} ({label}): {text}{note}"}, source):
                return "not sent: another item was waiting"
            return None
        result = self._chat_send({"app": app, "to": to, "text": text, "hist_id": hist, "target": target,
                                  "files": [p for p, _ in attached]})
        if isinstance(result, str) and not result.startswith("sent"):
            return result
        return None

    def status_request(self, text, emoji, until, for_, source, tainted=False):
        """From the assistant's <status> tag: the user's own Slack status, set now when they asked
        for it; after reading pages, Slack or the screen (or from a scheduled check) it waits for yes."""
        import timers
        item = {"kind": "status", "text": text, "emoji": emoji, "until": until, "for": for_}
        shown = timers.status_text(item)
        item["hist_id"] = self.history.add("status", source, "Slack status", shown, answer="…", done=False)
        item["label"] = shown
        if tainted:
            self.wait_for_yes(item, source)
        else:
            self._status_set(item)

    def _status_set(self, item):
        """Set the status of `item`; returns None when set, else why not (also in its history entry)."""
        import slack_client
        import timers
        expires = 0
        if item.get("until") or item.get("for"):
            try:
                expires = int(timers.parse_when(item.get("until") or None, item.get("for") or None, None,
                                                time.time())[0])
            except ValueError as e:
                return self._status_done(item, f"not set: {e}")
        try:
            note = slack_client.set_status(item.get("text", ""), item.get("emoji", ""), expires)
        except Exception as e:
            return self._status_done(item, f"not set: {e}")
        cleared = not (item.get("text") or item.get("emoji"))
        self._status_done(item, ("cleared" if cleared else "set") + (f" ({note})" if note else ""), ok=True)
        if self.st_lock:  # the user's own status: last_auto stays, so it counts as manual
            with self.st_lock:
                self.st_current = {"text": item.get("text", ""), "emoji": item.get("emoji", "")}
                self.st_proposal = None
                self.write_status()
        return None

    def _status_done(self, item, answer, ok=False):
        print(f"status: {answer}", file=sys.stderr, flush=True)
        if item.get("hist_id"):
            self.history.update(item["hist_id"], answer=answer, done=True)
        return None if ok else answer

    def cluster_command(self, cmd, why, source):
        """From the assistant's <cluster> tag: a JUPITER command waits for the user's yes (never refused ones)."""
        import jupiter_jobs
        kind, reason = jupiter_jobs.classify(cmd)
        hist = self.history.add("cluster", source, "Jupiter", cmd, answer="…", done=False)
        if kind == "refuse":
            return self._done(hist, "not run: " + reason)
        self.wait_for_yes({"kind": "cluster", "cmd": cmd, "why": why, "hist_id": hist,
                           "label": "Run on JUPITER: " + cmd}, source)

    def _cluster_run(self, item):
        import jupiter_jobs
        try:
            out = jupiter_jobs.run_change(item["cmd"])
        except jupiter_jobs.NoSession:
            self._done(item["hist_id"], "not run: " + jupiter_jobs.NO_SESSION)
            self.asker.say_when_idle(jupiter_jobs.NO_SESSION)
            return
        except Exception as e:
            out = f"exit error: {e}"
        self._cluster_outcome(item["hist_id"], out)

    def _cluster_outcome(self, hist, out):
        """A confirmed command's output: into its history entry, and "Done." or "It failed: …" spoken."""
        self._done(hist, out if out.strip() else "done")  # no output: the entry still says it ran
        if out.startswith("exit ") and not out.startswith("exit 0"):
            lines = out.split(":", 1)[-1].strip().splitlines()
            self.asker.say_when_idle("It failed: " + (lines[0] if lines else out.strip()))
        else:
            self.asker.say_when_idle("Done.")

    def wait_for_yes(self, item, source="voice"):
        """Queue `item` (see Pending.set) until the user says yes; it replaces an older one.
        From a scheduled run (source "timer") it never replaces one: the user's "yes" is meant for
        what they were shown, so the timer's item is dropped with a notification instead.
        Returns True if it waits."""
        from chat import CONFIRM_FOR
        if source == "timer":
            old = self.pending.set_if_free(item)
            if old:
                self._done(item["hist_id"], "not queued: another item was waiting")
                self.notify("Timer", f"Not queued, another item was waiting for your yes: {item['label']}")
                return False
        else:
            old = self.pending.set(item)
        if old:  # only one item waits at a time: the newer one replaces it
            self._done(old["hist_id"], "cancelled (replaced)")
        self.history.update(item["hist_id"], force=True, done=False,
                            answer="waiting for send" if item["kind"] == "chat" else "waiting for yes")
        write_atomic(PENDING, item["label"] + " · say “yes”")
        print(f"chat: waiting for yes ({item['kind']}: {item['label']})", file=sys.stderr, flush=True)
        timer = threading.Timer(CONFIRM_FOR + 1, self._expire_pending, args=(item["hist_id"],))
        timer.daemon = True
        timer.start()
        return True

    def _done(self, hist, answer):
        print(f"chat: {answer}", file=sys.stderr, flush=True)
        self.history.update(hist, answer=answer, done=True)
        return False

    _chat_done = _done

    def _chat_failed(self, hist, answer, source, ask=False, speak=True, notify=True):
        """A message that never reached the waiting slot: the model may already have asked
        "Send it?", so say it out loud, or the user's "yes" goes nowhere. From a scheduled run
        (source "timer") nobody is listening: a notification instead (notify=False: the fired
        timer reports it itself)."""
        self._done(hist, answer + ("?" if ask else ""))
        said = answer[0].upper() + answer[1:] + ("?" if ask else ".")
        if source == "timer":
            if notify:
                self.notify("Timer", said)
        elif speak and getattr(self, "asker", None):
            self.asker.say_when_idle(said)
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
        if result.startswith("sent") and os.path.exists(DONE_SOUND):
            subprocess.Popen(["pw-play", DONE_SOUND], stderr=subprocess.DEVNULL)
        return result  # "sent…" or why not

    def _expire_pending(self, hist):
        mine = self.pending.take(hist_id=hist, expired_ok=True)
        entry = next((e for e in self.history.entries() if e.get("id") == hist), None)
        if entry and entry["answer"] in ("waiting for send", "waiting for yes"):
            is_chat = (mine or {}).get("kind", "chat") == "chat"
            self._done(hist, ("not sent" if is_chat else "not run") + " (no confirmation within a minute)")
            # a late "send" is answered here, never by the model; only a message may still be sent
            self.lapsed = (time.time(), mine if is_chat else None)
        if mine or not self.pending.peek():
            write_atomic(PENDING, "")

    def accept(self, forward=None):
        """Ctrl+Shift+A: confirm the waiting message; with none, accept the shown Slack status proposal
        (only while the chip shows it: it collapses while dictating or answering).
        With neither the key is passed on to the focused window, so apps keep their own Ctrl+Shift+A."""
        p = self.pending.peek()
        if p:
            print("chat: confirmed with Ctrl+Shift+A", file=sys.stderr, flush=True)
            self.answer_pending("send", "typed", hist_id=p["hist_id"])
            return True
        collapsed = (getattr(self, "rec", None) or getattr(self, "busy", 0)
                     or getattr(getattr(self, "asker", None), "state", ""))
        if not collapsed and self.status_accept():
            return True
        (forward or forward_key)("CTRL SHIFT", "A")
        return False

    def _note(self, source, said, answer):
        print(f"chat: {answer}", file=sys.stderr, flush=True)
        self.history.add("ask", source, "", said, answer=answer)
        if getattr(self, "asker", None):  # the follow-up context of the next question
            self.asker.remember(said, answer)

    def _start_send(self, item):
        write_atomic(PENDING, "")
        threading.Thread(target=self.runners[item.get("kind", "chat")], args=(item,), daemon=True).start()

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
        if is_cancel(said):  # first: "no, don't send it" holds a "send"
            if self.pending.take(hist_id=p["hist_id"]):
                write_atomic(PENDING, "")
                self._done(p["hist_id"], "cancelled")
            return True
        if is_confirm(said):
            item = self.pending.take(hist_id=p["hist_id"])
            if item:
                self._start_send(item)
            return True
        if len(said.split()) <= 2:  # "hmm", a misheard word: keep waiting
            self._note(source, said, "Say “yes” to go ahead, or “cancel”.")
            return True
        return False

    # ---- notes (Ctrl+Alt+D): notes_session.py records, notes_files.py names and polishes ----
    def asker_state_changed(self):
        self.tip_activity()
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

    def job_event(self, ev, threaded=True):
        import job_watch
        if ev.get("type") == "lost":
            self.notify("Jupiter", job_watch.lost_text(ev))
            return
        self.fire_job_timers(ev, threaded)
        if ev.get("timers_only"):  # only timers waited for it: no "job finished" alert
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

    # ---- tips (tips.py): an occasional hint about an advanced feature in the pill ----
    def tip_activity(self):
        """Any recording, question or answer: restart the quiet period and drop a shown tip."""
        self.tip_idle_since = self.clock()
        self.clear_tip()

    def clear_tip(self):
        if self.tip_shown_at is not None:
            self.tip_shown_at = None
            write_atomic(TIP, "")

    def tip_tick(self):
        """One look of the tip thread: expire a shown tip, else maybe show a new one."""
        now = self.clock()
        if self.tip_shown_at is not None:
            if now - self.tip_shown_at >= self.tips.SHOW_FOR:
                self.clear_tip()
            return None
        if (not self.tip_on or self.idle_state() != "idle" or self.pending.peek()
                or self.notes or self.screen_locked()):
            return None
        idle_since, last = self.tip_idle_since, self.tip_last
        if self.tip_debug:  # only for checking the pill: ignore the waits
            idle_since, last = 0.0, {"id": last.get("id")}
        tip = self.tips.pick(self.history.items, self.tip_counts, last, idle_since, now, self.tip_on)
        if not tip:
            return None
        self.tip_counts[tip["id"]] = self.tip_counts.get(tip["id"], 0) + 1
        self.tip_last = {"id": tip["id"], "t": now}
        self.tip_shown_at = now
        self.tips.save(self.tip_counts, self.tip_last)
        write_atomic(TIP, json.dumps({"text": tip["text"], "t": now}))
        return tip

    def start_tips(self):
        threading.Thread(target=self._tip_loop, daemon=True).start()

    def _tip_loop(self):
        while True:
            try:
                self.tip_tick()
            except Exception as e:
                print(f"tips: {e!r}", file=sys.stderr, flush=True)
            time.sleep(self.tips.SHOW_FOR if self.tip_shown_at is not None else 10 if self.tip_debug else TIP_EVERY)

    # ---- auto Slack status (status_auto.py): sample the focused window, propose, set on a yes ----
    def status_init(self):
        """Auto mode from STATUS_SAVED, nothing known about Slack yet (the thread reads it first)."""
        from collections import deque
        try:
            with open(STATUS_SAVED) as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.st_lock = threading.Lock()
        self.st_enabled = bool(saved.get("enabled", False))  # off until the user turns it on
        la = saved.get("last_auto")
        self.st_last_auto = {"text": la.get("text", ""), "emoji": la.get("emoji", "")} if isinstance(la, dict) else None
        self.st_current = {"text": "", "emoji": ""}
        self.st_presence = ""  # "active" | "away" | "" (not known)
        self.st_dnd = False  # Slack's do-not-disturb (snoozed or scheduled)
        self.st_online = None  # a Slack client connected: True / False, None = not known (the chip hides on False)
        self.st_was_online = None  # the last known value, for noticing the account go offline
        self.st_samples = deque(maxlen=STATUS_PROPOSE // STATUS_EVERY)
        self.st_shot_at = float("-inf")  # last screenshot sample
        self.st_asking = False  # a chip click's Claude call is running
        self.st_proposal = None  # {"text", "emoji", "t"} waiting for a yes
        self.st_attempt_at = self.clock()  # last proposal attempt (or enabling)
        self.st_gen = 0  # bumped by status_toggle: a Claude reply from before it is dropped
        # the last Claude attempt: its samples' fingerprint and how it ended ("asking", "error", "keep",
        # "proposed", "dismissed", "accepted", "same"; for the last two st_outcome_key is that status)
        self.st_fp, self.st_outcome, self.st_outcome_key = None, None, None
        self.st_dismissed = None  # (status key, fingerprint) of the last dismissed proposal
        self.write_status()

    @staticmethod
    def _st_key(s):
        return ((s or {}).get("text") or "").strip(), ((s or {}).get("emoji") or "").strip()

    def status_manual(self):
        """Slack's status is the user's own: set, and not the one auto mode set last."""
        cur = self._st_key(self.st_current)
        return bool(cur[0] or cur[1]) and (self.st_last_auto is None or cur != self._st_key(self.st_last_auto))

    def write_status(self):
        import status_auto as sa
        p = self.st_proposal
        cur = {"text": self.st_current.get("text", ""), "emoji": self.st_current.get("emoji", "")}
        write_atomic(STATUS, json.dumps({
            "enabled": self.st_enabled,
            "current": dict(cur, glyph=sa.glyph(cur["emoji"])),
            "manual": self.status_manual(),
            "proposal": dict(p, glyph=sa.glyph(p.get("emoji", ""))) if p else None,
            "presence": self.st_presence,
            "asking": self.st_asking,
            "online": self.st_online,
            "dnd": self.st_dnd}))

    def save_status(self):
        try:
            os.makedirs(os.path.dirname(STATUS_SAVED), exist_ok=True)
            write_atomic(STATUS_SAVED, json.dumps({"enabled": self.st_enabled, "last_auto": self.st_last_auto}))
        except OSError as e:
            print(f"status: not saved: {e!r}", file=sys.stderr, flush=True)

    def _st_lapse(self):
        """Drop a proposal older than STATUS_LAPSE (caller holds st_lock); True if one was dropped."""
        if self.st_proposal and self.clock() - self.st_proposal["t"] > STATUS_LAPSE:
            self.st_proposal = None
            return True
        return False

    def status_refresh(self):
        """Slack's current status into st_current; on an error the last known one stays."""
        import slack_client
        try:
            cur = slack_client.get_status()
        except Exception as e:
            print(f"status: Slack status not read: {e}", file=sys.stderr, flush=True)
            return
        with self.st_lock:
            self._st_current_is(cur)
            self.write_status()

    def status_presence(self):
        """Slack presence / do-not-disturb / online for the chip; unknown ("" / None) when Slack can't be read.
        The account going offline (seen online, now no Slack client connected) clears a status auto mode set
        and drops a proposal: the chip hides then. Offline already at start (the laptop closed together with
        Slack) or Slack running elsewhere is left alone: the status expires by itself."""
        import slack_client
        try:
            got = slack_client.get_presence()
            pres, dnd, online = got.get("presence", ""), bool(got.get("dnd")), bool(got.get("online"))
        except Exception as e:
            print(f"status: Slack presence not read: {e}", file=sys.stderr, flush=True)
            pres, dnd, online = "", False, None
        clear = False
        with self.st_lock:
            went_offline = online is False and self.st_was_online is True
            if online is not None:
                self.st_was_online = online
            if went_offline:
                self.st_proposal = None
                cur = self.st_current
                clear = bool(cur.get("text") or cur.get("emoji")) and not self.status_manual()
            if (pres, dnd, online) != (self.st_presence, self.st_dnd, self.st_online) or went_offline:
                self.st_presence, self.st_dnd, self.st_online = pres, dnd, online
                self.write_status()
        if clear:
            try:
                slack_client.set_status("", "", 0)
            except Exception as e:
                print(f"status: auto status not cleared: {e}", file=sys.stderr, flush=True)
                return
            print("status: Slack went offline, auto status cleared", file=sys.stderr, flush=True)
            with self.st_lock:
                self.st_current = {"text": "", "emoji": ""}
                self.write_status()

    def _st_current_is(self, cur):
        """Slack's status read just now (caller holds st_lock). The user's own status drops a proposal:
        accepting it would overwrite theirs. True if it is the user's own."""
        self.st_current = {"text": cur.get("text", ""), "emoji": cur.get("emoji", "")}
        if self.status_manual():
            self.st_proposal = None
            return True
        return False

    @staticmethod
    def _st_covered(w):
        """True when something could be drawn over the focused window `w` (or it can't be told): another
        floating or pinned window on a visible workspace, or any window on a shown special workspace,
        overlapping it; or a notification / popup layer surface (namespace matching STATUS_COVER_NS,
        on the top or overlay layer) overlapping it. Such a shot could show them instead of the work."""
        def rect(x, y, ww, wh):
            return int(x), int(y), int(x) + int(ww), int(y) + int(wh)

        def meets(a, b):
            return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

        def query(what):
            out = subprocess.run(["hyprctl", what, "-j"], capture_output=True, text=True, timeout=2)
            return json.loads(out.stdout)
        try:
            me = rect(*w["at"], *w["size"])
            visible, special = set(), set()
            for m in query("monitors"):
                visible.add((m.get("activeWorkspace") or {}).get("id"))
                sp = (m.get("specialWorkspace") or {}).get("id")
                if sp:
                    special.add(sp)
            for c in query("clients"):
                if c.get("address") == w.get("address") or not c.get("mapped", True) or c.get("hidden"):
                    continue
                ws = (c.get("workspace") or {}).get("id")
                over = ws in special or c.get("pinned") or c.get("floating") and ws in visible
                if over and meets(me, rect(*c["at"], *c["size"])):
                    return True
            for mon in query("layers").values():
                for level in ("2", "3"):  # top, overlay
                    for ls in (mon.get("levels") or {}).get(level) or []:
                        if STATUS_COVER_NS.search(ls.get("namespace") or "") and \
                                meets(me, rect(ls["x"], ls["y"], ls["w"], ls["h"])):
                            return True
        except Exception as e:
            print(f"status: window cover not known, no screenshot: {e!r}", file=sys.stderr, flush=True)
            return True
        return False

    def status_shot(self, w):
        """A screenshot (base64 JPEG) of only the focused window `w` (window_info: "at", "size" in
        logical px), never the rest of the screen, so private apps beside it stay out; long edge at
        most STATUS_SHOT; in memory only. None without a usable geometry or if grim fails."""
        try:
            (x, y), (ww, wh) = w["at"], w["size"]
            x, y, ww, wh = int(x), int(y), int(ww), int(wh)
        except (KeyError, TypeError, ValueError):
            return None
        if ww <= 0 or wh <= 0:
            return None
        if self._st_covered(w):
            print("status: something covers the window, no screenshot", file=sys.stderr, flush=True)
            return None
        try:
            import base64
            import io
            from PIL import Image
            png = subprocess.run(["grim", "-g", f"{x},{y} {ww}x{wh}", "-"], capture_output=True,
                                 timeout=5).stdout
            img = Image.open(io.BytesIO(png)).convert("RGB")
            f = min(1.0, STATUS_SHOT / max(img.size))
            if f < 1:
                img = img.resize((round(img.width * f), round(img.height * f)), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            return base64.b64encode(buf.getvalue()).decode()
        except Exception as e:
            print(f"status: no screenshot: {e!r}", file=sys.stderr, flush=True)
            return None

    def status_tick(self):
        """One STATUS_EVERY round: drop a lapsed proposal, read Slack's status, sample the focused
        window (not while locked, dictating or answering) and every STATUS_PROPOSE ask Claude."""
        import status_auto as sa
        with self.st_lock:
            if self._st_lapse():
                self.write_status()
        self.status_refresh()
        if (not self.st_enabled or self.rec or self.busy or self.asker.state or self.screen_locked()
                or self.st_online is False):  # offline: the chip is hidden, nobody would see a proposal
            return
        now = self.clock()
        w = window_info()
        cls, title = w.get("class") or "", w.get("title") or ""
        shot = None
        # every STATUS_SHOT_EVERY (half a round of slack for timing jitter), never of a private app
        if not sa.is_private(cls, title) and now - self.st_shot_at >= STATUS_SHOT_EVERY - STATUS_EVERY / 2:
            self.st_shot_at = now
            shot = self.status_shot(w)
        with self.st_lock:
            if not self.st_enabled:
                return
            self.st_samples.append(sa.sample_record(cls, title, now, shot))
            if now - self.st_attempt_at < STATUS_PROPOSE:
                return
            self.st_attempt_at = now
            # samples from before a lock or a long dictation say nothing about now
            samples = [x for x in self.st_samples if now - x["t"] < STATUS_PROPOSE + STATUS_EVERY]
            current, gen = dict(self.st_current), self.st_gen
            if self.status_manual() or not sa.decide(samples, current, (self.st_last_auto or {}).get("text", ""),
                                                     self.st_proposal is not None):
                return
            fp = tuple((x["app"], x["title"]) for x in samples)
            if fp == self.st_fp and self._st_settled():
                print(f"status: same windows, last answer still stands ({self.st_outcome})", file=sys.stderr,
                      flush=True)
                return
            self.st_fp, self.st_outcome = fp, "asking"
        self._status_propose(samples, current, gen, fp)

    def _st_settled(self):
        """The last attempt's answer still holds for the same windows (caller holds st_lock): Claude said
        keep, its proposal was dismissed, or it was accepted / equal to Slack's status and still is."""
        o = self.st_outcome
        return o in ("keep", "dismissed") or (o in ("accepted", "same")
                                              and self._st_key(self.st_current) == self.st_outcome_key)

    def _st_ended(self, gen, fp, outcome, key=None):
        """Record how the attempt for `fp` ended, unless a toggle or a newer attempt came in between."""
        if gen == self.st_gen and fp == self.st_fp:
            self.st_outcome, self.st_outcome_key = outcome, key

    def _status_propose(self, samples, current, gen, fp=None, asked=False):
        """Ask Claude; store a proposal. asked: from a chip click (works with auto off, ignores an earlier
        dismissal). Returns "error" | "dropped" | "keep" | "same" | "dismissed" | "proposed"."""
        import claude_run
        import status_auto as sa
        try:
            reply = claude_run.run_claude_images(sa.build_prompt(samples, current, now=asked),
                                                 [s["shot"] for s in samples if s.get("shot")], model="haiku")
        except Exception as e:
            print(f"status: no proposal: {e}", file=sys.stderr, flush=True)
            with self.st_lock:
                self._st_ended(gen, fp, "error")  # asked again next round
            return "error"
        got = sa.parse_reply(reply)
        with self.st_lock:
            if (not (self.st_enabled or asked) or gen != self.st_gen or self.status_manual()
                    or self.st_online is False):
                print(f"status: reply dropped ({reply[:80]!r})", file=sys.stderr, flush=True)
                return "dropped"
            if not got:
                print(f"status: nothing to propose ({reply[:80]!r})", file=sys.stderr, flush=True)
                self._st_ended(gen, fp, "keep")
                return "keep"
            key = self._st_key(got)
            if key == self._st_key(self.st_current):
                print("status: proposal is the current status", file=sys.stderr, flush=True)
                self._st_ended(gen, fp, "same", key)
                return "same"
            if not asked and self.st_dismissed == (key, fp):
                print("status: proposal was dismissed for these windows", file=sys.stderr, flush=True)
                self._st_ended(gen, fp, "dismissed")
                return "dismissed"
            self._st_ended(gen, fp, "proposed")
            self.st_proposal = {"text": got["text"], "emoji": got["emoji"], "t": self.clock()}
            if asked:
                self.st_proposal["asked"] = True
            print(f"status: proposing {got['emoji']} {got['text']}", file=sys.stderr, flush=True)
            self.write_status()
            return "proposed"

    def status_now(self, wait=False):
        """Chip click (not the sparkle): ask Claude now, from the samples so far (auto on) plus the focused
        window as it is now; with auto off just the latter. Nothing over the user's own status, while
        dictating / answering, or with nothing usable to go on."""
        import status_auto as sa
        if not self.st_lock or self.rec or self.busy or self.asker.state:
            return
        with self.st_lock:
            if self.st_asking or self.st_proposal or self.st_online is False:
                return
            if self.status_manual():
                own = self.st_current.get("text") or self.st_current.get("emoji")
                self.notify("Slack status", f"Your own status is set ({own}): clear it to get a suggestion")
                return
            self.st_asking = True
            self.write_status()
        try:
            now = self.clock()
            w = window_info()
            cls, title = w.get("class") or "", w.get("title") or ""
            shot = None if sa.is_private(cls, title) else self.status_shot(w)
            with self.st_lock:
                rec = sa.sample_record(cls, title, now, shot)
                if self.st_enabled:
                    self.st_samples.append(rec)
                    samples = [x for x in self.st_samples if now - x["t"] < STATUS_PROPOSE + STATUS_EVERY]
                else:
                    samples = [rec]
                current, gen = dict(self.st_current), self.st_gen
            if not any(sa._usable(x) for x in samples):
                self.notify("Slack status", "Nothing work-related to go on yet")
                self._st_asked_done()
                return
        except Exception:
            self._st_asked_done()
            raise

        def run():
            try:
                out = self._status_propose(samples, current, gen, asked=True)
                if out in ("keep", "same"):
                    self.notify("Slack status", "Your current status still fits")
                elif out == "error":
                    self.notify("Slack status", "No suggestion: Claude couldn't be reached")
            finally:
                self._st_asked_done()
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()

    def _st_asked_done(self):
        with self.st_lock:
            self.st_asking = False
            self.write_status()

    def status_accept(self):
        """Set the shown proposal (expiring after STATUS_FOR). False when there is none to accept
        (none shown, lapsed, or auto mode off); True when one was taken, even if it wasn't set.
        Slack's status is read again first: one the user set meanwhile (app, phone) is kept, and when
        it can't be read nothing is set."""
        import slack_client
        import timers
        if not self.st_lock:
            return False
        with self.st_lock:
            self._st_lapse()
            p = self.st_proposal if self.st_enabled or (self.st_proposal or {}).get("asked") else None
            if self.st_online is False:  # the chip is hidden: nothing to accept
                p = None
            self.st_proposal = None
            gen, fp = self.st_gen, self.st_fp
            self.write_status()
        if not p:
            return False
        shown = timers.status_text(p)

        def not_set(why):
            print(f"status: auto status not set: {why}", file=sys.stderr, flush=True)
            self.notify("Slack status", f"Slack status not set: {why}")
            self.history.add("status", "auto", "Slack status", shown, answer=f"not set: {why}")
            return True
        try:
            cur = slack_client.get_status()
        except Exception as e:
            return not_set(f"couldn't read the current status ({e})")
        with self.st_lock:
            own = self._st_current_is(cur)
            self.write_status()
        if own:
            mine = " ".join(x for x in (cur.get("emoji", ""), cur.get("text", "")) if x)
            print(f"status: kept the user's own status {mine!r}", file=sys.stderr, flush=True)
            self.notify("Slack status", f"Kept your own Slack status: {mine}")
            self.history.add("status", "auto", "Slack status", shown, answer=f"not set: kept your own ({mine})")
            return True
        try:
            note = slack_client.set_status(p["text"], p["emoji"], int(self.clock()) + STATUS_FOR)
        except Exception as e:
            return not_set(e)
        with self.st_lock:
            # set_status drops an emoji Slack doesn't know (its note says so): remember what Slack has,
            # or the next read would look like the user's own status and pause auto mode
            self.st_last_auto = {"text": p["text"], "emoji": "" if note else p["emoji"]}
            self.st_current = dict(self.st_last_auto)
            self._st_ended(gen, fp, "accepted", self._st_key(p))
            self.save_status()
            self.write_status()
        self.history.add("status", "auto", "Slack status", timers.status_text(p),
                         answer="set" + (f" ({note})" if note else ""))
        print(f"status: set {p['emoji']} {p['text']}", file=sys.stderr, flush=True)
        return True

    def status_dismiss(self):
        """Drop the proposal; it isn't proposed again while the sampled windows stay the same."""
        with self.st_lock:
            p = self.st_proposal
            self.st_proposal = None
            if p:
                self.st_dismissed = (self._st_key(p), self.st_fp)
                self._st_ended(self.st_gen, self.st_fp, "dismissed")
            self.write_status()

    def status_toggle(self):
        """Auto mode on/off (persisted). Off drops the proposal and the samples; on starts a new round."""
        with self.st_lock:
            self.st_enabled = not self.st_enabled
            self.st_gen += 1
            self.st_proposal = None
            self.st_samples.clear()
            self.st_attempt_at = self.clock()
            self.st_fp, self.st_outcome, self.st_outcome_key = None, None, None
            self.save_status()
            self.write_status()
        print(f"status: auto mode {'on' if self.st_enabled else 'off'}", file=sys.stderr, flush=True)

    def start_status(self):
        threading.Thread(target=self._status_loop, daemon=True).start()

    def _status_loop(self):
        step = min(STATUS_EVERY, PRESENCE_EVERY)
        per = max(1, STATUS_EVERY // step)  # loop rounds per sample
        per_presence = max(1, PRESENCE_EVERY // step)
        n = 0
        while True:
            try:
                if n == 0:
                    self.status_refresh()
                elif n % per == 0:
                    self.status_tick()
            except Exception as e:
                print(f"status: {e!r}", file=sys.stderr, flush=True)
            if n % per_presence == 0:
                try:
                    self.status_presence()
                except Exception as e:
                    print(f"status: {e!r}", file=sys.stderr, flush=True)
            n += 1
            time.sleep(step)

    # ---- timers (timers.py): reminders, checks and confirmed actions ----
    def write_timers_state(self):
        nxt = next((t for t in self.timers.list() if "at" in t.get("trigger", {})), None)
        write_atomic(TIMERS_STATE, json.dumps(
            {"next": {"label": nxt.get("label", ""), "at": nxt["trigger"]["at"]} if nxt else None}))

    def when_text(self, t):
        import timers
        return timers.when_text(t, self.clock())

    def add_timer(self, t):
        """Store a timer (a job trigger also watches the job, quietly) and wake the timer thread."""
        tid = self.timers.add(t)
        job = t.get("trigger", {}).get("job")
        if job is not None:
            try:
                if not getattr(self, "watcher", None):
                    import job_watch
                    self.watcher = job_watch.Watcher()
                self.watcher.add(job, timers_only=True)
                self.start_watching()
            except ValueError as e:
                print(f"timer: {e}", file=sys.stderr, flush=True)
        self.write_timers_state()
        wake = getattr(self, "timer_wake", None)
        if wake:
            wake.set()
        return tid

    def remove_timer(self, tid):
        t = self.timers.remove(tid)
        self.write_timers_state()
        return t

    def _timer_add(self, item):
        """The user said yes to a timed action: store it."""
        t = dict(item["timer"])
        t.setdefault("hist_id", item.get("hist_id"))
        self.add_timer(t)
        self._done(item["hist_id"], "set · " + self.when_text(t))

    def timer_request(self, shape, source, tainted=False):
        """The assistant's <timer> tag. Reminders and checks are set now; an action (a message, a
        JUPITER command) waits for the user's yes, because when it fires nobody confirms it again.
        tainted: the answer read pages, chats or the screen, which may have asked for it: then a
        check waits for yes too."""
        import timers
        p = shape.get("payload") or {}
        label = (shape.get("label") or "").strip()
        said = label or timers.describe(p) or "timer"
        try:
            if p.get("type") == "invalid":
                raise ValueError(p.get("error") or "I didn't understand it")
            if p.get("type") not in ("remind", "check", "action"):
                raise ValueError("I didn't understand what it should do")
            t = {"label": label or timers.describe(p), "payload": p, "repeat": None}
            job = (shape.get("job") or "").strip()
            if job:
                import jupiter_jobs
                t["trigger"] = {"job": jupiter_jobs.valid_job(job)}
                name = self.job_name(job)
                if name:
                    t["job_name"] = name
            else:
                at, rep = timers.parse_when(shape.get("at"), shape.get("in"), shape.get("every"), self.clock())
                t["trigger"], t["repeat"] = {"at": at}, rep
            a = p.get("action") or {}
            if p["type"] == "action" and a.get("type") == "cluster":
                import jupiter_jobs
                kind, reason = jupiter_jobs.classify(a.get("cmd", ""))
                if kind == "refuse":
                    raise ValueError(reason)
            if p["type"] == "action" and a.get("type") == "status" and (a.get("until") or a.get("for")):
                timers.parse_when(a.get("until") or None, a.get("for") or None, None, self.clock())  # bad: ValueError
            also = self._timer_slack_target(p)
        except ValueError as e:
            msg = f"Couldn't set that timer: {str(e).rstrip('.')}"
            self._note(source, said, msg)
            if source == "voice":
                self.asker.say_when_idle(msg)
            return
        back = timers.readback(t, self.clock()) + also
        if p["type"] == "action" or (p["type"] == "check" and tainted):
            hist = self.history.add("timer", source, "Timer", "⏱ " + back, answer="…", done=False)
            return self.wait_for_yes({"kind": "timer", "timer": t, "hist_id": hist, "label": back})
        what = timers.describe(p)  # what will run, not just the model's label
        shown = what if t["label"] == what else f"{t['label']} — {what}"
        t["hist_id"] = self.history.add("timer", source, "Timer", f"⏱ {self.when_text(t)} · {shown}",
                                        answer="set · " + self.when_text(t), done=True)
        self.add_timer(t)
        print(f"timer: set: {back}", file=sys.stderr, flush=True)

    def _timer_slack_target(self, p):
        """A timed Slack message: its recipient is looked up now, shown in the read-back the user
        confirms, and stored (action["target"]), so the timer sends to exactly that one.
        Returns the read-back's " (also matches: …)" note. ValueError if nobody matches."""
        a = p.get("action") or {}
        if p.get("type") != "action" or a.get("type") != "chat" or a.get("app") != "slack":
            return ""
        import slack_client
        to = (a.get("to") or "").strip()
        if not to:
            raise ValueError("no recipient")
        try:
            hits = slack_client.resolve(to)
        except Exception as e:
            raise ValueError(f"couldn't look up “{to}” on Slack ({e})")
        if not hits:
            raise ValueError(f"no Slack person or channel matches “{to}”")
        h = hits[0]
        a["target"] = {"id": h["id"], "name": h["name"], "kind": h.get("kind", "user")}
        a["to"] = h["name"]
        return " (also matches: " + ", ".join(x["name"] for x in hits[1:4]) + ")" if len(hits) > 1 else ""

    def cancel_timer(self, tid, source, tainted=False):
        """The assistant's <untimer id="…"/> tag. tainted: the answer read pages, chats or the
        screen, which may have asked for it: never cancelled then."""
        if tainted:
            msg = "Not cancelled: say it yourself"
            self._note(source, f"Cancel timer {tid}", msg)
            if source == "voice":
                self.asker.say_when_idle(msg + ".")
            return
        t = self.remove_timer(str(tid).strip())
        if not t:
            return self._note(source, f"Cancel timer {tid}", "No timer with that id")
        if t.get("hist_id"):
            self.history.update(t["hist_id"], answer="cancelled", done=True)
        self._note(source, f"Cancel timer {tid}", f"Cancelled timer: {t.get('label', '')}")

    def start_timers(self):
        """One thread fires due timers, each in its own thread (daemon only, never in tests)."""
        self.timer_wake = threading.Event()
        self.write_timers_state()
        threading.Thread(target=self._timer_loop, daemon=True).start()

    def _timer_loop(self):
        while True:
            wait = TIMER_EVERY
            try:
                due = self.timers.due()
                if due:
                    self.write_timers_state()
                for t, late in due:
                    threading.Thread(target=self._fire_safe, args=(t, late), daemon=True).start()
                nxt = self.timers.next_at()
                if nxt is not None:
                    wait = max(0.2, min(TIMER_EVERY, nxt - time.time()))
            except Exception as e:
                print(f"timer: loop: {e!r}", file=sys.stderr, flush=True)
            self.timer_wake.wait(wait)
            self.timer_wake.clear()

    def _fire_safe(self, t, late, job=None):
        try:
            self.fire_timer(t, late, job=job)
        except Exception as e:
            print(f"timer: {t.get('id')} ({t.get('label')!r}): {e!r}", file=sys.stderr, flush=True)

    def fire_job_timers(self, ev, threaded=True):
        """A watched job ended: fire (and drop) the timers waiting for it."""
        store = getattr(self, "timers", None)
        if store is None or not ev.get("job"):
            return
        mine = store.job_timers(ev["job"])
        for t in mine:
            store.remove(t["id"])
        if mine:
            self.write_timers_state()
        for t in mine:
            if threaded:
                threading.Thread(target=self._fire_safe, args=(t, 0), kwargs={"job": ev}, daemon=True).start()
            else:
                self._fire_safe(t, 0, job=ev)

    def user_idle(self):
        return not self.rec and not self.busy and not self.asker.state and not self.screen_locked()

    def screen_locked(self):
        try:
            return subprocess.run(["pgrep", "-x", "hyprlock"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def wait_idle(self):
        """Wait (IDLE_POLL steps, up to IDLE_WAIT) until the user isn't dictating, asking or away."""
        start = self.clock()
        while not self.user_idle():
            if self.clock() - start >= IDLE_WAIT:
                return False
            self.sleep(IDLE_POLL)
        return True

    def _timer_hist(self, t, answer):
        print(f"timer: {t.get('label')!r}: {answer}", file=sys.stderr, flush=True)
        if t.get("hist_id"):
            self.history.update(t["hist_id"], answer=answer, done=True)

    def _didnt(self, t, what, reason):
        self.notify("Timer", f"Didn't {what}: {reason}.")
        self._timer_hist(t, f"didn't run · {reason}")

    @staticmethod
    def _action_what(a):
        if a.get("type") == "chat":
            label = {"slack": "Slack", "discord": "Discord"}.get(a.get("app"), a.get("app") or "chat")
            return f"send the {label} message to {a.get('to', '?')}"
        if a.get("type") == "session":
            return f"send the message to the {a.get('name', '?')} session"
        if a.get("type") == "cluster":
            return (a.get("why") or "").strip() or f"run {a.get('cmd', '')}"
        if a.get("type") == "status":
            return "set the Slack status" if a.get("text") or a.get("emoji") else "clear the Slack status"
        return "do it"

    def _job_blocks(self, job):
        """Why a job-triggered action must not run (None: it may)."""
        name = job.get("name") or "the job"
        if job.get("state") != "COMPLETED" or job.get("exit") != "0:0":
            return f"{name} {_ended_how(job.get('state'), job.get('exit'))}"
        end = job.get("end")
        if end is None:
            return f"the end time of {name} is unknown"
        if self.clock() - end > JOB_NOTICE:
            return f"{name} ended at {_hhmm(end)}, more than 30 minutes before I noticed"
        return None

    def fire_timer(self, t, late, job=None):
        """Run a due timer. late: seconds past its time; job: the ended job ({state, exit, end, …})
        for a job trigger."""
        import job_watch
        p = t.get("payload") or {}
        at = t.get("trigger", {}).get("at")
        kind = p.get("type")
        if kind == "remind":
            msg = "Reminder: " + (p.get("text") or t.get("label") or "")
            if job:
                msg += " — " + job_watch.alert_text(job)
            elif late > REMIND_LATE and at is not None:
                msg += f" (was due at {_hhmm(at)})"
            self.notify("Timer", msg)
            self.asker.say_when_idle(msg)
            return self._timer_hist(t, "done · reminded")
        if kind == "check":
            q = p.get("question") or ""
            if job:
                q += f"\n(The timer fired because the job ended: {job_watch.alert_text(job)})"
            elif late > REMIND_LATE and at is not None:
                q += f"\n(This check was due at {_hhmm(at)} and runs late.)"
            # never into the user's dictation or answer: Asker.ask would cut it off
            if not self.wait_idle():
                self.notify("Timer", f"Didn't check “{p.get('question') or t.get('label') or ''}”: "
                                     "you were busy for 10 minutes. Ask it yourself.")
                return self._timer_hist(t, "didn't run · you were busy for 10 minutes")
            self._timer_hist(t, "done · asked")
            self.ask_about(q, "en", "timer", False, scheduled=True)
            return
        if kind != "action":
            return self._timer_hist(t, f"didn't run · unknown timer type {kind!r}")
        a = p.get("action") or {}
        what = self._action_what(a)
        reason = self._job_blocks(job) if job else (
            f"it was due at {_hhmm(at)}" if late > ACTION_LATE and at is not None else None)
        if reason:
            return self._didnt(t, what, reason)
        typ = a.get("type")
        if typ == "session" or (typ == "chat" and a.get("app") == "discord"):  # types into windows
            if not self.wait_idle():
                return self._didnt(t, what, "you were busy for 10 minutes")
        if typ == "chat":
            failed = self.chat_message(a.get("app"), a.get("to", ""), a.get("text", ""), confirm=False,
                                       source="timer", files=a.get("files") or "", confirmed=True,
                                       target=a.get("target"))
            if failed:
                return self._didnt(t, what, re.sub(r"^(not sent|failed): ", "", failed).rstrip("."))
            return self._timer_hist(t, "done · sent (see the message)")
        if typ == "session":
            if self.send_to_session(a.get("name", ""), a.get("text", ""), draft=bool(a.get("draft")),
                                    source="timer"):
                return self._timer_hist(t, "done · sent")
            return self._didnt(t, what, f"no live session matches “{a.get('name', '')}”")
        if typ == "cluster":
            return self._timer_cluster(t, a, what)
        if typ == "status":
            failed = self._status_set({k: a.get(k, "") for k in ("text", "emoji", "until", "for")})
            if failed:
                return self._didnt(t, what, failed.removeprefix("not set: ").rstrip("."))
            return self._timer_hist(t, "done · Slack status " + ("set" if a.get("text") or a.get("emoji") else "cleared"))
        return self._timer_hist(t, f"didn't run · unknown action {typ!r}")

    def _timer_cluster(self, t, a, what):
        """A confirmed JUPITER command; without a session, retried every NO_SESSION_POLL s."""
        import jupiter_jobs
        start = self.clock()
        while True:
            try:
                out = jupiter_jobs.run_change(a.get("cmd", ""))
                break
            except jupiter_jobs.NoSession:
                if self.clock() - start >= NO_SESSION_WAIT:
                    return self._didnt(t, what, "no Jupiter session for 30 minutes")
                self.sleep(NO_SESSION_POLL)
            except Exception as e:
                out = f"exit error: {e}"
                break
        self._cluster_outcome(t.get("hist_id"), out)

    def confirm_pending(self, hist_id):
        """The model read the user's reply as "send it" (<send/>), for the message it was shown."""
        item = self.pending.take(hist_id=hist_id)
        if item:
            print("chat: confirmed in the reply", file=sys.stderr, flush=True)
            self._start_send(item)

    def ask_about(self, question, lang, source, silent, scheduled=False):
        """Ask the assistant; a waiting message is shown to it, and dropped if the answer neither
        confirmed nor replaced it. Notes recorded in the last NOTES_FOR seconds are shown too.
        scheduled: a timer's check, not the user speaking: a waiting message is left alone."""
        p = None if scheduled else self.pending.peek()
        n = getattr(self, "notes_ctx", None)
        ctx = n if n and time.time() - n["t"] < NOTES_FOR else None
        self.asker.ask(question, lang, source=source, silent=silent, pending=p, notes=ctx, scheduled=scheduled)
        if p and self.pending.take(hist_id=p["hist_id"]):
            write_atomic(PENDING, "")
            self._done(p["hist_id"], "cancelled")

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


BROWSERS = ("firefox", "chromium", "chrome", "brave", "zen", "librewolf")


# browser tabs where Ctrl+C is "interrupt": web terminals and notebooks (their title says so)
NO_GRAB_TITLE = re.compile(r"jupyter|terminal|ttyd|visual studio code|\bvs ?code\b|code-server|code - oss|"
                           r"\bcolab\b|\bshell\b|\.ipynb\b", re.I)
GRAB_SELECTION_FRESH = 5  # s: the primary selection changed this recently: no Ctrl+C needed
PLAIN_TYPES = {"text/plain", "text/plain;charset=utf-8", "utf8_string", "string", "text"}


def copy_marked(addr):
    """The text marked in a browser window, copied with Ctrl+C (the clipboard is put back).

    Some editors (WhatsApp Web's message box) never hand their selection to the primary
    selection, so the selection watch misses it. Returns "" when nothing is marked or the
    clipboard holds no text at all (an image would not survive the round trip). Rich text
    comes back as its plain text: the marked text matters more than the formatting. The
    clipboard is restored whatever happens once it was replaced."""
    sentinel = f"\x00dictate-{time.time()}"
    try:
        types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, timeout=1).stdout
        types = [t.strip().lower() for t in types.decode(errors="replace").splitlines() if t.strip()]
        if types and not any(t in PLAIN_TYPES for t in types):  # an image etc.: it would be lost
            return ""
        old = subprocess.run(["wl-paste", "--no-newline", "--type", "text"],
                             capture_output=True, timeout=1).stdout if types else None
    except Exception as e:
        print(f"copy marked: {e!r}", file=sys.stderr, flush=True)
        return ""
    got = sentinel.encode()
    try:
        subprocess.run(["wl-copy", "--sensitive"], input=sentinel.encode(), timeout=2)
        subprocess.run(["hyprctl", "dispatch", f'hl.dsp.send_shortcut({{ mods = "CTRL", key = "C", '
                        f'window = "address:{addr}" }})'], capture_output=True, timeout=2)
        for _ in range(8):  # the browser answers within a few frames
            time.sleep(0.05)
            got = subprocess.run(["wl-paste", "--no-newline", "--type", "text"],
                                 capture_output=True, timeout=1).stdout
            if got != sentinel.encode():
                break
    except Exception as e:
        print(f"copy marked: {e!r}", file=sys.stderr, flush=True)
        got = sentinel.encode()
    finally:
        try:
            if old is not None:
                subprocess.run(["wl-copy", "--sensitive"], input=old, timeout=2)
            else:
                subprocess.run(["wl-copy", "--clear"], timeout=2)
        except Exception as e:
            print(f"copy marked: restoring the clipboard: {e!r}", file=sys.stderr, flush=True)
    return "" if got == sentinel.encode() else got.decode(errors="replace")


TERMINALS = ("kitty", "foot", "alacritty", "wezterm", "ghostty", "konsole", "terminal")


def forward_key(mods, key):
    """Send a key the compositor took for a bind on to the focused window."""
    addr = active_window()
    if addr:
        subprocess.run(["hyprctl", "dispatch", f'hl.dsp.send_shortcut({{ mods = "{mods}", key = "{key}", '
                        f'window = "address:{addr}" }})'], capture_output=True, timeout=2)


def trim_memory():
    """Hand freed memory back to the system (glibc keeps it otherwise)."""
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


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
    d.start_timers()
    d.start_tips()
    d.start_status()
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
        elif cmd == "accept":  # Ctrl+Shift+A: send what waits for "send", else the key goes to the app
            threading.Thread(target=d.accept, daemon=True).start()
        elif cmd == "statustoggle":  # click on the chip's sparkle: auto Slack status on / off
            d.status_toggle()
        elif cmd == "statusnow":  # chip click without a proposal: ask Claude now
            threading.Thread(target=d.status_now, daemon=True).start()
        elif cmd == "statusaccept":  # chip click on a proposal
            threading.Thread(target=d.status_accept, daemon=True).start()
        elif cmd == "statusdismiss":  # chip right-click on a proposal
            d.status_dismiss()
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
