pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland

/**
 * Tracks running Claude Code sessions via the state files written by
 * ~/.claude/hooks/status-light.sh (one JSON file per session in $XDG_RUNTIME_DIR/claude-status).
 */
Singleton {
    id: root

    property list<var> sessions: []
    readonly property int waitingCount: sessions.filter(s => s.state === "waiting").length
    readonly property int workingCount: sessions.filter(s => s.state === "working").length
    readonly property int doneCount: sessions.filter(s => s.state === "done").length
    // Most urgent state across all sessions: waiting > done > working
    readonly property string state: waitingCount > 0 ? "waiting" : doneCount > 0 ? "done" : workingCount > 0 ? "working" : "none"

    function focusSession(session) {
        if (session?.window)
            Hyprland.dispatch(`hl.dsp.focus({window = "address:${session.window}"})`);
    }

    function focusMostUrgent() {
        const order = ["waiting", "done", "working"];
        const sorted = [...sessions].sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state) || b.time - a.time);
        if (sorted.length > 0) focusSession(sorted[0]);
    }

    Process {
        id: reader
        // Emit sessions whose claude process is still alive; clean up stale files
        command: ["bash", "-c", `
            dir="\${XDG_RUNTIME_DIR:-/tmp}/claude-status"
            for f in "$dir"/*.json; do
                [ -e "$f" ] || continue
                pid=$(jq -r .pid "$f" 2>/dev/null)
                if [ -n "$pid" ] && [ -d "/proc/$pid" ]; then cat "$f"; else rm -f "$f"; fi
            done | jq -cs .
        `]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    root.sessions = JSON.parse(text || "[]");
                } catch (e) {
                    console.error(`[ClaudeSessions] ${e.message}`);
                }
            }
        }
    }

    Timer {
        running: true
        repeat: true
        interval: 1000
        triggeredOnStart: true
        onTriggered: if (!reader.running) reader.running = true
    }
}
