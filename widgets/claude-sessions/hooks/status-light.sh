#!/usr/bin/env bash
# Writes per-session Claude Code state for the Quickshell status light.
# Usage (from hooks): status-light.sh <working|waiting|done|end>   (hook JSON on stdin)
state="$1"
dir="${XDG_RUNTIME_DIR:-/tmp}/claude-status"
mkdir -p "$dir"
input=$(cat)
sid=$(jq -r '.session_id // empty' <<<"$input")
[ -z "$sid" ] && exit 0
file="$dir/$sid.json"

if [ "$state" = "end" ]; then rm -f "$file"; exit 0; fi

# Idle reminders ("waiting for your input" after a finished turn) are not a request for approval
if [ "$state" = "waiting" ] && [ "$(jq -r '.notification_type // empty' <<<"$input")" = "idle_prompt" ]; then
    exit 0
fi

# Find the claude process and the Hyprland window it lives in (only once per session)
now=$(date +%s)
since=$now  # when the session entered its current state (kept while the state doesn't change)
if [ -f "$file" ]; then
    pid=$(jq -r '.pid' "$file"); window=$(jq -r '.window' "$file")
    if [ "$(jq -r '.state' "$file")" = "$state" ]; then
        since=$(jq -r '.since // .time // empty' "$file"); [ -n "$since" ] || since=$now
    fi
else
    pid=""; window=""
    clients=$(hyprctl clients -j 2>/dev/null | jq -r '.[] | "\(.pid) \(.address)"')
    p=$PPID
    while [ -n "$p" ] && [ "$p" -gt 1 ]; do
        comm=$(cat /proc/$p/comm 2>/dev/null)
        [ -z "$pid" ] && [[ "$comm" == claude* ]] && pid=$p
        addr=$(awk -v p="$p" '$1==p {print $2; exit}' <<<"$clients")
        if [ -n "$addr" ]; then window=$addr; break; fi
        p=$(awk '{print $4}' /proc/$p/stat 2>/dev/null)
    done
    [ -z "$pid" ] && pid=$PPID
fi

cwd=$(jq -r '.cwd // empty' <<<"$input")
jq -n --arg state "$state" --arg cwd "$cwd" --arg window "$window" --argjson pid "$pid" \
    --argjson time "$now" --argjson since "$since" \
    '{state:$state, cwd:$cwd, window:$window, pid:$pid, time:$time, since:$since}' > "$file.tmp" && mv "$file.tmp" "$file"
