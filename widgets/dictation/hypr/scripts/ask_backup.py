#!/usr/bin/env python3
"""PreToolUse hook for the voice assistant (ask.py): back up a file before Edit/Write changes it.

Copies go to ~/.local/share/dictate/backups/<YYYY-mm-dd>/<HHMMSS>_<path with / as %>, so every
change can be undone by copying the file back. New files (nothing to back up) are only logged.
Always allows the tool call (exit 0); a failed backup blocks it (exit 2) so nothing is changed
without a copy.
"""
import json
import os
import shutil
import sys
import time

BACKUPS = os.path.expanduser("~/.local/share/dictate/backups")
LOG = os.path.join(BACKUPS, "changes.log")

try:
    event = json.load(sys.stdin)
    path = os.path.abspath(os.path.expanduser(event.get("tool_input", {}).get("file_path", "")))
    tool = event.get("tool_name", "?")
    day = os.path.join(BACKUPS, time.strftime("%Y-%m-%d"))
    os.makedirs(day, exist_ok=True)
    note = "new file"
    if os.path.isfile(path):
        dest = os.path.join(day, time.strftime("%H%M%S_") + path.strip("/").replace("/", "%"))
        shutil.copy2(path, dest)
        note = "backup " + dest
    with open(LOG, "a") as f:
        f.write(f"{time.strftime('%F %T')}  {tool:5}  {path}  ({note})\n")
except Exception as e:  # no backup -> no change
    print(f"backup failed, not changing the file: {e}", file=sys.stderr)
    sys.exit(2)
