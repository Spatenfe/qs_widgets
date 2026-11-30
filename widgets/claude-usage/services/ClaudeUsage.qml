pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io

/**
 * Polls the Claude plan usage limits (same endpoint Claude Code's /usage uses),
 * authenticating with the OAuth token Claude Code stores in ~/.claude/.credentials.json.
 * The token is refreshed by Claude Code itself.
 *
 * The last good result is kept (and cached on disk, so a Quickshell reload doesn't refetch):
 * a failed or rate-limited fetch only marks the data stale. Rate limits back off up to 16 min.
 */
Singleton {
    id: root

    readonly property int fetchInterval: 5 * 60 * 1000
    readonly property int maxBackoff: 16 * 60 * 1000
    readonly property string cachePath: `${Quickshell.env("XDG_CACHE_HOME") || Quickshell.env("HOME") + "/.cache"}/quickshell/claude-usage.json`

    // One entry per limit: {key, label, icon, used, remaining, resetsAt (ms), windowMs}
    property list<var> limits: []
    readonly property var session: limits.find(l => l.key === "five_hour") ?? null
    readonly property var weekly: limits.find(l => l.key === "seven_day") ?? null

    readonly property bool available: limits.length > 0
    property string error: ""          // last fetch error ("" = last fetch ok)
    property real lastUpdated: 0       // ms of the data shown
    property real now: Date.now()
    readonly property bool stale: available && (error !== "" || now - lastUpdated > 3 * fetchInterval)
    property int currentInterval: fetchInterval

    // Kept for compatibility with older bar code
    readonly property real sessionRemaining: session?.remaining ?? 0
    readonly property real weeklyRemaining: weekly?.remaining ?? 0

    // Overall: "ok" | "low" (<= 20 % left or on pace to run out) | "out" (a limit is used up) | "unknown"
    readonly property string level: {
        if (!available) return "unknown";
        if (limits.some(l => l.remaining <= 0.005)) return "out";
        if (limits.some(l => l.remaining <= 0.2 || runsOutAt(l) > 0)) return "low";
        return "ok";
    }

    readonly property var knownLimits: ({
        five_hour: { label: "Session", icon: "timer", windowMs: 5 * 3600 * 1000 },
        seven_day: { label: "Week", icon: "date_range", windowMs: 7 * 24 * 3600 * 1000 },
        seven_day_opus: { label: "Week · Opus", icon: "diamond", windowMs: 7 * 24 * 3600 * 1000 },
        seven_day_sonnet: { label: "Week · Sonnet", icon: "auto_awesome", windowMs: 7 * 24 * 3600 * 1000 }
    })

    // Share of the window that has passed, in [0, 1] (-1 if unknown)
    function elapsedShare(l) {
        if (!l?.resetsAt) return -1;
        return Math.min(1, Math.max(0, 1 - (l.resetsAt - now) / l.windowMs));
    }

    // When the limit runs out at the current pace, if that is before the reset (ms), else 0
    function runsOutAt(l) {
        const e = elapsedShare(l);
        if (e < 0.03 || l.used <= 0.02 || l.remaining <= 0) return 0;
        const elapsedMs = e * l.windowMs;
        const at = now + l.remaining / (l.used / elapsedMs);
        return at < l.resetsAt - 60000 ? at : 0;
    }

    function formatDuration(ms) {
        const diffMin = Math.max(0, Math.round(ms / 60000));
        const d = Math.floor(diffMin / 1440), h = Math.floor((diffMin % 1440) / 60), m = diffMin % 60;
        if (d > 0) return `${d}d ${h}h`;
        if (h > 0) return `${h}h ${m}m`;
        return `${m}m`;
    }

    function formatReset(resetsAt) {
        if (!resetsAt) return "--";
        return formatDuration((resetsAt instanceof Date ? resetsAt.getTime() : resetsAt) - Date.now());
    }

    property real lastAttempt: 0
    function getData() {
        if (fetcher.running) return;
        lastAttempt = Date.now();
        fetcher.running = true;
    }

    function parse(data) {
        const out = [];
        for (const key of Object.keys(knownLimits)) {
            const d = data[key];
            if (!d || d.utilization === null || d.utilization === undefined) continue;
            const used = Math.min(1, Math.max(0, d.utilization / 100));
            out.push(Object.assign({ key, used, remaining: 1 - used,
                resetsAt: d.resets_at ? new Date(d.resets_at).getTime() : 0 }, knownLimits[key]));
        }
        // Per-model weekly limits (e.g. a separate allowance for one model) from the `limits` list
        for (const l of (Array.isArray(data.limits) ? data.limits : [])) {
            const model = l.scope?.model?.display_name;
            if (l.kind !== "weekly_scoped" || !model || typeof l.percent !== "number") continue;
            if (out.some(o => o.label === `Week · ${model}`)) continue;
            const used = Math.min(1, Math.max(0, l.percent / 100));
            out.push({ key: `weekly_${model}`, label: `Week · ${model}`, icon: "auto_awesome",
                windowMs: 7 * 24 * 3600 * 1000, used, remaining: 1 - used,
                resetsAt: l.resets_at ? new Date(l.resets_at).getTime() : 0 });
        }
        return out;
    }

    function fail(message) {
        root.error = message;
        console.warn(`[ClaudeUsage] ${message}`);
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
                if (text.length === 0) return root.fail("no response");
                let data;
                try {
                    data = JSON.parse(text);
                } catch (e) {
                    return root.fail(e.message);
                }
                const parsed = data.five_hour ? root.parse(data) : [];
                if (parsed.length === 0) {
                    const err = data.error?.type === "rate_limit_error" ? "rate limited" : (data.error?.message ?? data.error ?? "unexpected response");
                    // back off on rate limits, so we don't keep hitting it
                    if (err === "rate limited") root.currentInterval = Math.min(root.maxBackoff, root.currentInterval * 2);
                    return root.fail(err);
                }
                root.limits = parsed;
                root.lastUpdated = Date.now();
                root.error = "";
                root.currentInterval = root.fetchInterval;
                cache.setText(JSON.stringify({ lastUpdated: root.lastUpdated, data }));
            }
        }
    }

    // Disk cache: show the last result right away after a reload, and skip the fetch if it's fresh
    FileView {
        id: cache
        path: root.cachePath
        printErrors: false
        blockLoading: true
        onLoaded: {
            try {
                const c = JSON.parse(text());
                if (root.lastUpdated === 0 && c.data) {
                    root.limits = root.parse(c.data);
                    root.lastUpdated = c.lastUpdated ?? 0;
                }
            } catch (e) {}
        }
    }

    Component.onCompleted: {
        Quickshell.execDetached(["mkdir", "-p", root.cachePath.replace(/\/[^/]*$/, "")]);
        if (Date.now() - root.lastUpdated > root.fetchInterval) root.getData();
    }

    Timer {
        running: true
        repeat: true
        interval: root.currentInterval
        onTriggered: root.getData()
    }

    Timer { // keeps "resets in" / pace / staleness current
        running: true
        repeat: true
        interval: 30 * 1000
        onTriggered: {
            root.now = Date.now();
            // a limit just reset: fetch the new numbers instead of waiting for the next poll
            // (at most once a minute, and not while backing off from a rate limit)
            const reset = root.limits.some(l => l.resetsAt && l.resetsAt < root.now - 30000 && l.resetsAt > root.lastAttempt);
            if (reset && root.currentInterval === root.fetchInterval && root.now - root.lastAttempt > 60000) root.getData();
        }
    }
}
