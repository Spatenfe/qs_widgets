import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions
import qs.services
import QtQuick
import QtQuick.Layouts

// Bar: one light per running Claude Code session, most urgent first.
//   amber + ripple = waiting for your approval, green = finished, accent + breathing = working.
// Click: jump to the most urgent session. Hover: every session with project, state and how long.
MouseArea {
    id: root
    readonly property color colWaiting: "#ffb300"
    readonly property color colDone: "#66bb6a"
    readonly property color colWorking: Appearance.colors.colPrimary
    readonly property int maxLights: 6

    function stateColor(state) {
        return state === "waiting" ? colWaiting : state === "done" ? colDone : colWorking;
    }
    function stateIcon(state) {
        return state === "waiting" ? "front_hand" : state === "done" ? "check_circle" : "progress_activity";
    }
    function stateLabel(state) {
        return state === "waiting" ? Translation.tr("Needs you") : state === "done" ? Translation.tr("Done") : Translation.tr("Working");
    }

    implicitWidth: rowLayout.implicitWidth + 10
    implicitHeight: Appearance.sizes.barHeight
    hoverEnabled: !Config.options.bar.tooltips.clickToShow
    onClicked: ClaudeSessions.focusMostUrgent()

    RowLayout {
        id: rowLayout
        anchors.centerIn: parent
        spacing: 5

        Repeater {
            model: ClaudeSessions.sortedSessions.slice(0, root.maxLights)
            delegate: Item {
                id: light
                required property var modelData
                readonly property string sessionState: modelData.state
                readonly property color col: root.stateColor(sessionState)
                Layout.alignment: Qt.AlignVCenter
                implicitWidth: 10
                implicitHeight: 10

                // ripple while waiting for approval
                Rectangle {
                    id: ripple
                    anchors.centerIn: parent
                    width: parent.width
                    height: width
                    radius: width / 2
                    color: "transparent"
                    border.width: 1.5
                    border.color: light.col
                    opacity: 0
                    visible: light.sessionState === "waiting"
                    ParallelAnimation {
                        running: ripple.visible
                        loops: Animation.Infinite
                        NumberAnimation { target: ripple; property: "width"; from: light.width; to: light.width * 2.2; duration: 1100; easing.type: Easing.OutCubic }
                        NumberAnimation { target: ripple; property: "opacity"; from: 0.9; to: 0; duration: 1100; easing.type: Easing.OutCubic }
                    }
                }
                Rectangle {
                    id: dot
                    anchors.centerIn: parent
                    width: light.sessionState === "working" ? 8 : 10
                    height: width
                    radius: width / 2
                    color: light.col
                    Behavior on color { ColorAnimation { duration: 250 } }
                    Behavior on width { NumberAnimation { duration: 250; easing.type: Easing.OutCubic } }

                    // gentle breathing while working
                    SequentialAnimation on opacity {
                        running: light.sessionState === "working"
                        loops: Animation.Infinite
                        onRunningChanged: if (!running) dot.opacity = 1
                        NumberAnimation { to: 0.35; duration: 1200; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 1; duration: 1200; easing.type: Easing.InOutSine }
                    }
                }
            }
        }
        StyledText {
            visible: ClaudeSessions.sessions.length > root.maxLights
            Layout.alignment: Qt.AlignVCenter
            font.pixelSize: Appearance.font.pixelSize.smaller
            color: Appearance.colors.colSubtext
            text: `+${ClaudeSessions.sessions.length - root.maxLights}`
        }
    }

    StyledPopup {
        hoverTarget: root

        ColumnLayout {
            anchors.centerIn: parent
            spacing: 10

            // Header: name · counts per state
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                MaterialSymbol {
                    text: "terminal"
                    fill: 1
                    iconSize: Appearance.font.pixelSize.larger
                    color: "#d97757"
                }
                StyledText {
                    text: "Claude Code"
                    font.weight: Font.Bold
                    font.pixelSize: Appearance.font.pixelSize.large
                    color: Appearance.colors.colOnLayer1
                }
                Item { Layout.fillWidth: true }
                Repeater {
                    model: [
                        { state: "waiting", n: ClaudeSessions.waitingCount },
                        { state: "done", n: ClaudeSessions.doneCount },
                        { state: "working", n: ClaudeSessions.workingCount }
                    ].filter(c => c.n > 0)
                    delegate: Rectangle {
                        required property var modelData
                        readonly property color col: root.stateColor(modelData.state)
                        implicitWidth: chip.implicitWidth + 12
                        implicitHeight: chip.implicitHeight + 4
                        radius: height / 2
                        color: ColorUtils.transparentize(col, 0.8)
                        Row {
                            id: chip
                            anchors.centerIn: parent
                            spacing: 3
                            MaterialSymbol {
                                anchors.verticalCenter: parent.verticalCenter
                                text: root.stateIcon(modelData.state)
                                fill: 1
                                iconSize: Appearance.font.pixelSize.small
                                color: col
                            }
                            StyledText {
                                anchors.verticalCenter: parent.verticalCenter
                                text: modelData.n
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                font.weight: Font.DemiBold
                                color: col
                            }
                        }
                    }
                }
            }

            // One row per session
            Repeater {
                model: ClaudeSessions.sortedSessions
                delegate: Rectangle {
                    id: row
                    required property var modelData
                    required property int index
                    readonly property color col: root.stateColor(modelData.state)
                    readonly property bool urgent: index === 0 && ClaudeSessions.sessions.length > 1

                    Layout.fillWidth: true
                    Layout.preferredWidth: 300
                    implicitHeight: rowContent.implicitHeight + 14
                    radius: Appearance.rounding.small
                    color: urgent ? ColorUtils.transparentize(col, 0.88) : Appearance.colors.colLayer2

                    // state stripe
                    Rectangle {
                        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 5 }
                        width: 3
                        radius: 1.5
                        color: row.col
                    }

                    RowLayout {
                        id: rowContent
                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 16; rightMargin: 10 }
                        spacing: 10

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            StyledText {
                                Layout.fillWidth: true
                                text: ClaudeSessions.projectName(row.modelData)
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                                color: Appearance.colors.colOnLayer1
                            }
                            StyledText {
                                Layout.fillWidth: true
                                text: ClaudeSessions.projectName(row.modelData) === "~" ? Translation.tr("home folder")
                                    : row.modelData.cwd.replace(/^\/home\/[^/]+/, "~").replace(/\/[^/]*$/, "") || "/"
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                elide: Text.ElideMiddle
                                color: Appearance.colors.colSubtext
                            }
                        }

                        ColumnLayout {
                            spacing: 0
                            Row {
                                Layout.alignment: Qt.AlignRight
                                spacing: 3
                                MaterialSymbol {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: root.stateIcon(row.modelData.state)
                                    fill: 1
                                    iconSize: Appearance.font.pixelSize.normal
                                    color: row.col
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text: root.stateLabel(row.modelData.state)
                                    font.pixelSize: Appearance.font.pixelSize.smaller
                                    font.weight: Font.DemiBold
                                    color: row.col
                                }
                            }
                            StyledText {
                                Layout.alignment: Qt.AlignRight
                                text: ClaudeSessions.formatAgo(row.modelData)
                                font.pixelSize: Appearance.font.pixelSize.smaller
                                font.features: { "tnum": 1 }
                                color: Appearance.colors.colSubtext
                            }
                        }
                    }
                }
            }

            // Footer: what a click does
            RowLayout {
                spacing: 4
                visible: ClaudeSessions.mostUrgent?.window ? true : false
                MaterialSymbol {
                    text: "mouse"
                    iconSize: Appearance.font.pixelSize.small
                    color: Appearance.colors.colSubtext
                }
                StyledText {
                    text: `${Translation.tr("Click to jump to")} ${ClaudeSessions.projectName(ClaudeSessions.mostUrgent)}`
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    color: Appearance.colors.colSubtext
                }
            }
        }
    }
}
