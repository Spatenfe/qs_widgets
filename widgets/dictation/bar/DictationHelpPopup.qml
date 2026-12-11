// Overview of dictation + Ask Claude, opened by right-clicking the dictation pill: three columns
// (dictation, asking and the pill | screen, windows, files | messages, sessions, Claude tab).
// Looks like the bar's StyledPopup, opens centered below `anchorItem` (the pill) on that
// pill's screen. Closes on click, when the pointer leaves it, or after a minute.
import qs.modules.common
import qs.modules.common.widgets
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland

LazyLoader {
    id: root
    property bool open: false
    property Item anchorItem
    property color green: "#6fdc8c"
    property color orange: "#f0a070"
    readonly property real columnWidth: 420
    readonly property real columnGap: 28
    readonly property real contentWidth: columnWidth * 3 + columnGap * 2
    readonly property real sayWidth: 180  // inside a column: what to do / say
    readonly property color muted: Appearance.colors.colOnSurfaceVariant
    active: open

    // header: icon + title on the left, the shortcut as a chip on the right
    component Section: RowLayout {
        id: sec
        property string icon
        property string title
        property string keys
        property color accent
        Layout.fillWidth: true
        Layout.bottomMargin: 4
        spacing: 8
        MaterialSymbol {
            text: sec.icon
            iconSize: Appearance.font.pixelSize.larger
            color: sec.accent
            fill: 1
        }
        StyledText {
            text: sec.title
            font.pixelSize: Appearance.font.pixelSize.normal
            font.weight: Font.Bold
            color: Appearance.colors.colOnLayer1
        }
        Item { Layout.fillWidth: true }
        Rectangle {
            visible: sec.keys !== ""
            implicitWidth: keyText.implicitWidth + 16
            implicitHeight: keyText.implicitHeight + 6
            radius: height / 2
            color: Qt.rgba(sec.accent.r, sec.accent.g, sec.accent.b, 0.15)
            StyledText {
                id: keyText
                anchors.centerIn: parent
                text: sec.keys
                font.pixelSize: Appearance.font.pixelSize.smaller
                font.weight: Font.DemiBold
                color: sec.accent
            }
        }
    }

    // one row: what to do / say (accent) | what happens (muted)
    component Tip: RowLayout {
        id: tip
        property string say
        property string does
        property color accent: Appearance.colors.colOnLayer1
        Layout.fillWidth: true
        spacing: 12
        StyledText {
            Layout.preferredWidth: root.sayWidth
            Layout.alignment: Qt.AlignTop
            wrapMode: Text.Wrap
            text: tip.say
            font.pixelSize: Appearance.font.pixelSize.small
            font.weight: Font.DemiBold
            color: tip.accent
        }
        StyledText {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            wrapMode: Text.Wrap
            text: tip.does
            font.pixelSize: Appearance.font.pixelSize.small
            color: Appearance.colors.colOnSurfaceVariant
        }
    }

    component Divider: Rectangle {
        Layout.fillWidth: true
        Layout.topMargin: 10
        Layout.bottomMargin: 10
        implicitHeight: 1
        color: Appearance.colors.colLayer0Border
    }

    component: PanelWindow {
        id: win
        readonly property var barWindow: root.anchorItem.QsWindow.window
        screen: barWindow.screen
        color: "transparent"
        anchors { top: true; left: true }
        exclusionMode: ExclusionMode.Ignore
        exclusiveZone: 0
        WlrLayershell.namespace: "quickshell:popup"
        WlrLayershell.layer: WlrLayer.Overlay
        implicitWidth: bg.implicitWidth + Appearance.sizes.elevationMargin * 2
        implicitHeight: bg.implicitHeight + Appearance.sizes.elevationMargin * 2
        margins {
            top: Appearance.sizes.barHeight
            left: {
                const p = root.anchorItem.mapToItem(null, root.anchorItem.width / 2, 0)
                return Math.max(0, Math.min(barWindow.width - implicitWidth, p.x - implicitWidth / 2))
            }
        }
        mask: Region { item: bg }

        StyledRectangularShadow { target: bg }
        Rectangle {
            id: bg
            readonly property real pad: 18
            anchors.fill: parent
            anchors.margins: Appearance.sizes.elevationMargin
            implicitWidth: root.contentWidth + pad * 2
            implicitHeight: content.implicitHeight + pad * 2
            color: Appearance.m3colors.m3surfaceContainer
            radius: Appearance.rounding.normal
            border.width: 1
            border.color: Appearance.colors.colLayer0Border

            HoverHandler {
                id: hover
                onHoveredChanged: if (!hovered) root.open = false  // moved away after reading
            }
            TapHandler { onTapped: root.open = false }
            Timer {
                running: root.open && !hover.hovered
                interval: 60000
                onTriggered: root.open = false
            }

            RowLayout {  // three columns
                id: content
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: bg.pad }
                spacing: 0

                ColumnLayout {
                    Layout.preferredWidth: root.columnWidth
                    Layout.alignment: Qt.AlignTop
                    spacing: 6

                    Section { icon: "record_voice_over"; title: "Dictation"; keys: "Ctrl + D"; accent: root.green }
                    Tip { accent: root.green; say: "Hold, speak, release"; does: "Types into the focused text field" }
                    Tip { accent: root.green; say: "Ctrl + double-tap D"; does: "Hands-free; Ctrl + D again ends it" }
                    Tip { accent: root.green; say: "“… enter”"; does: "Presses Return, also up to 2 s later" }
                    Tip { accent: root.green; say: "“Go to the start / end”"; does: "Keeps typing at the front / back" }

                    Divider {}

                    Section { icon: "forum"; title: "Ask Claude"; keys: "Ctrl + Shift + D"; accent: root.orange }
                    Tip { accent: root.orange; say: "Hold, ask, release"; does: "Spoken answer; follow-ups keep context" }
                    Tip { accent: root.orange; say: "Ctrl + D or Ctrl + Shift + D"; does: "Stops the answer" }
                    Tip { accent: root.orange; say: "News, weather, scores"; does: "Searches the web (a bit slower)" }
                    Tip { accent: root.orange; say: "“Show me / pull up …”"; does: "Opens it in a Firefox tab" }

                    Divider {}

                    Section { icon: "mouse"; title: "This pill"; keys: ""; accent: root.muted }
                    Tip { say: "Click while dictating"; does: "Stops; nothing is typed or asked" }
                    Tip { say: "Click while it speaks"; does: "The whole answer; click again to close" }
                    Tip { say: "Click while it thinks"; does: "Stops the answer" }
                    Tip { say: "Click while recording notes"; does: "Live bullet points" }
                    Tip { say: "Click otherwise"; does: "Loads / unloads the speech model" }
                    Tip { say: "Middle click"; does: "Claude tab (history, typed questions)" }
                    Tip { say: "Right click"; does: "This overview" }
                    Tip { say: "Status chip (auto Slack status)"; does: "Click: accept a proposal, else auto on / off; right click: dismiss" }
                    Tip { say: "Red key icon"; does: "Claude logged out; click to log in" }
                    Tip { say: "Grey “Tip: …” in the pill"; does: "Hint about a feature you haven't used; click for this overview" }
                }

                Rectangle {  // column divider
                    Layout.fillHeight: true
                    Layout.leftMargin: root.columnGap / 2
                    Layout.rightMargin: root.columnGap / 2
                    implicitWidth: 1
                    color: Appearance.colors.colLayer0Border
                }

                ColumnLayout {
                    Layout.preferredWidth: root.columnWidth
                    Layout.alignment: Qt.AlignTop
                    spacing: 6

                    Section { icon: "screenshot_monitor"; title: "Screen, pages & text"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“What's this?”  “Point at …”"; does: "Looks at your screen and draws on it" }
                    Tip { accent: root.orange; say: "“Summarize this page / PDF”"; does: "Reads the whole page open in Firefox" }
                    Tip { accent: root.orange; say: "Select text, “translate this”"; does: "Replaces it; “explain this” answers aloud" }
                    Tip { accent: root.orange; say: "“Fix the grammar”"; does: "Rewrites what you just dictated" }
                    Tip { accent: root.orange; say: "“Write a paragraph about …”"; does: "Types at the cursor, chimes when done" }
                    Tip { accent: root.orange; say: "Terminal: “how do I …”"; does: "Types the command, never runs it" }

                    Divider {}

                    Section { icon: "web_asset"; title: "Windows"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“Show me a recipe / a plot”"; does: "Popup with text or image, copy buttons" }
                    Tip { accent: root.orange; say: "“Show me my kitty config”"; does: "Editable code window; Ctrl+S or “save it”" }
                    Tip { accent: root.orange; say: "“In the corner”  “side by side”"; does: "Places, moves, resizes windows" }
                    Tip { accent: root.orange; say: "Esc or close"; does: "Closes a popup or code window" }

                    Divider {}

                    Section { icon: "folder_open"; title: "Files & commands"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“Add milk to my shopping list”"; does: "Reads and edits files, backed up first" }
                    Tip { accent: root.orange; say: "“How much disk space is free?”"; does: "Runs commands; no sudo, deletes to trash" }
                    Tip { accent: root.orange; say: "Off limits"; does: "~/.ssh, keyrings, passwords, browser profiles" }
                    Tip { accent: root.orange; say: "“How is my Jupiter job doing?”"; does: "Reads your jobs and logs (open ssh jupiter)" }
                    Tip { accent: root.orange; say: "“What's in my project folder on Jupiter?”"; does: "Runs read-only commands there (ls, grep, tail…)" }
                    Tip { accent: root.orange; say: "“Cancel my eval job on Jupiter”"; does: "Shows the command; “yes” / Ctrl+Shift+A runs it" }
                    Tip { accent: root.orange; say: "“Tell me when job 123 finishes”"; does: "Notification + spoken note; reads the log if it failed" }
                    Tip { accent: root.orange; say: "“Remind me in 20 minutes to stretch”"; does: "Spoken + notification then; “what timers do I have?”" }
                    Tip { accent: root.orange; say: "“At 3 tell Simon on Slack I'm leaving”"; does: "Read back, set after “yes”; sent then" }
                    Tip { accent: root.orange; say: "“When train_v3 finishes, check the loss and tell me”"; does: "Checks then, read-only; answer starts “Timer:”" }
                }

                Rectangle {  // column divider
                    Layout.fillHeight: true
                    Layout.leftMargin: root.columnGap / 2
                    Layout.rightMargin: root.columnGap / 2
                    implicitWidth: 1
                    color: Appearance.colors.colLayer0Border
                }

                ColumnLayout {
                    Layout.preferredWidth: root.columnWidth
                    Layout.alignment: Qt.AlignTop
                    spacing: 6

                    Section { icon: "chat"; title: "Messages"; keys: "Slack · Discord"; accent: root.orange }
                    Tip { accent: root.orange; say: "“Tell Anna on Slack I'm late”"; does: "Sent in the background, as you" }
                    Tip { accent: root.orange; say: "“Message Max on Discord: …”"; does: "Discord comes up for ~2 s to type it" }
                    Tip { accent: root.orange; say: "Orange text in the pill"; does: "Waiting: “send” / “yes” / Ctrl+Shift+A, or “cancel”" }
                    Tip { accent: root.orange; say: "“Yes, send her that”"; does: "Longer replies work too; “make it shorter” edits" }
                    Tip { accent: root.orange; say: "“Send her ~/notes.pdf”, “… this PDF”"; does: "Attaches files (Slack); always asks first" }
                    Tip { accent: root.orange; say: "“What did Anna write on Slack?”"; does: "Reads the chat" }
                    Tip { accent: root.orange; say: "“Set my status to lunch for an hour”"; does: "Slack status, clears itself" }

                    Divider {}

                    Section { icon: "radio_button_checked"; title: "Notes"; keys: "Ctrl + Alt + D"; accent: "#ff6b6b" }
                    Tip { accent: "#ff6b6b"; say: "Ctrl + Alt + D"; does: "Records mic + computer audio; again to stop" }
                    Tip { accent: "#ff6b6b"; say: "Click the pill meanwhile"; does: "Live bullet points in a corner window" }
                    Tip { accent: "#ff6b6b"; say: "When it stops"; does: "Raw + tidy notes in Obsidian/Notes, who said what" }
                    Tip { accent: "#ff6b6b"; say: "“Summary”, “to-do list”, …"; does: "Type or say what Claude should do with them" }
                    Tip { accent: "#ff6b6b"; say: "Others in the call"; does: "Ask them before you record" }

                    Divider {}

                    Section { icon: "terminal"; title: "Claude Code sessions"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“Tell the cluster session to …”"; does: "Types it into that session, presses Enter" }
                    Tip { accent: root.orange; say: "“… as a draft”"; does: "Pastes it without sending" }

                    Divider {}

                    Section { icon: "neurology"; title: "Claude tab"; keys: "Middle click"; accent: root.muted }
                    Tip { say: "Every dictation and answer"; does: "Copy it, or paste it into your last window" }
                    Tip { say: "Type a question"; does: "Answered there in text, never spoken" }
                    Tip { say: "Send / Cancel"; does: "For a chat message that's waiting" }
                }
            }
        }
    }
}
