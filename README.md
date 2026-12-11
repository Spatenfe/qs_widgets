# quickshell-ii-widgets

Extra bar widgets for the [illogical-impulse](https://github.com/end-4/dots-hyprland) Quickshell
config (end-4's dots-hyprland, Hyprland). Every widget lives in its own folder under
[`widgets/`](widgets) and works on its own, so take only the ones you want.

| Widget | What it does | Needs |
|---|---|---|
| [ubahn](widgets/ubahn) | Next U-Bahn departures (MVG Munich), only at the university and after 4 h of work | NetworkManager, eduroam |
| [jupiter](widgets/jupiter) | JUPITER supercomputer (JSC) status: maintenance, free nodes, your Slurm jobs | a JUPITER account for node data |
| [claude-usage](widgets/claude-usage) | Remaining Claude plan usage (5-hour and weekly limits) | Claude Code, logged in |
| [claude-sessions](widgets/claude-sessions) | Status light for running Claude Code sessions; click to jump to the one that needs you | Claude Code |
| [dictation](widgets/dictation) | Push-to-talk Whisper dictation with live transcript, a spoken Claude assistant and an auto Slack status chip | Lua Hyprland config, GPU recommended |
| [whip](widgets/whip) | Whip crack on double click (and it hurries Claude Code along); toggle in the bar | Lua Hyprland config |

## Install
```bash
git clone <this repo> && cd quickshell-ii-widgets
./install.sh --list
./install.sh ubahn claude-usage          # any subset
```
`install.sh` copies the chosen widgets' files to where they belong and backs up any file it would
overwrite (`<file>.bak-<timestamp>`). It **does not edit your bar layout or Hyprland config**:
each widget's README has the snippet to paste into `modules/ii/bar/BarContent.qml`, and the
Hyprland snippets where needed. Quickshell reloads on save.

Prefer to do it by hand? Copy the folders as listed below.

## Widget folder layout
```
widgets/<name>/
├── README.md          what it does, requirements, install, settings
├── bar/               UI components    -> ~/.config/quickshell/ii/modules/ii/bar/
├── services/          singletons       -> ~/.config/quickshell/ii/services/
├── scripts/           helper scripts   -> ~/.config/quickshell/ii/scripts/
├── ii-config/         helper scripts   -> ~/.config/illogical-impulse/
├── hypr/              Hyprland side    -> ~/.config/hypr/custom/
├── snippets/          Lua to paste into your own ~/.config/hypr/custom/*.lua (not installed)
├── docs/              images for the README (not installed)
└── install-extra.sh   optional extra steps (e.g. Claude Code hooks)
```
Install paths can be changed with `II_DIR`, `II_CONFIG_DIR` and `HYPR_CUSTOM_DIR`.

## Compatibility
Written against illogical-impulse with the Lua Hyprland config (Hyprland 0.56). The widgets use
ii's shared components (`StyledPopup`, `Resource`, `CircleUtilButton`, `Appearance`, …), so they
follow your theme. Widgets without Hyprland snippets should also work with the older hyprlang config.
