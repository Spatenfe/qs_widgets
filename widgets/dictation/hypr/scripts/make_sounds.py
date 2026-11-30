#!/usr/bin/env python3
"""Generates the 'done' chimes for ask mode into ~/.local/share/dictate/sounds (numpy only)."""
import os
import wave
import numpy as np

R = 48000
OUT = os.path.expanduser("~/.local/share/dictate/sounds")


def tone(f, dur, decay, partials=((1, 1.0),), attack=0.004):
    t = np.arange(int(R * dur)) / R
    s = sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * decay * m ** 0.5) for m, a in partials)
    return s * np.minimum(1, t / attack)


def seq(*parts):  # (start seconds, signal)
    n = max(int(st * R) + len(x) for st, x in parts)
    out = np.zeros(n)
    for st, x in parts:
        out[int(st * R):int(st * R) + len(x)] += x
    return out


def save(name, x, gain=0.35):
    x = x / np.max(np.abs(x)) * gain
    with wave.open(os.path.join(OUT, name + ".wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(R)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


soft = ((1, 1.0), (2, 0.25), (3, 0.08))
save("1-chime", seq((0, tone(659.3, 0.6, 7, soft)), (0.11, tone(880, 0.9, 5, soft))))
save("2-bell", tone(880, 1.4, 3.5, ((1, 1.0), (2.76, 0.45), (5.4, 0.2), (8.93, 0.08))))
t = np.arange(int(R * 0.09)) / R
save("3-pop", np.sin(2 * np.pi * np.cumsum(300 + 900 * (t / t[-1]) ** 0.5) / R) * np.exp(-t * 35)
     * np.minimum(1, t / 0.002), gain=0.3)
save("4-glass", seq((0, tone(1760, 0.8, 6, ((1, 1.0), (1.5, 0.35), (2.0, 0.15)))),), gain=0.25)
mar = ((1, 1.0), (4, 0.3), (10, 0.05))
save("5-marimba", seq((0, tone(1046.5, 0.35, 14, mar)), (0.07, tone(1318.5, 0.35, 14, mar)),
                      (0.14, tone(1568, 0.5, 11, mar))))
