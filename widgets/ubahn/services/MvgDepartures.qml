pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io

/**
 * Next U6 departures from Garching-Forschungszentrum, only while connected to a known
 * Garching eduroam access point (~/.config/illogical-impulse/uni-access-points.txt)
 * and within the "time to go home" window, and only once today's first eduroam login
 * was at least `minHoursAtWork` hours ago.
 */
Singleton {
    id: root

    // --- Settings ---
    readonly property string stationId: "de:09184:460" // Garching, Forschungszentrum
    readonly property string stationName: "Garching-Forschungszentrum"
    readonly property string line: "U6"
    readonly property int activeFromHour: 14
    readonly property int activeUntilHour: 23
    readonly property int fetchInterval: 60 * 1000
    readonly property real minHoursAtWork: 4

    property bool atUni: false
    property bool inTimeWindow: false
    property real firstLoginToday: 0 // ms, 0 = unknown / not today
    readonly property bool workedLongEnough: firstLoginToday > 0
        && (now - firstLoginToday) >= minHoursAtWork * 3600 * 1000
    readonly property bool active: atUni && inTimeWindow && workedLongEnough

    property list<var> departures: [] // [{destination, time (ms), delay, platform}]
    readonly property var next: departures.length > 0 ? departures[0] : null
    property real now: Date.now()

    function minutesUntil(dep) {
        return Math.max(0, Math.floor((dep.time - root.now) / 60000));
    }

    function updateClock() {
        root.now = Date.now();
        const h = new Date().getHours();
        root.inTimeWindow = h >= activeFromHour && h < activeUntilHour;
        // Drop departures that already left
        const upcoming = departures.filter(d => d.time > root.now - 30000);
        if (upcoming.length !== departures.length) departures = upcoming;
    }

    function getData() {
        if (!active || fetcher.running) return;
        fetcher.running = true;
    }

    onActiveChanged: {
        if (active) getData();
        else departures = [];
    }

    // Re-check the access point when the network changes and periodically (roaming between APs)
    Connections {
        target: Network
        function onNetworkNameChanged() { root.checkLocation() }
    }

    function checkLocation() {
        if (!apChecker.running) apChecker.running = true;
        if (!firstLoginChecker.running) firstLoginChecker.running = true;
    }

    // Today's first eduroam connection (from the NetworkManager journal)
    Process {
        id: firstLoginChecker
        command: ["bash", "-c", "$HOME/.config/illogical-impulse/eduroam-first-login.sh"]
        stdout: StdioCollector {
            onStreamFinished: root.firstLoginToday = (parseInt(text.trim()) || 0) * 1000
        }
    }

    Process {
        id: apChecker
        command: ["bash", "-c", "$HOME/.config/illogical-impulse/uni-ap-learn.sh"]
        stdout: StdioCollector {
            onStreamFinished: root.atUni = text.trim() === "1"
        }
    }

    Timer {
        running: true
        repeat: true
        interval: 30 * 1000
        triggeredOnStart: true
        onTriggered: root.checkLocation()
    }

    Process {
        id: fetcher
        command: ["bash", "-c", `curl -s -m 10 'https://www.mvg.de/api/bgw-pt/v3/departures?globalId=${root.stationId}&limit=10&transportTypes=UBAHN'`]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const data = JSON.parse(text || "[]");
                    root.departures = data
                        .filter(d => d.label === root.line && !d.cancelled)
                        .map(d => ({
                            destination: d.destination,
                            time: d.realtimeDepartureTime ?? d.plannedDepartureTime,
                            delay: d.delayInMinutes ?? 0,
                            platform: d.platform
                        }))
                        .slice(0, 4);
                } catch (e) {
                    console.error(`[MvgDepartures] ${e.message}`);
                }
            }
        }
    }

    Timer {
        running: true
        repeat: true
        interval: 15 * 1000
        triggeredOnStart: true
        onTriggered: root.updateClock()
    }

    Timer {
        running: root.active
        repeat: true
        interval: root.fetchInterval
        onTriggered: root.getData()
    }
}
