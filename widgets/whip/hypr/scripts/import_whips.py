#!/usr/bin/env python3
"""Turns any audio files into the double-click whip sounds: ../sounds/whip-1.wav .. whip-N.wav
(keybinds.lua picks one at random, never the same twice in a row; reload Hyprland afterwards).
Each file is decoded with ffmpeg, the silence before and after the crack is cut (so it lands right
on the click) and all of them are brought to the same loudness. Old whip-N.wav beyond N are removed.
    ~/.local/share/dictate/.venv/bin/python import_whips.py ~/Downloads/*whip*.mp3
The triple-click slap (../sounds/whip-big.wav) is two of them back to back:
    ~/.local/share/dictate/.venv/bin/python import_whips.py --big FIRST SECOND
Current set: Universfield whip cracks from Pixabay (Pixabay Content License);
whip-big = universfield-whip-snap-242215.mp3 + universfield-whip-crack-252032.mp3."""
import glob
import os
import subprocess
import sys
import wave
import numpy as np

R = 48000
OUT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sounds"))
TARGET_RMS = 0.12   # loudness of the active part
PEAK = 0.95


def decode(path):
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ac", "1", "-ar", str(R),
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.int16) / 32768


def prepare(x):
    peak = np.max(np.abs(x))
    loud = np.nonzero(np.abs(x) > peak * 0.02)[0]           # about -34 dB below the peak
    s = max(0, loud[0] - int(0.003 * R))
    e = min(len(x), loud[-1] + int(0.03 * R))
    y = x[s:e].copy()
    fi, fo = int(0.002 * R), int(0.03 * R)
    y[:fi] *= np.linspace(0, 1, fi)
    y[-fo:] *= np.linspace(1, 0, fo)
    active = y[np.abs(y) > peak * 0.02]
    y *= TARGET_RMS / np.sqrt(np.mean(active ** 2))
    if np.max(np.abs(y)) > PEAK:                              # soft-limit instead of clipping
        y = PEAK * np.tanh(y / PEAK)
    return y


def write(dst, y, src):
    with wave.open(dst, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(R)
        w.writeframes((y * 32767).astype(np.int16).tobytes())
    print(f"{dst}  {len(y) / R:.2f}s  <- {src}")


def make_big(first, second, gap=0.16, second_gain=0.85):
    """The triple-click slap: `first`, then `second` cracking `gap` s after it (peak to peak),
    a bit louder than a single crack (keybinds.lua also plays it louder)."""
    a, b = prepare(decode(first)), prepare(decode(second))
    pa, pb = int(np.argmax(np.abs(a))), int(np.argmax(np.abs(b)))
    off = max(0, pa + int(gap * R) - pb)
    y = np.zeros(max(len(a), off + len(b)))
    y[:len(a)] += a
    y[off:off + len(b)] += b * second_gain
    y *= 1.3
    y = PEAK * np.tanh(y / PEAK)
    write(os.path.join(OUT, "whip-big.wav"), y, f"{os.path.basename(first)} + {os.path.basename(second)}")


def main(paths):
    if len(paths) == 3 and paths[0] == "--big":
        return make_big(paths[1], paths[2])
    if not paths:
        sys.exit(__doc__)
    os.makedirs(OUT, exist_ok=True)
    for i, p in enumerate(sorted(paths), 1):
        y = prepare(decode(p))
        write(os.path.join(OUT, f"whip-{i}.wav"), y, os.path.basename(p))
    for old in glob.glob(os.path.join(OUT, "whip-*.wav")):
        n = os.path.basename(old)[5:-4]
        if n.isdigit() and int(n) > len(paths):
            os.remove(old)
            print("removed", old)


if __name__ == "__main__":
    main(sys.argv[1:])
