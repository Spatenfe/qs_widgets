#!/usr/bin/env bash
# One-time setup for push-to-talk dictation + the voice assistant (see the dictation widget README).
# Builds ~/.local/share/dictate: Python venv, voice models, chime sounds. Safe to re-run.
set -euo pipefail

BASE="$HOME/.local/share/dictate"
VENV="$BASE/.venv"
VOICES="$BASE/voices"
HERE="$(dirname "$(readlink -f "$0")")"

need() { command -v "$1" >/dev/null || { echo "missing: $1 ($2)" >&2; MISSING=1; }; }
MISSING=0
need uv "python package manager: pacman -S uv"
need pw-cat "pipewire: recording/playback"
need ffmpeg "ffmpeg: saves the audio of notes recordings (Opus)"
need wtype "typing into windows"
need wl-copy "wl-clipboard"
need grim "screenshots"
need pdftotext "reading PDFs open in Firefox: pacman -S poppler"
need hyprctl "Hyprland"
need qs "quickshell (bar + overlay)"
need claude "Claude Code CLI, logged in (claude auth login)"
need firefox "pull-up feature (optional)"
[ "$MISSING" = 0 ] || echo "install the missing tools above; continuing with the rest" >&2

mkdir -p "$BASE/ask" "$BASE/backups" "$BASE/sounds" "$VOICES"

echo "== python venv ($VENV)"
[ -x "$VENV/bin/python" ] || uv venv -p 3.12 "$VENV"
uv pip install -p "$VENV/bin/python" \
    faster-whisper "onnx-asr[hub]" lz4 cramjam kokoro-onnx piper-tts onnxruntime pillow markdown sherpa-onnx
# Speech-to-text by hardware (dictate.py, DICTATE_ENGINE=auto): NVIDIA card -> Whisper on CUDA
# (needs these libraries); otherwise Parakeet on the CPU (fetched here, ~0.6 GB, so the first
# dictation doesn't wait for the download)
if lspci 2>/dev/null | grep -qi 'nvidia'; then
    uv pip install -p "$VENV/bin/python" nvidia-cublas-cu12 nvidia-cudnn-cu12
else
    echo "== speech model (Parakeet, CPU)"
    "$VENV/bin/python" -c "import onnx_asr; onnx_asr.load_model('nemo-parakeet-tdt-0.6b-v2', quantization='int8')"
fi

echo "== speaker models (notes: who is speaking)"
MODELS="$HOME/.local/share/dictate/models"
mkdir -p "$MODELS"
SO=https://github.com/k2-fsa/sherpa-onnx/releases/download
[ -s "$MODELS/silero_vad.onnx" ] || curl -fL --progress-bar -o "$MODELS/silero_vad.onnx" "$SO/asr-models/silero_vad.onnx"
[ -s "$MODELS/wespeaker_en_voxceleb_resnet34_LM.onnx" ] || curl -fL --progress-bar \
    -o "$MODELS/wespeaker_en_voxceleb_resnet34_LM.onnx" "$SO/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx"

echo "== voices ($VOICES)"
get() { [ -s "$VOICES/$1" ] || curl -fL --progress-bar -o "$VOICES/$1" "$2"; }
KO=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
get kokoro-v1.0.int8.onnx "$KO/kokoro-v1.0.int8.onnx"
get voices-v1.0.bin "$KO/voices-v1.0.bin"
HF=https://huggingface.co/rhasspy/piper-voices/resolve/main/de/de_DE/thorsten/high
get de_DE-thorsten-high.onnx "$HF/de_DE-thorsten-high.onnx"
get de_DE-thorsten-high.onnx.json "$HF/de_DE-thorsten-high.onnx.json"

echo "== chime sounds"
"$VENV/bin/python" "$HERE/make_sounds.py"

echo "done. Start: Hyprland autostarts it (custom/execs.lua), or run:"
echo "  setsid -f $HERE/dictate.sh daemon; setsid -f qs -p $HOME/.config/hypr/custom/overlay"
