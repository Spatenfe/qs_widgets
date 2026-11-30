# Claude usage

How much of your Claude plan is left, at a glance, and whether you're on pace to run out before it resets.

![Demo](docs/demo.gif)

**Bar:** a ring for the **5-hour session** allowance left, the session % next to it, and a thin
line underneath for the **weekly** allowance left. Ring and line go green → amber (≤ 25 %) →
red (≤ 10 %). Dimmed while the data is stale. Click to refresh.

**Popup:** a status chip (*Plenty left* / *Running low* / *Limit reached*) and one card per limit:
session, week, and per-model weekly limits when your plan has them (e.g. *Week · Opus*). Each card shows:

- the % left, coloured by level
- a bar that fills with what's **used**, and a tick for **how much of the window has passed**.
  A fill beyond the tick means you're using it faster than it resets.
- when it resets (`20:40 · in 2h 10m`)
- your pace: *on pace*, or *out at 17:20* if you'll hit the limit before the reset at the current rate

The footer shows how old the data is, and the last error if a fetch failed.

## How it works
It uses the same usage endpoint as Claude Code's `/usage` command, authenticated with the OAuth
token Claude Code keeps in `~/.claude/.credentials.json`. The token is only sent to `api.anthropic.com`;
Claude Code refreshes it itself.

- Polls every 5 minutes, plus once right after a limit resets.
- The last good result is kept: a failed fetch only marks the data stale instead of blanking the widget.
- Rate-limited fetches back off (doubling, up to 16 minutes).
- Results are cached in `~/.cache/quickshell/claude-usage.json`, so a Quickshell reload shows them
  immediately and doesn't refetch if they're less than 5 minutes old.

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
- `services/ClaudeUsage.qml`: `fetchInterval` (5 min), `maxBackoff` (16 min), and `knownLimits`
  (labels and icons per limit).
- `bar/ClaudeUsageIndicator.qml` / `ClaudeUsagePopup.qml`: `levelColor()` for the amber/red thresholds.

> The usage endpoint is not a documented public API, so it may change without notice.
