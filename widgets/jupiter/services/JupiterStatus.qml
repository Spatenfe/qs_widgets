pragma Singleton
pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io

/**
 * JUPITER (JSC) status: public status API + login-node probe, and node usage via an
 * already-open SSH ControlMaster (never starts a new connection / 2FA prompt).
 * Collector: scripts/jupiter/jupiter_status.py
 */
Singleton {
    id: root

    readonly property int fetchInterval: 2 * 60 * 1000

    property string status: "unknown" // green | amber | red | unknown
    property string statusReason: ""
    property bool publicOk: false
    property list<var> services: []
    property list<var> incidents: []
    property var login: ({})
    property bool sshOk: false
    property string sshHost: ""
    property string sshError: ""
    property list<var> partitions: []
    property list<var> reservations: []
    property var jobs: null
    property var finished: null   // jobs ended in the last 12 h: {completed, failed, cancelled}
    property real updated: 0      // last successful run (ms)
    property real sshUpdated: 0   // last run with node data (ms)

    readonly property var mainPartition: {
        const d = partitions.find(p => p.default);
        return d ?? (partitions.length > 0 ? partitions[0] : null);
    }

    property bool forcePublic: false
    readonly property bool loading: collector.running
    property bool refreshAgain: false // clicked while a run was going: run once more after it

    function refresh() {
        forcePublic = true;
        if (collector.running) {
            refreshAgain = true;
            return;
        }
        getData();
    }

    function getData() {
        if (collector.running) return;
        collector.command = ["python3", "-I", `${Quickshell.env("HOME")}/.config/quickshell/ii/scripts/jupiter/jupiter_status.py`]
            .concat(forcePublic ? ["--force-public"] : []);
        forcePublic = false;
        collector.running = true;
    }

    function minutesAgo(ms) {
        return ms > 0 ? Math.max(0, Math.round((Date.now() - ms) / 60000)) : -1;
    }

    Process {
        id: collector
        onRunningChanged: {
            if (!running && root.refreshAgain) {
                root.refreshAgain = false;
                Qt.callLater(root.getData);
            }
        }
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const d = JSON.parse(text);
                    root.status = d.status;
                    root.statusReason = d.status_reason;
                    root.publicOk = d.public_ok;
                    root.services = d.services;
                    root.incidents = d.incidents;
                    root.login = d.login;
                    root.sshOk = d.ssh_ok;
                    root.sshHost = d.ssh_host ?? "";
                    root.sshError = d.ssh_error ?? "";
                    if (d.ssh_ok) { // keep last node data while disconnected
                        root.partitions = d.partitions;
                        root.reservations = d.reservations;
                        root.jobs = d.jobs;
                        root.finished = d.finished;
                        root.sshUpdated = Date.now();
                    }
                    root.updated = Date.now();
                } catch (e) {
                    console.error(`[JupiterStatus] ${e.message}: ${text}`);
                }
            }
        }
        stderr: StdioCollector {
            onStreamFinished: if (text.trim() !== "") console.error(`[JupiterStatus] ${text}`)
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
