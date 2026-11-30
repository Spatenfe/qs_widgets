import qs.modules.common
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Layouts

StyledPopup {
    id: root

    function pct(fraction) {
        return `${Math.round(fraction * 100)}%`;
    }

    Column {
        anchors.centerIn: parent
        spacing: 8

        StyledPopupHeaderRow {
            icon: "asterisk"
            label: Translation.tr("Claude usage")
        }

        Column {
            visible: ClaudeUsage.available
            spacing: 4
            StyledPopupValueRow {
                icon: "timer"
                label: Translation.tr("Session left:")
                value: `${root.pct(ClaudeUsage.sessionRemaining)} · resets in ${ClaudeUsage.formatReset(ClaudeUsage.sessionResetsAt)}`
            }
            StyledPopupValueRow {
                icon: "date_range"
                label: Translation.tr("Weekly left:")
                value: `${root.pct(ClaudeUsage.weeklyRemaining)} · resets in ${ClaudeUsage.formatReset(ClaudeUsage.weeklyResetsAt)}`
            }
        }

        StyledPopupValueRow {
            visible: !ClaudeUsage.available
            icon: "error"
            label: Translation.tr("Unavailable:")
            value: ClaudeUsage.error || Translation.tr("loading")
        }
    }
}
