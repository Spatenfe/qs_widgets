import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Layouts

MouseArea {
    id: root
    readonly property color colWaiting: "#ffb300"
    readonly property color colDone: "#66bb6a"
    readonly property color colWorking: Appearance.colors.colPrimary
    readonly property color colLight: ClaudeSessions.state === "waiting" ? colWaiting : ClaudeSessions.state === "done" ? colDone : colWorking

    implicitWidth: rowLayout.implicitWidth + 8
    implicitHeight: Appearance.sizes.barHeight
    hoverEnabled: !Config.options.bar.tooltips.clickToShow
    onClicked: ClaudeSessions.focusMostUrgent()

    RowLayout {
        id: rowLayout
        anchors.centerIn: parent
        spacing: 4

        Rectangle {
            id: light
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 10
            implicitHeight: 10
            radius: width / 2
            color: root.colLight

            // Pulse while waiting for approval, breathe gently while working
            SequentialAnimation on opacity {
                running: ClaudeSessions.state === "waiting" || ClaudeSessions.state === "working"
                loops: Animation.Infinite
                onRunningChanged: if (!running) light.opacity = 1
                NumberAnimation { to: 0.3; duration: ClaudeSessions.state === "waiting" ? 400 : 1200; easing.type: Easing.InOutSine }
                NumberAnimation { to: 1; duration: ClaudeSessions.state === "waiting" ? 400 : 1200; easing.type: Easing.InOutSine }
            }
        }

        StyledText {
            visible: ClaudeSessions.sessions.length > 1
            Layout.alignment: Qt.AlignVCenter
            font.pixelSize: Appearance.font.pixelSize.small
            color: Appearance.colors.colOnLayer1
            text: ClaudeSessions.sessions.length
        }
    }

    StyledPopup {
        hoverTarget: root

        Column {
            anchors.centerIn: parent
            spacing: 8

            StyledPopupHeaderRow {
                icon: "terminal"
                label: Translation.tr("Claude Code sessions")
            }
            Column {
                spacing: 4
                Repeater {
                    model: ClaudeSessions.sessions
                    delegate: StyledPopupValueRow {
                        required property var modelData
                        icon: modelData.state === "waiting" ? "front_hand" : modelData.state === "done" ? "check_circle" : "progress_activity"
                        label: modelData.cwd.replace(/^\/home\/[^/]+/, "~")
                        value: modelData.state === "waiting" ? Translation.tr("needs approval") : modelData.state === "done" ? Translation.tr("done") : Translation.tr("working")
                    }
                }
            }
            StyledText {
                color: Appearance.colors.colOnSurfaceVariant
                font.pixelSize: Appearance.font.pixelSize.smaller
                text: Translation.tr("Click to jump to the session")
            }
        }
    }
}
