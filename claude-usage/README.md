# Claude usage

A ring in the bar showing how much of your Claude plan's **5-hour session** allowance is left.
It turns red when either the session or the weekly allowance drops to 20% or below.
Hover for the popup with both limits and when they reset; click to refresh.

It uses the same usage endpoint as Claude Code's `/usage` command, authenticated with the OAuth
token Claude Code keeps in `~/.claude/.credentials.json`. The token is never written anywhere else.
Claude Code refreshes the token itself; if it has expired the ring is dimmed and the popup says why,
until you run Claude Code again. Polls every 2 minutes.

## Requirements
- [illogical-impulse](https://github.com/end-4/dots-hyprland) Quickshell config (`~/.config/quickshell/ii`)
- Claude Code, logged in with a Claude subscription (Pro/Max), not an API key
- `jq`, `curl`

## Files
| File | Goes to |
|---|---|
| `bar/ClaudeUsageIndicator.qml` | `modules/ii/bar/` |
| `bar/ClaudeUsagePopup.qml` | `modules/ii/bar/` |
| `services/ClaudeUsage.qml` | `services/` |

## Install
```bash
./install.sh claude-usage
```
Then add it to `modules/ii/bar/BarContent.qml` wherever you like, e.g.:
```qml
BarGroup {
    Layout.alignment: Qt.AlignVCenter
    ClaudeUsageIndicator {}
}
```

## Settings
In `services/ClaudeUsage.qml`: `fetchInterval` (default 2 min).
In `bar/ClaudeUsageIndicator.qml`: the red threshold (`<= 0.2`).

> The usage endpoint is not a documented public API, so it may change without notice.
