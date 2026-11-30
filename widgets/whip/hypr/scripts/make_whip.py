#!/usr/bin/env python3
"""Generates the whip cracks for the double-click effect into ../sounds (numpy only):
whip-1.wav .. whip-N.wav are double-click variants (keybinds.lua picks one at random, never the
same twice in a row), whip-big.wav is the bigger slap for a triple click.
Run with the dictation venv: ~/.local/share/dictate/.venv/bin/python make_whip.py
Swap the wav for a real recording any time; keybinds.lua just plays the file."""
import os
import wave
import numpy as np

R = 48000
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sounds", "synth")  # real recordings: fetch_whips.py


def bandpass_sweep(x, f0, f1, q):
    """State-variable band-pass whose centre glides from f0 to f1 (exponentially)."""
    n = len(x)
    fc = f0 * (f1 / f0) ** (np.arange(n) / n)
    f = 2 * np.sin(np.pi * fc / R)
    low = band = 0.0
    out = np.empty(n)
    for i in range(n):
        low += f[i] * band
        high = x[i] - low - band / q
        band += f[i] * high
        out[i] = band
    return out


def highpass(x, fc):
    a = 1 / (1 + 2 * np.pi * fc / R)
    out = np.empty(len(x))
    y = prev = 0.0
    for i, v in enumerate(x):
        y = a * (y + v - prev)
        prev = v
        out[i] = y
    return out



def whip(name, sw, f1, snap_decay, body_decay, thump_f, thump_gain, tail_gain, drive,
         seed=7, double=0.0, double_gain=0.0, echo=0.0, echo_gain=0.0):
    """double: a second, smaller crack this many seconds after the first (lash flicking back);
    echo: a slap-back reflection of the crack this many seconds later."""
    rng = np.random.default_rng(seed)
    # the lash cutting through the air: noise whose pitch and loudness rise towards the crack
    n = int(R * sw)
    t = np.arange(n) / n
    swoosh = bandpass_sweep(rng.standard_normal(n), 500, f1, 2.5) * t ** 3.0
    swoosh /= np.max(np.abs(swoosh))

    # the crack: a very short bright burst, a body thump, and a little air after it
    m = int(R * 0.6)
    tc = np.arange(m) / R
    noise = rng.standard_normal(m)
    snap = highpass(noise, 2500) * np.exp(-tc * snap_decay)
    body = highpass(noise, 500) * np.exp(-tc * body_decay) * 0.45
    thump = np.sin(2 * np.pi * (thump_f * tc - 300 * tc ** 2).clip(0)) * np.exp(-tc * 45) * thump_gain
    tail = bandpass_sweep(rng.standard_normal(m), 3000, 900, 1.2) * np.exp(-tc * 11) * tail_gain
    crack = snap + body + thump + tail
    crack /= np.max(np.abs(crack))
    if double:
        d = int(R * double)
        crack[d:] += crack[:m - d] * double_gain
    if echo:
        d = int(R * echo)
        crack[d:] += highpass(crack[:m - d], 1200) * echo_gain
    crack /= np.max(np.abs(crack))

    out = np.zeros(n + m)
    out[:n] += swoosh * 0.28
    out[n:] += crack
    out = np.tanh(out * drive)  # a bit of bite
    out = out / np.max(np.abs(out)) * 0.85
    out = out[:n + int(np.max(np.nonzero(np.abs(out[n:]) > 0.002))) + 1]

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name + ".wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(R)
        w.writeframes((out * 32767).astype(np.int16).tobytes())
    print(os.path.normpath(path), f"{len(out) / R:.2f}s")


# double-click variants
whip("whip-1", 0.12, 9000, 170, 60, 240, 0.25, 0.03, 2.2, seed=11)   # short, sharp, bright snap
whip("whip-2", 0.22, 5000, 80, 26, 150, 0.85, 0.08, 1.8, seed=23)    # long wind-up, heavy leather
whip("whip-3", 0.15, 7500, 130, 45, 200, 0.4, 0.05, 2.0, seed=37,
     double=0.075, double_gain=0.55)                                  # crack-crack (flick back)
whip("whip-4", 0.18, 7000, 120, 40, 170, 0.5, 0.06, 2.4, seed=53,
     echo=0.13, echo_gain=0.35)                                       # crack with a slap-back echo
# triple click: longer wind-up, heavier and longer crack, more thump and air, driven harder
whip("whip-big", 0.26, 8000, 60, 20, 130, 1.0, 0.16, 3.2, seed=7)
