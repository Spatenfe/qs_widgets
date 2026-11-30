#!/usr/bin/env bash
# Prints the unix timestamp (seconds) of today's first successful eduroam connection, or 0.
journalctl -u NetworkManager --since today -o short-unix --no-pager 2>/dev/null \
    | awk '/Connected to wireless network "eduroam"/ { split($1, t, "."); print t[1]; found=1; exit }
           END { if (!found) print 0 }'
