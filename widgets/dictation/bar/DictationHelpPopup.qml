// Short tutorial for dictation + Ask Claude, opened by right-clicking the dictation pill.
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
    readonly property real columnWidth: 560
    readonly property real columnGap: 32
    readonly property real contentWidth: columnWidth * 2 + columnGap
    readonly property real sayWidth: 235  // inside a column: what to do / say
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

            RowLayout {  // two columns: dictation + basics | screen, windows, files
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
                    Tip { accent: root.orange; say: "Any key press or click"; does: "Stops the answer" }
                    Tip { accent: root.orange; say: "Watch the pill"; does: "Shows what Claude is doing right now" }
                    Tip { accent: root.orange; say: "News, weather, scores"; does: "Searches the web (a bit slower)" }
                    Tip { accent: root.orange; say: "“Show me / pull up …”"; does: "Opens it in a Firefox tab" }

                    Divider {}

                    Section { icon: "mouse"; title: "This pill"; keys: ""; accent: Appearance.colors.colOnSurfaceVariant }
                    Tip { say: "Left click"; does: "Load / unload speech model, stop answer" }
                    Tip { say: "Right click"; does: "This help" }
                    Tip { say: "Red key icon"; does: "Claude logged out; click to log in" }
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

                    Section { icon: "screenshot_monitor"; title: "Screen & text"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“What's this?”  “Point at …”"; does: "Looks at your screen and draws on it" }
                    Tip { accent: root.orange; say: "Select text, “translate this”"; does: "Replaces it; “explain this” answers aloud" }
                    Tip { accent: root.orange; say: "“Fix the grammar”"; does: "Rewrites what you just dictated" }
                    Tip { accent: root.orange; say: "“Write a paragraph about …”"; does: "Types at the cursor, chimes when done" }
                    Tip { accent: root.orange; say: "Terminal: “how do I …”"; does: "Types the command, never runs it" }

                    Divider {}

                    Section { icon: "web_asset"; title: "Windows"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“Show me a recipe / a plot”"; does: "Popup with text or image, copy buttons" }
                    Tip { accent: root.orange; say: "“Show me my kitty config”"; does: "Editable code window; Ctrl+S or “save it”" }
                    Tip { accent: root.orange; say: "“Change the port to 8080”"; does: "Edits the open window, keeps your edits" }
                    Tip { accent: root.orange; say: "“In the corner”  “side by side”"; does: "Places, moves, resizes windows (any app)" }
                    Tip { accent: root.orange; say: "Esc or close"; does: "Closes a popup or code window" }

                    Divider {}

                    Section { icon: "folder_open"; title: "Files & commands"; keys: ""; accent: root.orange }
                    Tip { accent: root.orange; say: "“Add milk to my shopping list”"; does: "Reads and edits files, backed up first" }
                    Tip { accent: root.orange; say: "“How much disk space is free?”"; does: "Runs commands; no sudo, deletes to trash" }
                    Tip { accent: root.orange; say: "Off limits"; does: "~/.ssh, keyrings, passwords, browser profiles" }
                }
            }
        }
    }
}
