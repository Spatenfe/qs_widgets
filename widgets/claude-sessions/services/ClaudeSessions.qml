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
    // Most urgent first; within a state, the one that has been waiting longest first
    readonly property list<var> sortedSessions: {
        const order = ["waiting", "done", "working"];
        return [...sessions].sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state) || since(a) - since(b));
    }
    readonly property var mostUrgent: sortedSessions.length > 0 ? sortedSessions[0] : null
    property real now: Date.now()

    // When the session entered its current state (s); older hook versions only wrote `time`
    function since(session) {
        return session?.since ?? session?.time ?? 0;
    }

    function formatAgo(session) {
        const s = Math.max(0, Math.round(now / 1000 - since(session)));
        if (s < 60) return `${s}s`;
        const m = Math.floor(s / 60);
        if (m < 60) return `${m}m`;
        return `${Math.floor(m / 60)}h ${m % 60}m`;
    }

    function projectName(session) {
        const cwd = (session?.cwd ?? "").replace(/\/+$/, "");
        if (cwd === "" || cwd === Quickshell.env("HOME")) return "~";
        const parts = cwd.split("/").filter(p => p);
        return parts.length > 0 ? parts[parts.length - 1] : "/";
    }

    function focusSession(session) {
        if (session?.window)
            Hyprland.dispatch(`hl.dsp.focus({window = "address:${session.window}"})`);
    }

    function focusMostUrgent() {
        focusSession(mostUrgent);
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
        onTriggered: {
            root.now = Date.now();
            if (!reader.running) reader.running = true;
        }
    }
}
