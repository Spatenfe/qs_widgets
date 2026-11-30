import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions
import qs.services
import QtQuick
import QtQuick.Layouts

// Bar: ring = session (5 h) allowance left, number = session % left,
// thin line under the number = weekly allowance left. Colours: green / amber / red by level.
MouseArea {
    id: root
    readonly property color colGreen: "#66bb6a"
    readonly property color colAmber: "#ffb300"
    readonly property color colClaude: "#d97757"

    function levelColor(remaining) {
        return remaining <= 0.1 ? Appearance.colors.colError : remaining <= 0.25 ? colAmber : colGreen;
    }

    readonly property real sessionLeft: ClaudeUsage.session?.remaining ?? 0
    readonly property real weeklyLeft: ClaudeUsage.weekly?.remaining ?? 0
    readonly property color ringColor: !ClaudeUsage.available ? Appearance.colors.colSubtext
        : ClaudeUsage.level === "out" ? Appearance.colors.colError
        : levelColor(sessionLeft)

    implicitWidth: rowLayout.implicitWidth + 8
    implicitHeight: Appearance.sizes.barHeight
    hoverEnabled: !Config.options.bar.tooltips.clickToShow
    onClicked: ClaudeUsage.getData()

    RowLayout {
        id: rowLayout
        anchors.centerIn: parent
        spacing: 4
        opacity: ClaudeUsage.stale || !ClaudeUsage.available ? 0.55 : 1
        Behavior on opacity { NumberAnimation { duration: 300 } }

        ClippedFilledCircularProgress {
            id: ring
            Layout.alignment: Qt.AlignVCenter
            implicitSize: 20
            lineWidth: Appearance.rounding.unsharpen
            value: ClaudeUsage.available ? root.sessionLeft : 0
            colPrimary: root.ringColor
            accountForLightBleeding: false

            Item {
                anchors.centerIn: parent
                width: ring.implicitSize
                height: ring.implicitSize
                MaterialSymbol {
                    anchors.centerIn: parent
                    font.weight: Font.DemiBold
                    fill: 1
                    text: "asterisk"
                    iconSize: Appearance.font.pixelSize.normal
                    color: Appearance.m3colors.m3onSecondaryContainer
                }
            }
        }

        ColumnLayout {
            Layout.alignment: Qt.AlignVCenter
            visible: ClaudeUsage.available
            spacing: 1

            StyledText {
                Layout.alignment: Qt.AlignHCenter
                font.pixelSize: Appearance.font.pixelSize.small
                font.features: { "tnum": 1 }
                color: Appearance.colors.colOnLayer1
                text: `${Math.round(root.sessionLeft * 100)}%`
            }
            // weekly allowance left
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 2
                radius: 1
                color: ColorUtils.transparentize(Appearance.colors.colOnLayer1, 0.8)
                Rectangle {
                    width: parent.width * root.weeklyLeft
                    height: parent.height
                    radius: 1
                    color: root.levelColor(root.weeklyLeft)
                    Behavior on width { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
                }
            }
        }
    }

    ClaudeUsagePopup {
        hoverTarget: root
        colGreen: root.colGreen
        colAmber: root.colAmber
        colClaude: root.colClaude
    }
}
