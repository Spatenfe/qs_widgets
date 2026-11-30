# JUPITER status (JSC)

Status of the **JUPITER Booster** supercomputer at the Jülich Supercomputing Centre in the bar:
maintenance state, free nodes and your own Slurm jobs.

![Demo](docs/demo.gif)

![How to read the widget](docs/jupiter-widget-guide.png)

- **Bar:** a ring for the share of Booster nodes online (green > 90 %, amber > 40 %, else red; without
  node data it takes the overall status colour) and the number of free nodes.
- **Popup:** overall status (red = maintenance now, amber = maintenance in the next 48 h, green = ok),
  login node reachability, Booster health from the JSC status page, free/total nodes with a
  busy/free/down bar, a two-week maintenance timeline, your running and queued jobs, and minutes since
  the last update. Click the bar icon to refresh.

## Where the data comes from
`scripts/jupiter/jupiter_status.py` runs periodically and prints one JSON line:

- **Public, always:** the JSC status API (`status.jsc.fz-juelich.de/api/`) for health and planned
  maintenance, and a TCP probe of port 22 on the login nodes.
- **Node and job data, only while you are logged in:** JUPITER login needs 2FA, so the script
  **never opens a new SSH connection**. It only reuses an SSH ControlMaster that is already open
  (your normal `ssh jupiter` session, including kitty's `kitten ssh`), and runs `sinfo`,
  `scontrol show reservation`, `squeue -u $USER` and `sacct -u $USER` through it. With no open
  session the popup shows "ssh jupiter for live nodes".

## Requirements
- [illogical-impulse](https://github.com/end-4/dots-hyprland) Quickshell config
- `python3` (standard library only)
- a JUPITER account and an SSH host alias with connection sharing, e.g. in `~/.ssh/config`:
  ```
  Host jupiter
      HostName login06.jupiter.fz-juelich.de
      User <your JuDoor username>
      ControlMaster auto
      ControlPath ~/.ssh/cm-%C
      ControlPersist 8h
  ```

## Files
| File | Goes to |
|---|---|
| `bar/JupiterStatusIndicator.qml`, `bar/JupiterModule.qml` | `~/.config/quickshell/ii/modules/ii/bar/` |
| `services/JupiterStatus.qml` | `~/.config/quickshell/ii/services/` |
| `scripts/jupiter/jupiter_status.py` (+ tests) | `~/.config/quickshell/ii/scripts/jupiter/` |

## Install
```bash
./install.sh jupiter
```
Then add to `modules/ii/bar/BarContent.qml`:
```qml
BarGroup {
    Layout.alignment: Qt.AlignVCenter
    JupiterStatusIndicator {}
}
```

## Settings
At the top of `scripts/jupiter/jupiter_status.py`:

| Setting | Default | |
|---|---|---|
| `SERVICE_IDS` | `[49]` | status-page services to watch (49 = JUPITER Booster, 68 = JUPITER Cluster) |
| `LOGIN_HOSTS` | login06, login02 | login nodes to probe |
| `SSH_HOSTS` | `jupiter`, `jupiter2` | your `~/.ssh/config` aliases, tried in order |
| `AMBER_WINDOW` | 48 h | how early upcoming maintenance turns the status amber |

With small changes to these, it should also work for other JSC systems (JURECA, JUWELS) on the same status page.

## Tests
```bash
python3 -m unittest discover -s ~/.config/quickshell/ii/scripts/jupiter
```
