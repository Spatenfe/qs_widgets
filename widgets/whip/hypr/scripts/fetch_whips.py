#!/usr/bin/env python3
"""Downloads real whip-crack recordings and cuts them into ../sounds/commons: whip-big.wav (a
slap: two crackers going off right after each other), plus six single cracks into ../sounds/commons
(spares; the double-click set is whip-1.wav .. whip-N.wav, made by import_whips.py).
Needs ffmpeg and numpy. Run with the dictation venv:
    ~/.local/share/dictate/.venv/bin/python fetch_whips.py

Sources (Wikimedia Commons):
  Peitschen.ogg   - men (Geislechlepfer) cracking whips, Klausjagen, Kuessnacht, Switzerland.
                    By Basel, public domain.  https://commons.wikimedia.org/wiki/File:Peitschen.ogg
  Whip-sound.ogg  - cattle bull whip crack. By Mike Koenig, CC BY 3.0.
                    https://commons.wikimedia.org/wiki/File:Whip-sound.ogg
(make_whip.py is the older synthesized version; it writes to ../sounds/synth now.)"""
import os
import subprocess
import tempfile
import urllib.request
import wave
import numpy as np

R = 48000
OUT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sounds"))
SPARES = os.path.join(OUT, "commons")
SOURCES = {
    "peitschen": "https://upload.wikimedia.org/wikipedia/commons/3/30/Peitschen.ogg",
    "bullwhip": "https://upload.wikimedia.org/wikipedia/commons/c/c2/Whip-sound.ogg",
}
# single, well separated cracks at the start of Peitschen.ogg (seconds)
SINGLE_CRACKS = [0.79, 1.82, 3.98, 5.13, 6.23]
DOUBLE_CRACK = 7.33  # two crackers ~0.3 s apart


def fetch(tmp, name, url):
    ogg = os.path.join(tmp, name + ".ogg")
    req = urllib.request.Request(url, headers={"User-Agent": "whip-sounds-script/1.0"})
    with urllib.request.urlopen(req) as r, open(ogg, "wb") as f:
        f.write(r.read())
    wav = os.path.join(tmp, name + ".wav")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", ogg, "-ac", "1", "-ar", str(R), wav], check=True)
    with wave.open(wav) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768


def save(name, y, out=OUT):
    y = y / np.max(np.abs(y)) * 0.9
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, name + ".wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(R)
        w.writeframes((y * 32767).astype(np.int16).tobytes())
    print(path, f"{len(y) / R:.2f}s")


def cut(x, onset, pre=0.06, length=0.5, fade=0.2):
    """A clip around the crack at `onset`, aligned on its peak, faded out to hide the crowd."""
    a = int((onset - 0.02) * R)
    peak = a + int(np.argmax(np.abs(x[a:a + int(0.05 * R)])))
    s = peak - int(pre * R)
    y = x[s:s + int(length * R)].copy()
    fi = int(0.01 * R)
    y[:fi] *= np.linspace(0, 1, fi)
    f = int(fade * R)
    y[-f:] *= np.linspace(1, 0, f) ** 2
    return y


def main():
    os.makedirs(OUT, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        p = fetch(tmp, "peitschen", SOURCES["peitschen"])
        b = fetch(tmp, "bullwhip", SOURCES["bullwhip"])

    for i, t in enumerate(SINGLE_CRACKS, 1):
        save(f"whip-{i}", cut(p, t), SPARES)

    # the bull whip: keep the swoosh before the crack, trim silence, soft-clip so it is as loud as the rest
    nz = np.nonzero(np.abs(b) > 0.01)[0]
    y = b[max(0, nz[0] - 480):nz[-1] + 480].copy()
    y = np.tanh(y / np.max(np.abs(y)) * 3) / np.tanh(3)
    f = int(0.05 * R)
    y[-f:] *= np.linspace(1, 0, f)
    save(f"whip-{len(SINGLE_CRACKS) + 1}", y, SPARES)

    save("whip-big", cut(p, DOUBLE_CRACK, length=0.8, fade=0.25), SPARES)


if __name__ == "__main__":
    main()
