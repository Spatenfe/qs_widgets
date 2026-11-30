import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions
import qs.services
import QtQuick
import QtQuick.Layouts

// Popup: one card per limit (session, week, and per-model weekly limits when the plan has them).
// Each bar fills with what is USED; the tick marks how much of the window has passed, so a
// fill beyond the tick means you're using it faster than it resets.
StyledPopup {
    id: root
    property color colGreen: "#66bb6a"
    property color colAmber: "#ffb300"
    property color colClaude: "#d97757"

    function levelColor(remaining) {
        return remaining <= 0.1 ? Appearance.colors.colError : remaining <= 0.25 ? colAmber : colGreen;
    }

    readonly property color statusColor: ClaudeUsage.level === "out" ? Appearance.colors.colError
        : ClaudeUsage.level === "low" ? colAmber
        : ClaudeUsage.level === "ok" ? colGreen
        : Appearance.colors.colSubtext
    readonly property string statusText: ClaudeUsage.level === "out" ? Translation.tr("Limit reached")
        : ClaudeUsage.level === "low" ? Translation.tr("Running low")
        : ClaudeUsage.level === "ok" ? Translation.tr("Plenty left")
        : ClaudeUsage.error ? Translation.tr("Unavailable") : Translation.tr("Loading")

    ColumnLayout {
        anchors.centerIn: parent
        spacing: 14

        // Header: name · status chip
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            MaterialSymbol {
                text: "asterisk"
                fill: 1
                iconSize: Appearance.font.pixelSize.larger
                color: root.colClaude
            }
            StyledText {
                text: "Claude"
                font.weight: Font.Bold
                font.pixelSize: Appearance.font.pixelSize.large
                color: Appearance.colors.colOnLayer1
            }
            Item { Layout.fillWidth: true }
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
                        text: root.statusText
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        font.weight: Font.DemiBold
                        color: root.statusColor
                    }
                }
            }
        }

        // One card per limit
        Repeater {
            model: ClaudeUsage.limits
            delegate: ColumnLayout {
                id: card
                required property var modelData
                readonly property real elapsed: ClaudeUsage.elapsedShare(modelData)
                readonly property real outAt: ClaudeUsage.runsOutAt(modelData)
                readonly property color fillColor: root.levelColor(modelData.remaining)
                readonly property bool sameDay: new Date(modelData.resetsAt).toDateString() === new Date(ClaudeUsage.now).toDateString()

                Layout.preferredWidth: 290
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    MaterialSymbol {
                        text: card.modelData.icon
                        fill: 1
                        iconSize: Appearance.font.pixelSize.larger
                        color: Appearance.colors.colOnSurfaceVariant
                    }
                    StyledText {
                        Layout.fillWidth: true
                        text: Translation.tr(card.modelData.label)
                        font.weight: Font.DemiBold
                        color: Appearance.colors.colOnLayer1
                    }
                    StyledText {
                        text: Math.round(card.modelData.remaining * 100)
                        font.pixelSize: Appearance.font.pixelSize.larger
                        font.weight: Font.DemiBold
                        font.features: { "tnum": 1 }
                        color: card.fillColor
                    }
                    StyledText {
                        Layout.alignment: Qt.AlignBaseline
                        text: Translation.tr("% left")
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        color: Appearance.colors.colSubtext
                    }
                }

                // usage bar: fill = used, tick = time passed in this window
                Item {
                    Layout.fillWidth: true
                    implicitHeight: 10
                    Rectangle {
                        anchors.fill: parent
                        radius: height / 2
                        color: Appearance.colors.colLayer2
                    }
                    Rectangle {
                        width: Math.max(height, parent.width * card.modelData.used)
                        visible: card.modelData.used > 0
                        height: parent.height
                        radius: height / 2
                        color: card.fillColor
                        Behavior on width { NumberAnimation { duration: 600; easing.type: Easing.OutCubic } }
                    }
                    Rectangle {
                        visible: card.elapsed >= 0
                        x: Math.min(parent.width - width, Math.max(0, parent.width * card.elapsed - width / 2))
                        anchors.verticalCenter: parent.verticalCenter
                        width: 2
                        height: parent.height + 6
                        radius: 1
                        color: Appearance.colors.colOnLayer1
                        opacity: 0.7
                    }
                }

                // reset time · pace
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    MaterialSymbol {
                        text: "restart_alt"
                        iconSize: Appearance.font.pixelSize.small
                        color: Appearance.colors.colSubtext
                    }
                    StyledText {
                        text: card.modelData.resetsAt
                            ? `${Qt.formatDateTime(new Date(card.modelData.resetsAt), card.sameDay ? "hh:mm" : "ddd hh:mm")} · ${Translation.tr("in")} ${ClaudeUsage.formatReset(card.modelData.resetsAt)}`
                            : "--"
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        color: Appearance.colors.colSubtext
                    }
                    Item { Layout.fillWidth: true }
                    MaterialSymbol {
                        text: card.modelData.remaining <= 0.005 ? "block" : card.outAt > 0 ? "trending_up" : "check"
                        iconSize: Appearance.font.pixelSize.small
                        color: card.modelData.remaining <= 0.005 ? Appearance.colors.colError : card.outAt > 0 ? root.colAmber : root.colGreen
                    }
                    StyledText {
                        text: card.modelData.remaining <= 0.005 ? Translation.tr("used up")
                            : card.outAt > 0 ? `${Translation.tr("out at")} ${Qt.formatDateTime(new Date(card.outAt), new Date(card.outAt).toDateString() === new Date(ClaudeUsage.now).toDateString() ? "hh:mm" : "ddd hh:mm")}`
                            : Translation.tr("on pace")
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        font.weight: Font.DemiBold
                        color: card.modelData.remaining <= 0.005 ? Appearance.colors.colError : card.outAt > 0 ? root.colAmber : root.colGreen
                    }
                }
            }
        }

        // Nothing yet: why
        RowLayout {
            visible: !ClaudeUsage.available
            spacing: 6
            MaterialSymbol {
                text: ClaudeUsage.error ? "error" : "hourglass_top"
                iconSize: Appearance.font.pixelSize.normal
                color: Appearance.colors.colSubtext
            }
            StyledText {
                text: ClaudeUsage.error || Translation.tr("Loading usage…")
                color: Appearance.colors.colSubtext
            }
        }

        // Footer: legend · freshness
        RowLayout {
            Layout.fillWidth: true
            visible: ClaudeUsage.available
            spacing: 4
            Rectangle {
                width: 2
                height: 10
                radius: 1
                color: Appearance.colors.colOnLayer1
                opacity: 0.7
            }
            StyledText {
                text: Translation.tr("time passed")
                font.pixelSize: Appearance.font.pixelSize.smallest
                color: Appearance.colors.colSubtext
            }
            Item { Layout.fillWidth: true }
            MaterialSymbol {
                text: ClaudeUsage.error ? "cloud_off" : "update"
                iconSize: Appearance.font.pixelSize.small
                color: ClaudeUsage.stale ? root.colAmber : Appearance.colors.colSubtext
            }
            StyledText {
                text: (ClaudeUsage.lastUpdated > 0 ? `${ClaudeUsage.formatDuration(ClaudeUsage.now - ClaudeUsage.lastUpdated)} ${Translation.tr("ago")}` : "–")
                    + (ClaudeUsage.error ? ` · ${ClaudeUsage.error}` : "")
                font.pixelSize: Appearance.font.pixelSize.smaller
                color: ClaudeUsage.stale ? root.colAmber : Appearance.colors.colSubtext
            }
        }
    }
}
