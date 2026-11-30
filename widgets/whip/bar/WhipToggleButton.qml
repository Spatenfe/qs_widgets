import qs.modules.common
import qs.modules.common.widgets
import QtQuick
import Quickshell
import Quickshell.Io

// Turns the whip crack on a fast double click (bigger slap on a triple click) on and off.
// The effect itself lives in ~/.config/hypr/custom/keybinds.lua, which reads this state
// file on every crack: "on" / "off" (missing = on).
CircleUtilButton {
    id: root
    property bool enabledState: true
    toggled: enabledState
    onClicked: {
        enabledState = !enabledState
        stateFile.setText(enabledState ? "on\n" : "off\n")
    }

    property FileView stateFile: FileView {
        path: Quickshell.env("HOME") + "/.local/state/whip-click"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: root.enabledState = text().trim() !== "off"
    }

    MaterialSymbol {
        horizontalAlignment: Qt.AlignHCenter
        fill: root.enabledState ? 1 : 0
        text: root.enabledState ? "back_hand" : "do_not_touch"
        iconSize: Appearance.font.pixelSize.large
        color: root.enabledState ? Appearance.colors.colOnPrimary : Appearance.colors.colOnLayer2
    }
}
