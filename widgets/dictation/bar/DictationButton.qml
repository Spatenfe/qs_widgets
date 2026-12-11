// Push-to-talk dictation pill (see ~/.config/hypr/custom/scripts/dictate.py)
// Reads $XDG_RUNTIME_DIR/dictate.state and dictate.preview; shows the live transcript in green
// while dictating, plus a front/back chip (dictate.target) when "go to start/end" is in use.
// Click: while dictating, stop and throw it away (nothing typed / asked); while Claude speaks,
// the whole answer in a popup until the next click; while it thinks, stop the answer; otherwise
// load/unload the speech model. Middle-click: history + typed questions in the left sidebar.
// Right-click: overview popup.
// Ask mode (Ctrl+Shift+D, dictate.mode = ask) is drawn in orange: listening -> thinking -> speaking
// with the answer as text. dictate.auth holds a "logged out"
// note: shown in red while idle, and a click then opens a terminal to log in again.
import qs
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
    property string pending: ""  // "" or "To Anna (Slack): … · say “yes”": an item waiting for yes (the daemon adds the prompt)
    property var notes: ({})  // notes recorder (Ctrl+Alt+D): {recording: {started} | null, popup: {state, title, …}}
    readonly property bool notesRecording: !!notes.recording
    readonly property var notesPopup: notes.popup ?? ({})
    readonly property bool notesPopupShown: notesPopup.state === "polishing" || notesPopup.state === "done"
    property string notesElapsed: ""  // "12:34" while recording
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
    property int previewMaxWidth: 420  // the live text's cap; the bar sets a large one where the pill can fill the room
    property bool useCritter: true  // test: the little pixel creature (DictationCritter.qml) instead of the symbol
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
    property FileView pendingFile: FileView {
        path: root.runDir + "/dictate.pending"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: root.pending = text().trim()
        onLoadFailed: root.pending = ""
    }
    property FileView notesFile: FileView {
        path: root.runDir + "/dictate.notes"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: {
            try { root.notes = JSON.parse(text()) } catch (e) { root.notes = ({}) }
        }
        onLoadFailed: root.notes = ({})
    }
    property Timer notesClock: Timer {
        interval: 1000
        repeat: true
        triggeredOnStart: true
        running: root.notesRecording
        onTriggered: {
            const s = Math.max(0, Math.floor(Date.now() / 1000 - (root.notes.recording?.started ?? Date.now() / 1000)))
            const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = s % 60
            root.notesElapsed = (h > 0 ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(sec).padStart(2, "0")
        }
        onRunningChanged: if (!running) root.notesElapsed = ""
    }
    property var timers: ({})  // {next: {label, at} | null}: the soonest voice timer
    property real timerLeft: -1  // seconds until it fires; -1 = none / already due
    readonly property bool timerShown: timerLeft > 0 && timerLeft <= 3599  // ceil() < 3600: never "60:00"
    // re-reads the countdown and re-arms the one-shot clock: coarse wake-up (1 h before) while far away,
    // 1 s ticks only while the chip is visible, nothing once it is due or when there is no timer
    function timerRefresh() {
        const at = timers && timers.next ? Number(timers.next.at) : NaN
        const left = at - Date.now() / 1000
        if (!(left > 0)) { timerLeft = -1; timerClock.stop(); return }
        timerLeft = left
        timerClock.interval = left > 3599 ? Math.min((left - 3599) * 1000 + 50, 2000000000) : 1000
        timerClock.restart()
    }
    property FileView timersFile: FileView {
        path: root.runDir + "/dictate.timers"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: {
            try { root.timers = JSON.parse(text()) || ({}) } catch (e) { root.timers = ({}) }
            root.timerRefresh()
        }
        onLoadFailed: { root.timers = ({}); root.timerRefresh() }
    }
    property Timer timerClock: Timer {
        repeat: false
        onTriggered: root.timerRefresh()
    }
    // a tip about an advanced feature ({text, t} in dictate.tip): shown for 10 s while idle. The pill hides
    // it by itself once t is older than that, whether or not the daemon has cleared the file.
    property var tip: ({})
    property real tipNow: Date.now() / 1000
    readonly property bool tipShown: !active && !!tip.text && tipNow - Number(tip.t) >= 0 && tipNow - Number(tip.t) < 10
    function tipRefresh() {
        tipNow = Date.now() / 1000
        const left = tip.text ? Number(tip.t) + 10 - tipNow : -1
        if (left > 0) { tipClock.interval = left * 1000 + 50; tipClock.restart() } else tipClock.stop()
    }
    property FileView tipFile: FileView {
        path: root.runDir + "/dictate.tip"
        watchChanges: true
        onFileChanged: reload()
        onLoaded: {
            try { root.tip = JSON.parse(text()) || ({}) } catch (e) { root.tip = ({}) }
            root.tipRefresh()
            if (root.tipShown) critter.hop()
        }
        onLoadFailed: { root.tip = ({}); root.tipRefresh() }
    }
    property Timer tipClock: Timer {
        repeat: false
        onTriggered: root.tipRefresh()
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
        onTriggered: { root.stateFile.reload(); root.previewFile.reload(); root.targetFile.reload(); root.modeFile.reload(); root.authFile.reload(); root.pendingFile.reload(); root.notesFile.reload(); root.timersFile.reload(); root.tipFile.reload() }
    }

    // Width: natural size up to 420 px, but BarContent lets this pill shrink to the space
    // that is actually free on each screen; the text then elides on the left (pages while Claude speaks).
    MouseArea {
        id: pillArea
        Layout.fillWidth: true
        Layout.minimumWidth: (root.useCritter ? critter.implicitWidth : icon.implicitWidth) + (targetChip.visible ? targetChip.implicitWidth + 6 : 0)
                             + (notesChip.visible ? notesChip.implicitWidth + 6 : 0) + (timerChip.visible ? timerChip.implicitWidth + 6 : 0) + 12
        Layout.maximumWidth: implicitWidth
        implicitWidth: row.implicitWidth + 12
        implicitHeight: row.implicitHeight
        cursorShape: Qt.PointingHandCursor
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton

        DictationHelpPopup {
            id: helpPopup
            anchorItem: pillArea
        }
        DictationAnswerPopup {
            id: answerPopup
            anchorItem: pillArea
            speaking: root.speaking
        }
        NotesPopup {  // after a notes recording: what should Claude do with them?
            anchorItem: pillArea
            notes: root.notesPopup
        }
        NotesLiveWindow {  // live bullets while recording (pill click toggles it)
            anchorItem: pillArea
            elapsed: root.notesElapsed
        }
        onClicked: mouse => {
            if (mouse.button === Qt.MiddleButton) {
                GlobalStates.sidebarLeftOpen = !GlobalStates.sidebarLeftOpen
                return
            }
            if (mouse.button === Qt.RightButton) {
                helpPopup.open = !helpPopup.open
                return
            }
            if (root.tipShown && mouse.button === Qt.LeftButton) {  // click on a tip: the overview with all of them
                helpPopup.open = true
                return
            }
            helpPopup.open = false
            const dictate = Quickshell.env("HOME") + "/.config/hypr/custom/scripts/dictate.sh"
            if (answerPopup.open) {  // second click: close the full answer
                answerPopup.open = false
            } else if (root.speaking) {  // the whole answer, not just the sentence being spoken
                answerPopup.open = true
            } else if (root.listening || root.transcribing || root.awaiting) {
                Quickshell.execDetached([dictate, "discard"])  // stop, nothing gets typed or asked
            } else if (root.thinking) {
                Quickshell.execDetached([dictate, "model"])  // stops the answer being thought out
            } else if (root.notesRecording) {
                Quickshell.execDetached([dictate, "noteslive"])  // live bullets; never stops the recording
            } else if (root.notesPopupShown) {
                Quickshell.execDetached([dictate, "notesclose"])  // closes the notes popup (not the model)
            } else if (root.auth !== "" && !root.active) {
                const login = root.auth.split("run: ")[1] || "claude auth login"
                Quickshell.execDetached(["kitty", "--title", "Log in", "sh", "-c", login + "; echo; read -p 'Done. Press Enter to close.' _"])
            } else {
                Quickshell.execDetached([dictate, "model"])  // also stops an answer being thought out
            }
        }

        RowLayout {
            id: row
            anchors.fill: parent
            anchors.leftMargin: 6
            anchors.rightMargin: 6
            spacing: 6

            DictationCritter {
                id: critter
                visible: root.useCritter
                Layout.alignment: Qt.AlignVCenter
                mood: root.dictState === "loading" ? "waking"
                    : root.dimmed ? "asleep"
                    : root.speaking ? "speaking"
                    : root.looking ? "looking"
                    : root.thinking ? "thinking"
                    : root.transcribing ? "transcribing"
                    : (root.listening || root.awaiting) ? "listening"
                    : root.pending !== "" ? "waiting"
                    : root.auth !== "" ? "sad"
                    : "idle"
                // Claude orange; green while dictating, red when logged out
                color: root.active && !root.asking ? root.green
                    : (root.auth !== "" && !root.active) ? root.red
                    : "#d97757"
                opacity: root.dimmed ? 0.5 : 1
                Behavior on color { ColorAnimation { duration: 150 } }
            }

            MaterialSymbol {
                id: icon
                visible: !root.useCritter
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

            // notes recording (Ctrl+Alt+D): red dot + elapsed time, beside whatever else the pill shows
            Rectangle {
                id: notesChip
                Layout.alignment: Qt.AlignVCenter
                visible: root.notesRecording || root.notesPopup.state === "polishing"
                implicitWidth: notesRow.implicitWidth + 10
                implicitHeight: notesRow.implicitHeight + 2
                radius: height / 2
                color: Qt.rgba(1, 0.42, 0.42, 0.15)
                RowLayout {
                    id: notesRow
                    anchors.centerIn: parent
                    spacing: 4
                    Rectangle {
                        width: 7; height: 7; radius: 3.5
                        color: root.red
                        SequentialAnimation on opacity {
                            running: root.notesRecording
                            loops: Animation.Infinite
                            NumberAnimation { to: 0.3; duration: 700 }
                            NumberAnimation { to: 1; duration: 700 }
                        }
                    }
                    StyledText {
                        text: root.notesRecording ? root.notesElapsed : "notes…"
                        font.pixelSize: Appearance.font.pixelSize.smaller
                        font.weight: Font.DemiBold
                        font.features: { "tnum": 1 }
                        color: root.red
                    }
                }
            }

            // soonest voice timer: "⏱ mm:ss" countdown (hidden once it reaches 0)
            Rectangle {
                id: timerChip
                Layout.alignment: Qt.AlignVCenter
                visible: root.timerShown
                implicitWidth: timerText.implicitWidth + 10
                implicitHeight: timerText.implicitHeight + 2
                radius: height / 2
                color: Qt.rgba(1, 1, 1, 0.08)
                StyledText {
                    id: timerText
                    anchors.centerIn: parent
                    readonly property int s: Math.max(0, Math.ceil(root.timerLeft))
                    text: "⏱ " + String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0")
                    font.pixelSize: Appearance.font.pixelSize.smaller
                    font.weight: Font.DemiBold
                    font.features: { "tnum": 1 }
                    color: Appearance.colors.colSubtext
                }
                HoverHandler { id: timerHover }
                StyledToolTip { extraVisibleCondition: timerHover.hovered; text: root.timers.next?.label ?? "" }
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
                readonly property string shown: root.tipShown && root.pending === "" && root.auth === "" ? "Tip: " + root.tip.text
                                              : !root.active && root.pending !== "" ? root.pending.replace(/\s+/g, " ")
                                              : !root.active && root.auth !== "" ? root.auth.split(" · ")[0]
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
                visible: (root.active || root.auth !== "" || root.pending !== "" || root.tipShown) && shown !== ""
                clip: true
                // While dictating / answering the pill takes its full width right away, so it doesn't
                // grow word by word; otherwise (logged-out note) it fits the text.
                implicitWidth: root.active ? Layout.maximumWidth : Math.ceil(fullMetrics.advanceWidth) + 1
                implicitHeight: previewText.implicitHeight
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.maximumWidth: root.previewMaxWidth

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
                    color: root.active ? root.accent : root.pending !== "" ? root.orange
                           : root.auth === "" && root.tipShown ? Appearance.colors.colSubtext : root.red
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
