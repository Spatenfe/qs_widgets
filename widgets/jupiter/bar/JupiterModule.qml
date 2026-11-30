import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions
import qs.services
import QtQuick
import QtQuick.Layouts

// One JUPITER module (Booster / Cluster) in the status popup:
// header with health dot, per-partition usage bars, and a 14-day maintenance timeline.
ColumnLayout {
    id: root
    required property string title
    required property string subtitle
    required property string icon
    required property int serviceId
    required property var partitionNames
    required property color colAmber
    required property color colGreen
    readonly property color colRed: Appearance.colors.colError
    readonly property real spanMs: 14 * 24 * 3600 * 1000

    readonly property var service: JupiterStatus.services.find(s => s.id === serviceId) ?? null
    readonly property var parts: partitionNames
        .map(n => JupiterStatus.partitions.find(p => p.name === n || (p.aliases ?? []).includes(n)))
        .filter(p => p !== undefined)
    readonly property var windows: {
        const now = Date.now();
        return JupiterStatus.incidents
            .filter(i => i.service_ids.includes(serviceId) && ["MAINT", "FAIL", "DEG"].includes(i.type))
            .map(i => {
                const s = Math.max(new Date(i.start).getTime(), now);
                const e = i.end ? Math.min(new Date(i.end).getTime(), now + spanMs) : now + spanMs;
                return {
                    x: (s - now) / spanMs, w: Math.max(0.012, (e - s) / spanMs), openEnded: !i.end,
                    color: i.type === "DEG" ? colAmber : i.state === "active" ? colRed : colAmber
                };
            })
            .filter(w => w.x < 1);
    }
    // One short line: the window that matters most
    readonly property string caption: {
        const inc = JupiterStatus.incidents.filter(i => i.service_ids.includes(serviceId) && i.type !== "ANNOT");
        const fmt = iso => Qt.formatDateTime(new Date(iso), "ddd d MMM");
        const a = inc.find(i => i.state === "active" && i.end);
        if (a) return `${a.type === "MAINT" ? "Maintenance" : "Disruption"} until ${fmt(a.end)}`;
        const u = inc.find(i => i.state === "upcoming");
        if (u) return `Maintenance from ${fmt(u.start)}`;
        if (inc.some(i => i.state === "active")) return "Maintenance, no end date";
        return "No maintenance planned";
    }
    readonly property color healthColor: !service ? Appearance.colors.colSubtext
        : service.health >= 40 ? colRed : service.health >= 20 ? colAmber : colGreen

    spacing: 6
    Layout.preferredWidth: 300

    // Header: icon · name · hardware · health dot
    RowLayout {
        spacing: 6
        MaterialSymbol {
            text: root.icon
            fill: 1
            iconSize: Appearance.font.pixelSize.larger
            color: Appearance.colors.colOnSurfaceVariant
        }
        StyledText {
            text: root.title
            font.weight: Font.DemiBold
            font.pixelSize: Appearance.font.pixelSize.normal
            color: Appearance.colors.colOnLayer1
        }
        StyledText {
            Layout.fillWidth: true
            text: root.subtitle
            font.pixelSize: Appearance.font.pixelSize.smaller
            color: Appearance.colors.colSubtext
        }
        Rectangle {
            implicitWidth: 8
            implicitHeight: 8
            radius: 4
            color: root.healthColor
        }
    }

    // Partition usage
    Repeater {
        model: root.parts
        delegate: ColumnLayout {
            id: part
            required property var modelData
            required property int index
            readonly property real t: Math.max(1, modelData.total)
            Layout.fillWidth: true
            spacing: 3
            opacity: JupiterStatus.sshOk ? 1 : 0.45

            RowLayout {
                Layout.fillWidth: true
                spacing: 4
                StyledText {
                    visible: root.parts.length > 1
                    text: part.index === 0 ? "standard" : part.modelData.name.replace("turin-", "")
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    color: Appearance.colors.colSubtext
                }
                Item { Layout.fillWidth: true }
                StyledText {
                    text: part.modelData.idle
                    font.pixelSize: Appearance.font.pixelSize.larger
                    font.weight: Font.DemiBold
                    color: part.modelData.idle > 0 ? root.colGreen : Appearance.colors.colOnLayer1
                }
                StyledText {
                    Layout.alignment: Qt.AlignBaseline
                    text: `/ ${part.modelData.total} free`
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    color: Appearance.colors.colSubtext
                }
            }
            // busy | free | down
            Item {
                Layout.fillWidth: true
                implicitHeight: 8
                Rectangle {
                    anchors.fill: parent
                    radius: 4
                    color: ColorUtils.transparentize(Appearance.colors.colOnLayer1, 0.9)
                }
                Row {
                    anchors.fill: parent
                    spacing: 2
                    Rectangle { width: Math.max(0, parent.width * part.modelData.alloc / part.t - 2); height: 8; radius: 4; color: Appearance.colors.colPrimary; visible: part.modelData.alloc > 0 }
                    Rectangle { width: Math.max(0, parent.width * part.modelData.idle / part.t - 2); height: 8; radius: 4; color: root.colGreen; visible: part.modelData.idle > 0 }
                    Rectangle { width: Math.max(0, parent.width * part.modelData.other / part.t - 2); height: 8; radius: 4; color: root.colRed; opacity: 0.8; visible: part.modelData.other > 0 }
                }
            }
        }
    }

    // 14-day maintenance timeline: calendar icon, left edge = now, tick at one week
    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: 2
        spacing: 6
        MaterialSymbol {
            Layout.alignment: Qt.AlignTop
            text: "event"
            iconSize: Appearance.font.pixelSize.normal
            color: Appearance.colors.colSubtext
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 2
            Item {
                Layout.fillWidth: true
                Layout.topMargin: 5
                implicitHeight: 3
                Rectangle {
                    anchors.fill: parent
                    radius: 1.5
                    color: ColorUtils.transparentize(Appearance.colors.colOnLayer1, 0.88)
                }
                Rectangle { // one-week tick
                    x: parent.width / 2
                    anchors.verticalCenter: parent.verticalCenter
                    width: 1
                    height: 7
                    color: Appearance.colors.colSubtext
                    opacity: 0.6
                }
                Repeater {
                    model: root.windows
                    delegate: Rectangle {
                        required property var modelData
                        x: modelData.x * parent.width
                        width: Math.min(modelData.w, 1 - modelData.x) * parent.width
                        height: 3
                        radius: 1.5
                        color: modelData.color
                        opacity: modelData.openEnded ? 0.35 : 1
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                StyledText {
                    Layout.fillWidth: true
                    text: root.caption
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    color: Appearance.colors.colSubtext
                }
                StyledText {
                    text: "+2 wk"
                    font.pixelSize: Appearance.font.pixelSize.smallest
                    color: Appearance.colors.colSubtext
                    opacity: 0.7
                }
            }
        }
    }
}
