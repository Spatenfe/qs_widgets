# Dictation + voice assistant

Push-to-talk dictation into any text field with Whisper running locally, plus a spoken Claude
assistant, on Hyprland. The bar pill shows the live transcript while you talk.

![Demo](docs/demo.gif)

*Demo: the pill's states played back (no microphone in a screen recording): live transcript while dictating, then a question to Claude and the spoken answer, shown a page at a time.*

## Keys
| Keys | What |
|---|---|
| hold **Ctrl+D** | dictate; release types it into the focused field |
| **Ctrl** + double-tap **D** | hands-free; Ctrl+D again ends it |
| hold **Ctrl+Shift+D** | ask Claude; the answer is spoken |
| click the pill | load/unload Whisper from the GPU (or stop an answer) |
| right-click the pill | cheat sheet |

Dictation commands: "… enter" (presses Return, also up to 2 s later), "go to the start / end".

Right-clicking the pill opens this cheat sheet:

![Cheat sheet](docs/cheat-sheet.png)

> Ctrl+D is normally EOF/logout in terminals; this binding shadows it. The keybinds are only
> active once the setup has run, so other machines keep the normal Ctrl+D.

## The bar pill
| Look | State |
|---|---|
| green, live text | dictating |
| orange: listening → thinking → speaking | ask mode, answer shown as text |
| red note while idle | the assistant's CLI is logged out; click to open a terminal and log in |

While active the pill keeps one width (up to 420 px, less if the bar is short of space) instead of
growing word by word; long answers are shown a page at a time, in step with the voice.

## The assistant
Claude can look at the screen and draw on it (circles, arrows, boxes), rewrite selected text or the
last dictation, type at the cursor (commands in terminals are typed, never run), open Firefox tabs,
search the web, read/edit files (backed up to `~/.local/share/dictate/backups` first), run shell
commands (no sudo/rm; deletes go to the trash), and show answers in a popup or an editable code
window. Drawings and windows come from the overlay (`hypr/overlay/shell.qml`), a separate Quickshell
instance.

## Requirements
- [illogical-impulse](https://github.com/end-4/dots-hyprland) with a **Lua** Hyprland config (`~/.config/hypr/custom/*.lua`)
- `uv`, PipeWire (`pw-cat`), `wtype`, `wl-clipboard`, `grim`, `qs`
- Claude Code CLI, logged in (`claude auth login`); `gemini` or `codex` also work as backends
- an NVIDIA GPU is recommended (Whisper large-v3-turbo); it falls back to the CPU
- optional: Firefox

## Files
| File | Goes to |
|---|---|
| `bar/DictationButton.qml`, `bar/DictationHelpPopup.qml` | `~/.config/quickshell/ii/modules/ii/bar/` |
| `hypr/scripts/dictate.py`, `dictate.sh` | daemon (Whisper, recording, typing) and its launcher |
| `hypr/scripts/ask.py` | the assistant: Claude CLI, voice (Kokoro / Piper), drawing, typing, windows |
| `hypr/scripts/screen_mcp.py` | the `look_at_screen` tool for Claude |
| `hypr/scripts/attachments.py` | checks and describes files attached to Slack messages (refuses keys and private folders) |
| `hypr/scripts/ask_backup.py` | backs up files before Claude edits them |
| `hypr/scripts/make_sounds.py` | generates the "done" chimes |
| `hypr/scripts/dictate-setup.sh` | one-time setup |
| `hypr/overlay/shell.qml` | drawings, answer popup, code window (also draws the [whip](../whip) lash) |
| `snippets/keybinds.lua`, `execs.lua`, `rules.lua` | paste into your `~/.config/hypr/custom/` files |

All `hypr/` files go to `~/.config/hypr/custom/`.

## Install
```bash
./install.sh dictation
~/.config/hypr/custom/scripts/dictate-setup.sh     # venv, Whisper, voices, chimes (~ a few GB)
```
Then:
1. append `snippets/keybinds.lua`, `snippets/execs.lua` and `snippets/rules.lua` to the files of the
   same name in `~/.config/hypr/custom/`, and reload Hyprland (it autostarts the daemon and overlay)
2. add the pill to `modules/ii/bar/BarContent.qml`. It needs a row that knows how much space is
   free, or it slides under the indicators on the right on narrow screens. For example, right of
   the workspaces:
   ```qml
   RowLayout {
       id: rightCenterRow
       anchors {
           top: parent.top
           bottom: parent.bottom
           left: middleCenterGroup.right
           leftMargin: 4
       }
       // stop before the right-hand indicators (their implicitWidth, to avoid a binding loop)
       width: Math.max(0, root.width - rightSectionRowLayout.implicitWidth - x - 12)
       spacing: 4

       DictationButton {
           Layout.alignment: Qt.AlignVCenter
           Layout.fillWidth: true
           Layout.minimumWidth: 40
           Layout.maximumWidth: implicitWidth
       }
       Item { Layout.fillWidth: true }
   }
   ```
   and anchor the right-hand area's `left` to `rightCenterRow.right`.

Runtime state is in `$XDG_RUNTIME_DIR/dictate.*`, the log in `$XDG_RUNTIME_DIR/dictate.log`.

## Settings
Environment of the daemon:

| Variable | Default | |
|---|---|---|
| `DICTATE_MODEL` | `large-v3-turbo` | Whisper model |
| `DICTATE_LANG` | auto-detect | dictation language |
| `DICTATE_ASK_BACKEND` | `claude` | `claude`, `gemini` or `codex` |
| `DICTATE_ASK_MODEL` | `sonnet` | model for answers |
| `DICTATE_LOOK_MODEL` | `opus` | model for looking at the screen |
| `DICTATE_VOICE`, `DICTATE_VOICE_SPEED` | `af_heart`, `1.375` | text-to-speech voice and speed |
| `DICTATE_DONE_SOUND` | `4-glass` | chime |

The setup downloads the Kokoro voices (English) and the German Piper voice *thorsten*; change the
`HF=` lines in `dictate-setup.sh` for another Piper voice.
