#!/usr/bin/env bash
# Wrapper for dictate.py: dictate.sh daemon|start|ask|stop|model|load|unload
# The rec flag is set/cleared here, synchronously, so a quick tap can't leave a recording
# running: if "stop" overtakes "start", the daemon sees no flag and ignores the late start.
# "stop" exits immediately when nothing is recording.
FLAG="${XDG_RUNTIME_DIR:-/tmp/dictate-$UID}/dictate.rec"
case "$1" in
    start|ask) : > "$FLAG" ;;
    stop) [ -f "$FLAG" ] || exit 0; rm -f "$FLAG" ;;
esac
VENV="$HOME/.local/share/dictate/.venv"
# CUDA libraries shipped as pip wheels
for d in "$VENV"/lib/python3*/site-packages/nvidia/{cublas,cudnn}/lib; do
    LD_LIBRARY_PATH="$d${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
done
export LD_LIBRARY_PATH
# Hyprland starts the daemon with a bare PATH; the claude / gemini / codex CLIs live in these
export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:$HOME/.cargo/bin:$PATH"
exec "$VENV/bin/python" "$(dirname "$(readlink -f "$0")")/dictate.py" "$@"
