#!/usr/bin/env bash
# Install one or more widgets into an illogical-impulse setup.
#   ./install.sh ubahn claude-usage          # any subset of widgets/*
#   ./install.sh --list
# Each widget folder is copied by convention:
#   bar/        -> $II_DIR/modules/ii/bar/
#   services/   -> $II_DIR/services/
#   scripts/    -> $II_DIR/scripts/            (subfolders kept)
#   ii-config/  -> ~/.config/illogical-impulse/
#   hypr/       -> ~/.config/hypr/custom/      (subfolders kept)
#   install-extra.sh, if present, runs afterwards (e.g. Claude Code hooks).
# Not installed: snippets/ (paste into your own config), docs/, README.md.
# The bar layout is never edited: each widget README has the BarContent.qml snippet.
# Any existing file that differs is backed up as <file>.bak-<timestamp> first.
set -euo pipefail

repo="$(cd "$(dirname "$0")" && pwd)"
ii="${II_DIR:-$HOME/.config/quickshell/ii}"
iicfg="${II_CONFIG_DIR:-$HOME/.config/illogical-impulse}"
hypr="${HYPR_CUSTOM_DIR:-$HOME/.config/hypr/custom}"
stamp="$(date +%Y%m%d-%H%M%S)"

list() { for d in "$repo"/widgets/*/; do echo "  $(basename "$d")"; done; }
if [ $# -eq 0 ] || [ "$1" = "--list" ] || [ "$1" = "-h" ]; then
    echo "usage: $0 <widget>..."; echo "widgets:"; list; exit 0
fi
[ -d "$ii/modules/ii/bar" ] && [ -d "$ii/services" ] || { echo "illogical-impulse config not found at $ii (set II_DIR)"; exit 1; }

# copy_tree <src dir> <dst dir>: copy every file, keeping relative paths and modes
copy_tree() {
    local src="$1" dst="$2" f rel
    [ -d "$src" ] || return 0
    while IFS= read -r -d '' f; do
        rel="${f#"$src"/}"
        mkdir -p "$dst/$(dirname "$rel")"
        if [ -e "$dst/$rel" ] && ! cmp -s "$f" "$dst/$rel"; then cp -p "$dst/$rel" "$dst/$rel.bak-$stamp"; fi
        cp -p "$f" "$dst/$rel"
        echo "  $dst/$rel"
    done < <(find "$src" -type f -not -name '__pycache__' -not -path '*/__pycache__/*' -print0)
}

for w in "$@"; do
    w="${w%/}"; w="${w#widgets/}"
    dir="$repo/widgets/$w"
    [ -d "$dir" ] || { echo "unknown widget: $w (try --list)"; exit 1; }
    echo "== $w"
    copy_tree "$dir/bar" "$ii/modules/ii/bar"
    copy_tree "$dir/services" "$ii/services"
    copy_tree "$dir/scripts" "$ii/scripts"
    copy_tree "$dir/ii-config" "$iicfg"
    copy_tree "$dir/hypr" "$hypr"
    if [ -x "$dir/install-extra.sh" ]; then "$dir/install-extra.sh"; fi
    [ -d "$dir/snippets" ] && echo "  -> paste $dir/snippets/* into your Hyprland config (see README)"
done
echo "Done. Add the widgets to $ii/modules/ii/bar/BarContent.qml (snippets in each README)."
