# Claude Code session light

A small light in the bar for your running Claude Code sessions:

| Colour | Meaning |
|---|---|
| accent colour, slow breathing | working |
| amber, fast pulse | waiting for your approval |
| green | finished, waiting for your next prompt |

With more than one session the count is shown next to the light, and the most urgent state wins
(waiting > done > working). Hover lists every session with its directory; **click jumps to the
window of the most urgent session**. The light hides itself when no session is running.

## How it works
Claude Code [hooks](https://docs.claude.com/en/docs/claude-code/hooks) call `status-light.sh`,
which writes one small JSON file per session to `$XDG_RUNTIME_DIR/claude-status/`
(state, directory, claude PID, Hyprland window address). The Quickshell service reads that
folder once a second and drops sessions whose process has exited.

| Hook | State |
|---|---|
| `UserPromptSubmit`, `PostToolUse` | working |
| `Notification` (except the idle reminder) | waiting |
| `Stop` | done |
| `SessionEnd` | removed |

## Requirements
- [illogical-impulse](https://github.com/end-4/dots-hyprland) Quickshell config (`~/.config/quickshell/ii`)
- Hyprland (for finding and focusing the terminal window). The focus call uses the Lua
  dispatcher syntax, `hl.dsp.focus({window = "address:..."})`; on a hyprlang-config Hyprland
  change `focusSession()` in `services/ClaudeSessions.qml` to `Hyprland.dispatch(\`focuswindow address:${session.window}\`)`.
- Claude Code, `jq`

## Files
| File | Goes to |
|---|---|
| `bar/ClaudeSessionLight.qml` | `modules/ii/bar/` |
| `services/ClaudeSessions.qml` | `services/` |
| `hooks/status-light.sh` | `~/.claude/hooks/` |
| `hooks/settings-hooks.json` | merged into `~/.claude/settings.json` |

## Install
```bash
./install.sh claude-sessions
```
This also copies the hook script and merges the hook entries into `~/.claude/settings.json`
(a backup is made; your existing hooks are kept; skipped if already installed).
Restart running Claude Code sessions afterwards.

Then add it to `modules/ii/bar/BarContent.qml`:
```qml
BarGroup {
    Layout.alignment: Qt.AlignVCenter
    ClaudeSessionLight {
        visible: ClaudeSessions.sessions.length > 0
    }
}
```
Pairs well with [claude-usage](../claude-usage) in the same `BarGroup`.
