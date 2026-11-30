#!/usr/bin/env bash
# Whip a Claude Code CLI: called by ../keybinds.lua after a whip crack.
#   whip-claude.sh 1   double click: ctrl+b (move the running command to the background),
#                      then ctrl+enter (send the typed message now instead of queueing it)
#   whip-claude.sh 2   triple click: type "faster!" and send it now
# Does nothing unless the focused window is a kitty showing a local Claude Code session
# (so not Claude inside tmux or over ssh).
level=${1:-1}

win=$(hyprctl activewindow -j 2>/dev/null) || exit 0
[ "$(jq -r '.class // empty' <<<"$win")" = kitty ] || exit 0
pid=$(jq -r '.pid // empty' <<<"$win")
[ -n "$pid" ] || exit 0

has_claude() {
    local queue=("$1") p c
    while ((${#queue[@]})); do
        p=${queue[0]}
        queue=("${queue[@]:1}")
        for c in $(pgrep -P "$p"); do
            [ "$(cat "/proc/$c/comm" 2>/dev/null)" = claude ] && return 0
            queue+=("$c")
        done
    done
    return 1
}
has_claude "$pid" || exit 0

# All kitty windows share one process, so the check above only says "some kitty window runs
# claude". Claude Code titles its own window "<status glyph> <topic>" (e.g. "◐ ...", "✳ ..."),
# which a shell, tmux or ssh window doesn't, so require that too.
title=$(jq -r '.title // empty' <<<"$win")
LC_ALL=C.UTF-8
[[ $title == [![:ascii:]]\ * ]] || exit 0

send_now=(-M ctrl -k Return -m ctrl)
if [ "$level" = 2 ]; then
    sleep 0.15 # let the third click's button come back up first
    wtype 'faster!' -s 60 "${send_now[@]}"
else
    wtype -M ctrl -k b -m ctrl -s 80 "${send_now[@]}"
fi
