# Whip

A whip crack on every fast **double click**, anywhere on the screen, and a bigger slap on a
**triple click**. The bar button switches it on and off.

![Demo](docs/demo.gif)

*Demo: toggle on, two double clicks, a triple click, toggle off. The GIF has no sound, so you'll have to imagine the cracks.*

- Clicks less than 250 ms apart form a chain: the 2nd click plays a random crack (never the same
  one twice in a row), the 3rd plays the big slap.
- With the [dictation](../dictation) overlay running, a lash is drawn at the cursor.
- **Whipping Claude Code:** if the focused window is a kitty running Claude Code, a double click also
  presses Ctrl+B (move the running command to the background) and Ctrl+Enter (send the typed
  message now), and a triple click types `faster!` and sends it.
- Clicks still reach the app underneath.

The on/off state lives in `~/.local/state/whip-click` (`on` / `off`, missing = on). Hyprland reads
it on every crack, so the bar button takes effect immediately.

## Requirements
- [illogical-impulse](https://github.com/end-4/dots-hyprland) with a **Lua** Hyprland config
- PipeWire (`pw-play`)
- for the Claude Code part: kitty, `wtype`, `jq`
- to make the sounds: `ffmpeg` and Python with `numpy`

## Files
| File | Goes to |
|---|---|
| `bar/WhipToggleButton.qml` | `~/.config/quickshell/ii/modules/ii/bar/` |
| `hypr/scripts/whip-claude.sh` | `~/.config/hypr/custom/scripts/` |
| `hypr/scripts/fetch_whips.py`, `import_whips.py`, `make_whip.py` | sound makers, `~/.config/hypr/custom/scripts/` |
| `snippets/keybinds.lua` | paste into `~/.config/hypr/custom/keybinds.lua` |

## Sounds
No audio is included. Hyprland plays `~/.config/hypr/custom/sounds/whip-1.wav … whip-N.wav` (double
click) and `whip-big.wav` (triple click). Make them with one of:

The scripts need `numpy` (and `ffmpeg` for the first two); `uv run --with numpy` saves a venv
(or use the dictation venv, `~/.local/share/dictate/.venv/bin/python`).

```bash
cd ~/.config/hypr/custom/scripts

# Option A: real recordings from Wikimedia Commons (public domain / CC BY 3.0, by Basel and Mike Koenig)
uv run --with numpy fetch_whips.py            # -> ../sounds/commons/whip-1..6.wav, whip-big.wav
cp ../sounds/commons/*.wav ../sounds/

# Option B: your own audio files (any format ffmpeg reads)
uv run --with numpy import_whips.py ~/Downloads/*whip*.mp3       # -> ../sounds/whip-1..N.wav
uv run --with numpy import_whips.py --big FIRST.mp3 SECOND.mp3   # -> ../sounds/whip-big.wav

# Option C: synthesized
uv run --with numpy make_whip.py              # -> ../sounds/synth/
cp ../sounds/synth/*.wav ../sounds/
```
The scripts cut the silence so the crack lands on the click and even out the loudness.
Reload Hyprland after changing the sounds.

## Install
```bash
./install.sh whip
```
Then:
1. append `snippets/keybinds.lua` to `~/.config/hypr/custom/keybinds.lua`, make the sounds (above), reload Hyprland
2. add the button to `modules/ii/bar/BarContent.qml`, e.g. in the right-hand util buttons:
   ```qml
   WhipToggleButton {
       Layout.alignment: Qt.AlignVCenter
   }
   ```
