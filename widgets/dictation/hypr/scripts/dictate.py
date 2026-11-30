#!/usr/bin/env python3
"""Push-to-talk dictation for Hyprland.

  dictate.py daemon   keep a Whisper model loaded, record and transcribe on request
  dictate.py start    start recording (on key press)
  dictate.py stop     stop recording -> final transcription is typed into the focused window
  dictate.py model    load / unload the model from the GPU (bar click)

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
Env: DICTATE_MODEL (default large-v3-turbo), DICTATE_LANG (default: auto),
     DICTATE_DRY=1 (log the text instead of typing it).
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
MODE = os.path.join(RUN, "dictate.mode")  # type | ask (what the current recording is for)
MODEL = os.environ.get("DICTATE_MODEL", "large-v3-turbo")
LANG = os.environ.get("DICTATE_LANG") or None
RATE = 16000
DONE_SOUND = os.path.expanduser("~/.local/share/dictate/sounds/"
                                + os.environ.get("DICTATE_DONE_SOUND", "4-glass") + ".wav")
DOUBLE_TAP = 0.5  # a short tap followed by a press within this many seconds locks
TAP_MAX = 0.35  # a press shorter than this counts as a tap
ENTER_GRACE = 2.0  # keep listening this long after typing, for a late "enter"
ENTER_ONLY_RE = re.compile(r"\W*enter\W*", re.I)
PREVIEW_EVERY = 0.3  # pause between preview passes (a pass itself takes ~0.1-0.3 s)
ENTER_RE = re.compile(r"(?:^|[\s,;:]+)enter[\s.!?,;:]*$", re.IGNORECASE)


def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text + "\n")
    os.replace(tmp, path)


def set_state(state):
    write_atomic(STATE, state)


def send(cmd):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(SOCK)
    except OSError:
        print("dictate daemon not running (start: dictate.sh daemon)", file=sys.stderr)
        set_state("offline")
        return
    s.sendall(cmd.encode())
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


class Dictation:
    def __init__(self, np):
        self.np = np
        self.model = None
        self.ready = threading.Event()  # model loaded
        self.loading = False
        self.gpu = threading.Lock()  # one transcription (or unload) at a time
        self.cmd = threading.Lock()  # start/stop/load/unload are atomic
        self.typing = threading.Lock()  # never run two wtype at once
        self.rec = None
        self.locked = False  # hands-free recording: key release is ignored, next press ends it
        self.last_tap = 0.0  # when the last short tap ended (double-tap detection)
        self.busy = 0  # final passes in flight
        self.position = ""  # where the cursor was left: front | back | "" (unknown)
        self.window = None  # window the position belongs to
        self.last_lang = "en"  # language whisper detected in the last transcription
        self.last_typed = ""  # last dictation, if it was plain text (for "rewrite that" edits)
        self.typed_window, self.typed_at = None, 0.0
        from ask import Asker, SelectionWatch
        self.selection = SelectionWatch()
        self.asker = Asker(np, on_state=lambda: set_state(self.idle_state()),
                           on_text=lambda t: write_atomic(PREVIEW, t),
                           on_auth=lambda note: write_atomic(AUTH, note),
                           get_context=self.context, on_write=self.write_text)
        self.asker.warm()  # load the voice now, so the first answer starts quickly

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
        from faster_whisper import WhisperModel
        try:
            model = WhisperModel(MODEL, device="cuda", compute_type="float16")
        except Exception as e:  # no usable GPU -> CPU fallback
            print(f"CUDA failed ({e}), using CPU", file=sys.stderr, flush=True)
            model = WhisperModel("small", device="cpu", compute_type="int8")
        list(model.transcribe(self.np.zeros(RATE, dtype=self.np.float32), language="en")[0])
        with self.cmd:
            self.model, self.loading = model, False
            self.ready.set()
        print(f"model loaded ({MODEL})", file=sys.stderr, flush=True)
        set_state(self.idle_state())

    def unload(self):
        with self.cmd:
            if not self.model or self.rec or self.busy:
                return
            with self.gpu:
                self.ready.clear()
                self.model = None
        gc.collect()
        print("model unloaded", file=sys.stderr, flush=True)
        set_state(self.idle_state())

    def toggle_model(self):
        if self.asker.cancel():  # a click while answering just stops the answer
            write_atomic(PREVIEW, "")
            set_state(self.idle_state())
            return
        self.unload() if self.model else self.load()

    def transcribe(self, audio, final):
        if not self.ready.wait(timeout=120):
            raise RuntimeError("model did not load")
        with self.gpu:
            segments, info = self.model.transcribe(
                audio, language=LANG, vad_filter=True, condition_on_previous_text=False,
                beam_size=5 if final else 1, without_timestamps=True,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
            self.last_lang = info.language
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
            rec.t0, rec.mode = now, mode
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
        last = ""
        while self.rec is rec:
            time.sleep(PREVIEW_EVERY)
            audio = rec.audio(self.np)
            if len(audio) < RATE * 0.6 or not self.ready.is_set():
                continue
            try:
                text = self.transcribe(audio, final=False)
            except Exception as e:
                print(f"preview: {e}", file=sys.stderr, flush=True)
                continue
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
            if not rec:
                return
            tap = not force and time.time() - rec.t0 < TAP_MAX
            if tap:  # maybe the first half of a double-tap
                self.last_tap = time.time()
            self.locked = False
            self.busy += 1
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
                if question:
                    lang = self.last_lang
                    with self.cmd:
                        self.busy -= 1  # done with the GPU; the answer has its own state
                        ask = "asked"
                    self.asker.ask(question, lang)
            elif not tap and not ask and len(audio) >= RATE * 0.3:  # a tap is a key gesture
                actions, preview = plan(self.transcribe(audio, final=True))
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
    mods = ["-M", "ctrl"] + (["-M", "shift"] if term else [])
    subprocess.run(["wtype", *mods, "-k", "v", "-m", "ctrl"] + (["-m", "shift"] if term else []))
    time.sleep(0.3)  # let the app read the clipboard before it is restored
    if old is not None:
        subprocess.run(["wl-copy"], input=old, timeout=2)


def daemon():
    set_state("loading")
    write_atomic(PREVIEW, "")
    write_atomic(TARGET, "")
    write_atomic(AUTH, "")
    write_atomic(MODE, "type")
    signal.signal(signal.SIGTERM, lambda *_: (set_state("offline"), sys.exit(0)))
    import numpy as np

    d = Dictation(np)
    for p in (SOCK, RECFLAG):
        if os.path.exists(p):
            os.remove(p)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(SOCK)
    os.chmod(SOCK, 0o600)
    srv.listen(8)
    d.load()
    print("dictate daemon listening", file=sys.stderr, flush=True)

    while True:
        conn, _ = srv.accept()
        cmd = conn.recv(64).decode().strip()
        conn.close()
        if cmd == "start":
            d.start()
        elif cmd == "ask":
            d.start("ask")
        elif cmd == "stop":
            threading.Thread(target=d.stop, daemon=True).start()
        elif cmd == "model":
            threading.Thread(target=d.toggle_model, daemon=True).start()
        elif cmd in ("load", "unload"):
            threading.Thread(target=getattr(d, cmd), daemon=True).start()


if __name__ == "__main__":
    cmd = sys.argv[1]
    daemon() if cmd == "daemon" else send(cmd)
