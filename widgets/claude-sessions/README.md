# Claude Code session lights

One light per running Claude Code session in the bar, so you see at a glance which ones need you.

![Demo](docs/demo.gif)

*Demo: one real session plus three demo sessions, added one by one to show the three states.*

| Light | Meaning |
|---|---|
| amber with a ripple | **needs you**: waiting for your approval |
| green | **done**: finished, waiting for your next prompt |
| accent colour, small and breathing | **working** |

Lights are sorted most urgent first (needs you → done → working; within a state, longest waiting
first). Up to six are shown, then `+n`. The widget hides itself when no session is running.

**Click** jumps to the window of the most urgent session.

**Popup:** counts per state in the header, then one row per session: the project folder name,
its parent path, the state, and **how long it has been in that state** (`waiting 3m`). The most
urgent session is highlighted, and the footer says where a click will take you.

## How it works
Claude Code [hooks](https://docs.claude.com/en/docs/claude-code/hooks) call `status-light.sh`,
which writes one small JSON file per session to `$XDG_RUNTIME_DIR/claude-status/`:
state, directory, claude PID, Hyprland window address, and `since` (when it entered this state;
it is kept while the state doesn't change). The Quickshell service reads that folder once a
second and drops sessions whose process has exited.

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

## Settings
In `bar/ClaudeSessionLight.qml`: `maxLights` (6) and the three state colours.
