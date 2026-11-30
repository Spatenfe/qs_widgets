import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Layouts

MouseArea {
    id: root
    implicitWidth: rowLayout.implicitWidth + rowLayout.anchors.leftMargin + rowLayout.anchors.rightMargin
    implicitHeight: Appearance.sizes.barHeight
    hoverEnabled: !Config.options.bar.tooltips.clickToShow
    acceptedButtons: Qt.LeftButton
    onClicked: ClaudeUsage.getData()

    RowLayout {
        id: rowLayout
        spacing: 0
        anchors.fill: parent
        anchors.leftMargin: 4
        anchors.rightMargin: 4

        // Ring shows remaining session (5h) allowance; turns red at <= 20% left
        Resource {
            iconName: "asterisk"
            percentage: ClaudeUsage.available ? ClaudeUsage.sessionRemaining : 0
            warningThreshold: 100
            warning: ClaudeUsage.available && Math.min(ClaudeUsage.sessionRemaining, ClaudeUsage.weeklyRemaining) <= 0.2
            opacity: ClaudeUsage.available ? 1 : 0.5
        }
    }

    ClaudeUsagePopup {
        hoverTarget: root
    }
}
