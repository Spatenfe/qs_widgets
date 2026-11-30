# quickshell-ii-widgets

Extra bar widgets for the [illogical-impulse](https://github.com/end-4/dots-hyprland) Quickshell
config (end-4's dots-hyprland). Every widget lives in its own directory and works on its own, so
take only the ones you want.

| Widget | What it shows |
|---|---|
| [claude-usage](claude-usage) | Remaining Claude plan usage (5-hour session and weekly limits) |
| [claude-sessions](claude-sessions) | A status light for running Claude Code sessions: working / needs approval / done; click to jump to it |

## Install
```bash
git clone <this repo> && cd quickshell-ii-widgets
./install.sh claude-usage claude-sessions     # any subset
```
`install.sh` copies the widget's QML files into `~/.config/quickshell/ii` (set `II_DIR` for
another location) and backs up any file it would overwrite. It does **not** edit your bar: each
widget's README has the snippet to paste into `modules/ii/bar/BarContent.qml`.

Manual install works too: copy `<widget>/bar/*` to `modules/ii/bar/` and `<widget>/services/*`
to `services/`.

## Layout
```
<widget>/
├── README.md          what it does, requirements, bar snippet
├── bar/               UI components   -> modules/ii/bar/
├── services/          singletons      -> services/
└── install-extra.sh   optional: hooks / scripts outside the Quickshell config
```
