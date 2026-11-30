// Push-to-talk dictation pill (see ~/.config/hypr/custom/scripts/dictate.py)
// Reads $XDG_RUNTIME_DIR/dictate.state and dictate.preview; shows the live transcript in green
// while dictating, plus a front/back chip (dictate.target) when "go to start/end" is in use.
// Click to load/unload the Whisper model from the GPU. Right-click: short tutorial popup.
// Ask mode (Ctrl+Shift+D, dictate.mode = ask) is drawn in orange: listening -> thinking -> speaking
// with the answer as text; a click while answering stops it. dictate.auth holds a "logged out"
// note: shown in red while idle, and a click then opens a terminal to log in again.
import qs.modules.common
import qs.modules.common.widgets
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

BarGroup {
    id: root

    property string dictState: "offline"  // idle | listening | locked | transcribing | awaiting | loading | unloaded | offline
    property string preview: ""
    property string target: ""  // front | back | "" (wherever the cursor is)
    property string mode: "type"  // type | ask
    property string auth: ""  // "" or e.g. "Claude logged out · run: claude auth login"
    readonly property bool looking: dictState === "looking"  // taking a screenshot for Claude
    readonly property bool thinking: dictState === "thinking" || looking
    readonly property bool speaking: dictState === "speaking"
    readonly property bool asking: (mode === "ask" && (listening || transcribing)) || thinking || speaking
    readonly property color orange: "#f0a070"
    readonly property color red: "#ff6b6b"
    readonly property color accent: asking ? orange : green
    readonly property bool locked: dictState === "locked"  // hands-free (Ctrl + double-tap D)
    readonly property bool listening: dictState === "listening" || locked
    readonly property bool awaiting: dictState === "awaiting"  // typed; listening 2 s for "enter"
    readonly property bool transcribing: dictState === "transcribing"
    readonly property bool active: listening || transcribing || awaiting || thinking || speaking
    readonly property bool dimmed: dictState === "offline" || dictState === "loading" || dictState === "unloaded"
    readonly property color green: "#6fdc8c"
    readonly property string runDir: Quickshell.env("XDG_RUNTIME_DIR")

    property FileView stateFile: FileView {
        path: root.runDir + "/dictate.state"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.dictState = text().trim() || "offline"
        onLoadFailed: root.dictState = "offline"
    }
    property FileView previewFile: FileView {
        path: root.runDir + "/dictate.preview"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.preview = text().trim()
        onLoadFailed: root.preview = ""
    }
    property FileView targetFile: FileView {
        path: root.runDir + "/dictate.target"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.target = text().trim()
        onLoadFailed: root.target = ""
    }
    property FileView modeFile: FileView {
        path: root.runDir + "/dictate.mode"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.mode = text().trim() || "type"
        onLoadFailed: root.mode = "type"
    }
    property FileView authFile: FileView {
        path: root.runDir + "/dictate.auth"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.auth = text().trim()
        onLoadFailed: root.auth = ""
    }
    // the files may not exist yet when the shell starts (daemon still loading)
    property Timer retryTimer: Timer {
        interval: 2000
        repeat: true
        running: root.dictState === "offline" || root.dictState === "loading"
        onTriggered: { root.stateFile.reload(); root.previewFile.reload(); root.targetFile.reload(); root.modeFile.reload(); root.authFile.reload() }
    }

    // Width: natural size up to 420 px, but BarContent lets this pill shrink to the space
    // that is actually free on each screen; the text then elides on the left (pages while Claude speaks).
    MouseArea {
        id: pillArea
        Layout.fillWidth: true
        Layout.minimumWidth: icon.implicitWidth + (targetChip.visible ? targetChip.implicitWidth + 6 : 0) + 12
        Layout.maximumWidth: implicitWidth
        implicitWidth: row.implicitWidth + 12
        implicitHeight: row.implicitHeight
        cursorShape: Qt.PointingHandCursor
        acceptedButtons: Qt.LeftButton | Qt.RightButton

        DictationHelpPopup {
            id: helpPopup
            anchorItem: pillArea
        }
        onClicked: mouse => {
            if (mouse.button === Qt.RightButton) {
                helpPopup.open = !helpPopup.open
                return
            }
            helpPopup.open = false
            if (root.auth !== "" && !root.active) {
                const login = root.auth.split("run: ")[1] || "claude auth login"
                Quickshell.execDetached(["kitty", "--title", "Log in", "sh", "-c", login + "; echo; read -p 'Done. Press Enter to close.' _"])
            } else {
                Quickshell.execDetached([Quickshell.env("HOME") + "/.config/hypr/custom/scripts/dictate.sh", "model"])
            }
        }

        RowLayout {
            id: row
            anchors.fill: parent
            anchors.leftMargin: 6
            anchors.rightMargin: 6
            spacing: 6

            MaterialSymbol {
                id: icon
                Layout.alignment: Qt.AlignVCenter
                fill: root.active ? 1 : 0
                text: root.looking ? "screenshot_monitor"
                    : root.speaking ? "volume_up"
                    : root.thinking ? "psychology"
                    : root.asking ? "forum"
                    : (root.auth !== "" && !root.active) ? "key_off"
                    : root.locked ? "lock"
                    : root.awaiting ? "keyboard_return"
                    : root.transcribing ? "graphic_eq"
                    : (root.dictState === "unloaded" || root.dictState === "offline") ? "voice_over_off"
                    : "record_voice_over"
                iconSize: Appearance.font.pixelSize.large
                color: root.active ? root.accent : root.auth !== "" ? root.red : Appearance.colors.colOnLayer1
                opacity: root.dimmed ? 0.4 : 1
                Behavior on color { ColorAnimation { duration: 150 } }

                SequentialAnimation on scale {
                    running: root.listening || root.awaiting || root.thinking || root.dictState === "loading"
                    loops: Animation.Infinite
                    alwaysRunToEnd: true
                    NumberAnimation { to: 1.18; duration: 450; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 1.0; duration: 450; easing.type: Easing.InOutSine }
                }
            }

            // where the words go: "⇤ front" (start of the field) or "back ⇥" (end of the field)
            Rectangle {
                id: targetChip
                Layout.alignment: Qt.AlignVCenter
                visible: (root.listening || root.transcribing) && root.target !== ""
                implicitWidth: chipRow.implicitWidth + 10
                implicitHeight: chipRow.implicitHeight + 2
                radius: height / 2
                color: "transparent"
                border.width: 1
                border.color: root.green

                RowLayout {
                    id: chipRow
                    anchors.centerIn: parent
                    spacing: 2
                    layoutDirection: root.target === "back" ? Qt.RightToLeft : Qt.LeftToRight
                    MaterialSymbol {
                        text: root.target === "front" ? "first_page" : "last_page"
                        iconSize: Appearance.font.pixelSize.normal
                        color: root.green
                    }
                    StyledText {
                        text: root.target
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        font.weight: Font.DemiBold
                        color: root.green
                    }
                }
            }

            // While Claude speaks, the preview holds the sentence being spoken, shown from its first
            // word. A sentence wider than the pill is shown a page at a time: as many whole words as
            // fit, held still, then the next page at once when the voice reaches the end of this one.
            // While dictating, the text elides on the left so the newest words stay visible.
            Item {
                id: previewBox
                Layout.alignment: Qt.AlignVCenter
                readonly property string shown: !root.active && root.auth !== "" ? root.auth.split(" · ")[0]
                                              : root.thinking && root.preview === "" ? "Thinking…"
                                              : root.awaiting ? "say “enter” to send"
                                              : root.preview !== "" ? root.preview.replace(/\s+/g, " ")  // one line, always
                                              : root.locked ? "Hands-free · Ctrl+D to stop"
                                              : root.listening && root.asking ? "Ask a question…"
                                              : root.listening ? "Listening…" : ""
                readonly property bool paging: root.speaking
                readonly property real charsPerSecond: 25  // the voice speaks ~25 characters per second (measured)
                property string page: ""   // the words on screen while paging
                property int pageStart: 0  // where they start in `shown`
                visible: (root.active || root.auth !== "") && shown !== ""
                clip: true
                // While dictating / answering the pill takes its full width right away, so it doesn't
                // grow word by word; otherwise (logged-out note) it fits the text.
                implicitWidth: root.active ? Layout.maximumWidth : Math.ceil(fullMetrics.advanceWidth) + 1
                implicitHeight: previewText.implicitHeight
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.maximumWidth: 420

                TextMetrics { id: fullMetrics; font: previewText.font; text: previewBox.shown }
                TextMetrics { id: fitMetrics; font: previewText.font }

                // end offset of the longest run of whole words from `from` that fits the pill
                function fitEnd(from) {
                    const re = /\S+/g
                    re.lastIndex = from
                    let end = -1, m
                    while ((m = re.exec(shown)) !== null) {
                        const candidate = m.index + m[0].length
                        fitMetrics.text = shown.slice(from, candidate)
                        if (end >= 0 && fitMetrics.advanceWidth > width)
                            break
                        end = candidate
                    }
                    return end < 0 ? shown.length : end
                }
                function showPage(from) {
                    pageTimer.stop()
                    pageStart = from
                    const end = fitEnd(from)
                    page = shown.slice(from, end).trim()
                    let next = end
                    while (next < shown.length && shown[next] === " ")
                        next++
                    if (next < shown.length) {
                        pageTimer.next = next
                        pageTimer.interval = Math.max(300, Math.round((next - from) / charsPerSecond * 1000))
                        pageTimer.start()
                    }
                }
                function restartPaging() {
                    pageTimer.stop()
                    page = ""
                    if (paging && width > 0)
                        showPage(0)
                }
                onShownChanged: restartPaging()
                onPagingChanged: restartPaging()
                onWidthChanged: if (paging && width > 0) showPage(pageStart)

                Timer {
                    id: pageTimer
                    property int next: 0
                    onTriggered: previewBox.showPage(next)
                }

                StyledText {
                    id: previewText
                    anchors.verticalCenter: parent.verticalCenter
                    width: previewBox.width
                    text: previewBox.paging && previewBox.page !== "" ? previewBox.page : previewBox.shown
                    color: root.active ? root.accent : root.red
                    opacity: root.thinking ? 0.6 : root.preview !== "" && !root.awaiting ? 1 : 0.6
                    font.pixelSize: Appearance.font.pixelSize.small
                    font.italic: root.listening  // live preview; upright = final text
                    textFormat: Text.PlainText
                    wrapMode: Text.NoWrap
                    maximumLineCount: 1
                    // dictation: keep the newest words visible; pages: only a single over-long word elides
                    elide: previewBox.paging ? Text.ElideRight : Text.ElideLeft
                }
            }
        }
    }

}
