// Auto Slack status chip, next to the Claude pill (see ~/.config/hypr/custom/scripts/status_auto.py)
// Reads $XDG_RUNTIME_DIR/dictate.status: {enabled, current: {text, emoji}, manual, proposal: {text, emoji, t} | null,
// presence: "active" | "away" | "", dnd: bool, online: bool | null}. Hidden while the account is offline. The dot shows what Slack shows others: green = active,
// grey ring = away; with do not disturb on it becomes a moon in that colour; nothing when Slack couldn't be read.
// Shows the current Slack status; a proposal appears as "→ 📝 text?" in the accent colour. The daemon sends
// each emoji as a glyph (status_auto.glyph); a custom workspace emoji has none and shows as its ":name:". No tooltip (it covered the chip and blocked clicks): hovering widens the chip to show the whole text.
// Sparkle: auto mode on/off. Rest of the chip: accept the proposal, or with none ask Claude now (from the
// samples so far and the window in front). The ✕ or a right click: dismiss a proposal.
// Stays visible while dictating (the pill is elsewhere now). A proposal older than 600 s is ignored here, whether or not
// the daemon has dropped it yet.
import qs
import qs.modules.common
import qs.modules.common.widgets
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

Item {
    id: root

    property var status: ({})
    property real now: Date.now() / 1000
    readonly property string runDir: Quickshell.env("XDG_RUNTIME_DIR")
    readonly property color accent: "#d97757"
    readonly property bool autoOn: !!status.enabled
    readonly property bool manual: !!status.manual
    readonly property var proposal: {
        const p = status.proposal
        return p && p.text && now - Number(p.t) < 600 ? p : null
    }
    readonly property var current: status.current ?? ({})
    readonly property string presence: status.presence ?? ""
    readonly property var presenceColor: ({ active: "#2bac76", away: "#9a9a9a" })
    readonly property bool dnd: !!status.dnd
    function glyph(s) {  // the emoji the daemon looked up (status_auto.glyph); else the ":name:" itself
        return s.glyph || s.emoji || ""
    }
    function line(s) {
        const e = glyph(s)
        return (e ? e + " " : "") + (s.text ?? "")
    }
    readonly property bool asking: !!status.asking
    readonly property string label: proposal ? "→ " + line(proposal) + "?"
                                  : asking ? "Asking Claude…"
                                  : (current.text || glyph(current)) ? line(current)
                                  : "No status"
    // only while the Slack account is online (a client connected); unknown (Slack not readable) still shows
    readonly property bool shown: status.enabled !== undefined && status.online !== false

    visible: implicitWidth > 0
    z: 10  // the hover peek is drawn over the bar items to the right
    // a proposal is shown whole before you can accept it. Hovering shows any status whole (Slack allows 100
    // chars) without moving the bar: the chip keeps its place and only its body grows to the right.
    readonly property int maxWidth: proposal ? 520 : 260
    readonly property real fullWidth: chipRow.implicitWidth + 24
    readonly property bool peek: area.containsMouse && fullWidth > width + 1
    implicitWidth: shown ? Math.min(maxWidth, fullWidth) : 0
    implicitHeight: Appearance.sizes.baseBarHeight
    Behavior on implicitWidth { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    Layout.alignment: Qt.AlignVCenter
    Layout.leftMargin: shown ? 4 : 0
    Layout.maximumWidth: maxWidth

    function send(cmd) {
        Quickshell.execDetached([Quickshell.env("HOME") + "/.config/hypr/custom/scripts/dictate.sh", cmd])
    }

    FileView {
        id: statusFile
        path: root.runDir + "/dictate.status"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: {
            try { root.status = JSON.parse(text()) || ({}) } catch (e) { root.status = ({}) }
            root.now = Date.now() / 1000
        }
        onLoadFailed: root.status = ({})
    }
    Timer {  // expiry of a proposal; also picks up files that appear after the shell started
        interval: 3000
        repeat: true
        running: true
        onTriggered: {
            root.now = Date.now() / 1000
            statusFile.reload()  // safety net: the watch can miss an atomic replace
        }
    }

    Item {
    id: body
    anchors.left: parent.left
    anchors.top: parent.top
    anchors.bottom: parent.bottom
    width: root.peek ? Math.min(600, root.fullWidth) : root.width
    Behavior on width { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
    clip: true

    Rectangle {  // solid under the peek: it covers the bar items to the right
        visible: root.peek || body.width > root.width + 1
        anchors.fill: parent
        anchors.topMargin: 4
        anchors.bottomMargin: 4
        radius: Appearance.rounding.small
        color: Appearance.colors.colLayer0
    }
    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 4
        anchors.bottomMargin: 4
        radius: Appearance.rounding.small
        color: root.proposal ? Qt.rgba(0.85, 0.47, 0.34, 0.18) : Appearance.colors.colLayer1
        border.width: root.peek ? 1 : 0
        border.color: Appearance.colors.colOutlineVariant ?? "#444"
        Behavior on color { ColorAnimation { duration: 150 } }
    }

    RowLayout {
        id: chipRow
        z: 1  // above the chip-wide click area, so the ✕ gets its own clicks
        anchors.left: parent.left  // pinned left with fixed padding: nothing moves when the chip widens
        anchors.leftMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        width: Math.min(parent.width - 24, implicitWidth)
        spacing: 4
        Rectangle {  // Slack presence: full colour even when auto is off (only the text dims)
            visible: root.presence in root.presenceColor && !root.dnd
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 8
            implicitHeight: 8
            radius: 4
            readonly property color c: root.presenceColor[root.presence] ?? "transparent"
            color: root.presence === "away" ? "transparent" : c
            border.width: root.presence === "away" ? 1.5 : 0
            border.color: c
            Behavior on color { ColorAnimation { duration: 200 } }
        }
        MaterialSymbol {  // do not disturb: a moon in the presence colour
            visible: root.dnd && root.presence in root.presenceColor
            text: "bedtime"
            fill: 1
            iconSize: Appearance.font.pixelSize.small
            color: root.presenceColor[root.presence] ?? Appearance.colors.colSubtext
        }
        StyledText {
            id: chipText
            Layout.fillWidth: true
            text: root.label
            elide: Text.ElideRight
            font.pixelSize: Appearance.font.pixelSize.smaller
            font.weight: root.proposal ? Font.DemiBold : Font.Normal
            color: root.proposal ? root.accent
                 : Qt.alpha(Appearance.colors.colOnLayer1, root.autoOn ? 1 : 0.5)
            SequentialAnimation on opacity {
                running: (!!root.proposal || root.asking) && root.shown
                loops: Animation.Infinite
                alwaysRunToEnd: true
                NumberAnimation { to: 0.6; duration: 900; easing.type: Easing.InOutSine }
                NumberAnimation { to: 1; duration: 900; easing.type: Easing.InOutSine }
                onRunningChanged: if (!running) chipText.opacity = 1
            }
        }
        Item {  // auto mode: sparkle, accent colour when on, grey when off; clicking it toggles auto mode
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 18
            implicitHeight: 18
            Rectangle {
                anchors.fill: parent
                radius: width / 2
                color: sparkleArea.containsMouse ? Qt.rgba(0.85, 0.47, 0.34, 0.25) : "transparent"
            }
            MaterialSymbol {
                anchors.centerIn: parent
                text: "auto_awesome"
                iconSize: Appearance.font.pixelSize.small
                fill: root.autoOn ? 1 : 0
                color: root.autoOn ? root.accent : Appearance.colors.colSubtext
                opacity: root.autoOn ? 1 : 0.5
            }
            MouseArea {
                id: sparkleArea
                anchors.fill: parent
                anchors.margins: -3
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.send("statustoggle")
            }
        }
        Item {  // dismiss a proposal (left click elsewhere on the chip accepts it)
            visible: !!root.proposal
            Layout.alignment: Qt.AlignVCenter
            implicitWidth: 18
            implicitHeight: 18
            Rectangle {
                anchors.fill: parent
                radius: width / 2
                color: closeArea.containsMouse ? Qt.rgba(0.85, 0.47, 0.34, 0.25) : "transparent"
            }
            MaterialSymbol {
                anchors.centerIn: parent
                text: "close"
                iconSize: Appearance.font.pixelSize.small
                color: root.accent
            }
            MouseArea {
                id: closeArea
                anchors.fill: parent
                anchors.margins: -3  // a slightly bigger target than the glyph
                z: 2
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.send("statusdismiss")
            }
        }
    }

    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        onClicked: mouse => {
            if (root.proposal) root.send(mouse.button === Qt.LeftButton ? "statusaccept" : "statusdismiss")
            else if (mouse.button === Qt.LeftButton && !root.asking) root.send("statusnow")
        }
    }
    }
}
