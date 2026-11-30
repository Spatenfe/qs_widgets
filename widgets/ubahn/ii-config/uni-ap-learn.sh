#!/usr/bin/env bash
# Prints whether we're connected to a known university access point ("1"/"0").
#   --learn : unconditionally add all visible eduroam APs (run this once in a new building)
# When connected to a known AP, visible eduroam neighbours are learned automatically.
list="$HOME/.config/illogical-impulse/uni-access-points.txt"
touch "$list"
scan=$(nmcli -t -f active,ssid,bssid dev wifi list 2>/dev/null | sed 's/\\:/-/g')
current=$(awk -F: '$1=="yes" && $2=="eduroam" {print $3}' <<<"$scan" | tr - :)
visible=$(awk -F: '$2=="eduroam" {print $3}' <<<"$scan" | tr - :)

if [ "$1" = "--learn" ] || { [ -n "$current" ] && grep -qxF "$current" "$list"; }; then
    { cat "$list"; echo "$visible"; } | grep -E '^([0-9A-F]{2}:){5}[0-9A-F]{2}$' | sort -u > "$list.tmp" && mv "$list.tmp" "$list"
fi

if [ -n "$current" ] && grep -qxF "$current" "$list"; then echo 1; else echo 0; fi
