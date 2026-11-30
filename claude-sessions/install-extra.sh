#!/usr/bin/env bash
# Installs the Claude Code hook script and merges the hook entries into ~/.claude/settings.json
# (existing settings and hooks are kept; a backup is written first).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
settings="$HOME/.claude/settings.json"

mkdir -p "$HOME/.claude/hooks"
cp "$here/hooks/status-light.sh" "$HOME/.claude/hooks/status-light.sh"
chmod +x "$HOME/.claude/hooks/status-light.sh"
echo "  $HOME/.claude/hooks/status-light.sh"

[ -f "$settings" ] || echo '{}' > "$settings"
if grep -q "status-light.sh" "$settings"; then
    echo "  hooks already present in $settings, not touching it"
    exit 0
fi
cp "$settings" "$settings.bak-$(date +%Y%m%d-%H%M%S)"
# Append our hook groups to each event, keeping any hooks you already have
jq --slurpfile add "$here/hooks/settings-hooks.json" '
    .hooks = reduce ($add[0].hooks | to_entries[]) as $e (.hooks // {};
        .[$e.key] = ((.[$e.key] // []) + $e.value))
' "$settings" > "$settings.tmp" && mv "$settings.tmp" "$settings"
echo "  merged hooks into $settings (restart running Claude Code sessions to pick them up)"
