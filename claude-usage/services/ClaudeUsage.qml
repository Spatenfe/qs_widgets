pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io

/**
 * Polls the Claude plan usage limits (same endpoint Claude Code's /usage uses),
 * authenticating with the OAuth token Claude Code stores in ~/.claude/.credentials.json.
 * The token is refreshed by Claude Code itself; if it has expired, `available` goes false
 * until Claude Code is run again.
 */
Singleton {
    id: root

    readonly property int fetchInterval: 2 * 60 * 1000

    property bool available: false
    property string error: ""
    // Fractions in [0, 1]
    property real sessionUsed: 0
    property real weeklyUsed: 0
    property real sessionRemaining: 1 - sessionUsed
    property real weeklyRemaining: 1 - weeklyUsed
    property var sessionResetsAt: null
    property var weeklyResetsAt: null
    property date lastUpdated

    function formatReset(resetsAt) {
        if (!resetsAt) return "--";
        const diffMin = Math.max(0, Math.round((resetsAt.getTime() - Date.now()) / 60000));
        const d = Math.floor(diffMin / 1440), h = Math.floor((diffMin % 1440) / 60), m = diffMin % 60;
        if (d > 0) return `${d}d ${h}h`;
        if (h > 0) return `${h}h ${m}m`;
        return `${m}m`;
    }

    function getData() {
        if (!fetcher.running) fetcher.running = true;
    }

    Process {
        id: fetcher
        command: ["bash", "-c", `
            token=$(jq -r '.claudeAiOauth.accessToken // empty' "$HOME/.claude/.credentials.json" 2>/dev/null)
            [ -z "$token" ] && { echo '{"error":"not logged in"}'; exit 0; }
            curl -s -m 15 https://api.anthropic.com/api/oauth/usage \\
                -H "Authorization: Bearer $token" \\
                -H "anthropic-beta: oauth-2025-04-20" \\
                -H "Content-Type: application/json"
        `]
        stdout: StdioCollector {
            onStreamFinished: {
                if (text.length === 0) {
                    root.available = false;
                    root.error = "no response";
                    return;
                }
                try {
                    const data = JSON.parse(text);
                    if (!data.five_hour) {
                        root.available = false;
                        root.error = data.error?.message ?? data.error ?? "unexpected response";
                        return;
                    }
                    root.sessionUsed = (data.five_hour.utilization ?? 0) / 100;
                    root.weeklyUsed = (data.seven_day?.utilization ?? 0) / 100;
                    root.sessionResetsAt = data.five_hour.resets_at ? new Date(data.five_hour.resets_at) : null;
                    root.weeklyResetsAt = data.seven_day?.resets_at ? new Date(data.seven_day.resets_at) : null;
                    root.lastUpdated = new Date();
                    root.error = "";
                    root.available = true;
                } catch (e) {
                    root.available = false;
                    root.error = e.message;
                    console.error(`[ClaudeUsage] ${e.message}`);
                }
            }
        }
    }

    Timer {
        running: true
        repeat: true
        interval: root.fetchInterval
        triggeredOnStart: true
        onTriggered: root.getData()
    }
}
