import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions
import qs.services
import QtQuick
import QtQuick.Layouts

MouseArea {
    id: root
    readonly property var part: JupiterStatus.mainPartition
    readonly property bool hasNodes: JupiterStatus.sshOk && part !== null
    // Same amber/green as ClaudeSessionLight, error red from the theme
    readonly property color colAmber: "#ffb300"
    readonly property color colGreen: "#66bb6a"
    readonly property color statusColor: JupiterStatus.status === "red" ? Appearance.colors.colError
        : JupiterStatus.status === "amber" ? colAmber
        : JupiterStatus.status === "green" ? colGreen
        : Appearance.colors.colSubtext
    // Share of Booster nodes online (busy or free, i.e. not down/drained)
    readonly property real onlineShare: hasNodes && part.total > 0 ? (part.alloc + part.idle) / part.total : -1
    // Ring colour: >90 % online green, >40 % orange, else red. Without node data: overall status
    readonly property color ringColor: onlineShare > 0.9 ? colGreen
        : onlineShare > 0.4 ? colAmber
        : onlineShare >= 0 ? Appearance.colors.colError
        : JupiterStatus.status === "green" || JupiterStatus.status === "unknown" ? Appearance.colors.colOnSecondaryContainer
        : statusColor
    readonly property int loginUp: Object.values(JupiterStatus.login).filter(v => v).length
    readonly property int loginTotal: Object.keys(JupiterStatus.login).length
    readonly property color loginColor: loginTotal === 0 ? Appearance.colors.colSubtext
        : loginUp === loginTotal ? colGreen : loginUp > 0 ? colAmber : Appearance.colors.colError
    readonly property string statusShort: {
        const r = JupiterStatus.statusReason;
        if (JupiterStatus.status === "green") return "All good";
        if (r.startsWith("No login")) return "Login down";
        if (r.startsWith("Outage")) return "Outage";
        if (r.startsWith("Maintenance soon") || r.endsWith("maintenance soon")) return "Maintenance soon";
        if (r.startsWith("Maintenance")) return "Maintenance";
        return JupiterStatus.status === "amber" ? "Degraded" : "Checking";
    }

    implicitWidth: rowLayout.implicitWidth + 8
    implicitHeight: Appearance.sizes.barHeight
    hoverEnabled: !Config.options.bar.tooltips.clickToShow
    onClicked: JupiterStatus.refresh()

    // --- Bar: ring = share of nodes online, coloured by threshold; number = free nodes ---
    RowLayout {
        id: rowLayout
        anchors.centerIn: parent
        spacing: 2

        ClippedFilledCircularProgress {
            id: ring
            Layout.alignment: Qt.AlignVCenter
            implicitSize: 20
            lineWidth: Appearance.rounding.unsharpen
            value: Math.max(0, root.onlineShare)
            colPrimary: root.ringColor
            accountForLightBleeding: false
            enableAnimation: false

            Item {
                anchors.centerIn: parent
                width: ring.implicitSize
                height: ring.implicitSize
                MaterialSymbol {
                    id: icon
                    anchors.centerIn: parent
                    font.weight: Font.DemiBold
                    fill: 1
                    // spins while a refresh runs (click to refresh)
                    text: JupiterStatus.loading ? "sync" : "dns"
                    RotationAnimation on rotation {
                        running: JupiterStatus.loading
                        loops: Animation.Infinite
                        from: 0
                        to: -360
                        duration: 1000
                        onRunningChanged: if (!running) icon.rotation = 0
                    }
                    iconSize: Appearance.font.pixelSize.normal
                    color: Appearance.m3colors.m3onSecondaryContainer
                }
            }
        }

        StyledText {
            Layout.alignment: Qt.AlignVCenter
            visible: root.hasNodes
            font.pixelSize: Appearance.font.pixelSize.small
            color: Appearance.colors.colOnLayer1
            text: root.hasNodes ? root.part.idle : ""
        }
    }

    // --- Popup ---
    StyledPopup {
        hoverTarget: root

        ColumnLayout {
            anchors.centerIn: parent
            spacing: 14

            // Header: name · status chip · login node dots
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                StyledText {
                    text: "JUPITER"
                    font.weight: Font.Bold
                    font.pixelSize: Appearance.font.pixelSize.large
                    color: Appearance.colors.colOnLayer1
                }
                Rectangle {
                    implicitWidth: chipRow.implicitWidth + 14
                    implicitHeight: chipRow.implicitHeight + 4
                    radius: height / 2
                    color: ColorUtils.transparentize(root.statusColor, 0.8)
                    Row {
                        id: chipRow
                        anchors.centerIn: parent
                        spacing: 5
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 6
                            height: 6
                            radius: 3
                            color: root.statusColor
                        }
                        StyledText {
                            text: root.statusShort
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            font.weight: Font.DemiBold
                            color: root.statusColor
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                // login nodes: green = all reachable, orange = some down, red = all down
                MaterialSymbol {
                    text: "login"
                    iconSize: Appearance.font.pixelSize.larger
                    color: root.loginColor
                }
            }

            JupiterModule {
                title: "Booster"
                subtitle: "GH200 GPU"
                icon: "developer_board"
                serviceId: 49
                partitionNames: ["booster"]
                colAmber: root.colAmber
                colGreen: root.colGreen
            }

            // Footer: own jobs (or connect hint) · freshness
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Row {
                    visible: JupiterStatus.jobs !== null
                    spacing: 10
                    opacity: JupiterStatus.sshOk ? 1 : 0.45
                    Row {
                        spacing: 3
                        MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "play_circle"; fill: 1; iconSize: Appearance.font.pixelSize.normal; color: root.colGreen }
                        StyledText { anchors.verticalCenter: parent.verticalCenter; text: JupiterStatus.jobs?.running ?? 0; color: Appearance.colors.colOnLayer1 }
                    }
                    Row {
                        spacing: 3
                        MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "hourglass_top"; fill: 1; iconSize: Appearance.font.pixelSize.normal; color: root.colAmber }
                        StyledText { anchors.verticalCenter: parent.verticalCenter; text: JupiterStatus.jobs?.pending ?? 0; color: Appearance.colors.colOnLayer1 }
                    }
                }
                // finished in the last 12 h: completed / failed / cancelled
                Row {
                    visible: JupiterStatus.finished !== null
                    spacing: 8
                    opacity: JupiterStatus.sshOk ? 1 : 0.45
                    Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 1; height: 14; color: Appearance.colors.colOutlineVariant }
                    Row {
                        spacing: 3
                        MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "task_alt"; iconSize: Appearance.font.pixelSize.normal; color: root.colGreen }
                        StyledText { anchors.verticalCenter: parent.verticalCenter; text: JupiterStatus.finished?.completed ?? 0; color: Appearance.colors.colOnLayer1 }
                    }
                    Row {
                        spacing: 3
                        MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "error"; iconSize: Appearance.font.pixelSize.normal; color: Appearance.colors.colError }
                        StyledText { anchors.verticalCenter: parent.verticalCenter; text: JupiterStatus.finished?.failed ?? 0; color: Appearance.colors.colOnLayer1 }
                    }
                    Row {
                        spacing: 3
                        MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "cancel"; iconSize: Appearance.font.pixelSize.normal; color: Appearance.colors.colSubtext }
                        StyledText { anchors.verticalCenter: parent.verticalCenter; text: JupiterStatus.finished?.cancelled ?? 0; color: Appearance.colors.colOnLayer1 }
                    }
                    StyledText { anchors.verticalCenter: parent.verticalCenter; text: "12h"; font.pixelSize: Appearance.font.pixelSize.smallest; color: Appearance.colors.colSubtext }
                }
                Row {
                    visible: !JupiterStatus.sshOk
                    spacing: 4
                    MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: "link_off"; iconSize: Appearance.font.pixelSize.normal; color: Appearance.colors.colSubtext }
                    StyledText { anchors.verticalCenter: parent.verticalCenter; text: "ssh jupiter for live nodes"; font.pixelSize: Appearance.font.pixelSize.smaller; color: Appearance.colors.colSubtext }
                }
                Item { Layout.fillWidth: true }
                Row {
                    spacing: 3
                    MaterialSymbol { anchors.verticalCenter: parent.verticalCenter; text: JupiterStatus.loading ? "sync" : JupiterStatus.publicOk ? "update" : "cloud_off"; iconSize: Appearance.font.pixelSize.small; color: Appearance.colors.colSubtext }
                    StyledText {
                        anchors.verticalCenter: parent.verticalCenter
                        text: JupiterStatus.loading ? "refreshing" : JupiterStatus.updated > 0 ? `${JupiterStatus.minutesAgo(JupiterStatus.updated)}m` : "–"
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        color: Appearance.colors.colSubtext
                    }
                }
            }
        }
    }
}
