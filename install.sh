#!/usr/bin/env bash
# Install one or more widgets into an illogical-impulse Quickshell config.
#   ./install.sh claude-usage claude-sessions
#   II_DIR=/path/to/quickshell/ii ./install.sh claude-usage
# Copies <widget>/bar/*.qml -> $II_DIR/modules/ii/bar/ and <widget>/services/*.qml -> $II_DIR/services/.
# Widget-specific extras (hooks, scripts) are handled by <widget>/install-extra.sh if present.
# Nothing is added to the bar automatically: see each widget's README for the BarContent.qml snippet.
set -euo pipefail

repo="$(cd "$(dirname "$0")" && pwd)"
ii="${II_DIR:-$HOME/.config/quickshell/ii}"

if [ $# -eq 0 ]; then
    echo "usage: $0 <widget>..."
    echo "widgets:"; for d in "$repo"/*/; do [ -f "$d/README.md" ] && echo "  $(basename "$d")"; done
    exit 1
fi
[ -d "$ii/modules/ii/bar" ] && [ -d "$ii/services" ] || { echo "illogical-impulse config not found at $ii (set II_DIR)"; exit 1; }

copy() { # copy src into dir, backing up an existing different file
    local src="$1" dst="$2/$(basename "$1")"
    if [ -e "$dst" ] && ! cmp -s "$src" "$dst"; then cp "$dst" "$dst.bak-$(date +%Y%m%d-%H%M%S)"; fi
    cp "$src" "$dst"; echo "  $dst"
}

for w in "$@"; do
    w="${w%/}"
    [ -d "$repo/$w" ] || { echo "unknown widget: $w"; exit 1; }
    echo "== $w"
    for f in "$repo/$w"/bar/*.qml; do [ -e "$f" ] && copy "$f" "$ii/modules/ii/bar"; done
    for f in "$repo/$w"/services/*.qml; do [ -e "$f" ] && copy "$f" "$ii/services"; done
    [ -x "$repo/$w/install-extra.sh" ] && "$repo/$w/install-extra.sh"
done
echo "Done. Add the widgets to modules/ii/bar/BarContent.qml (see the READMEs); Quickshell reloads on save."
