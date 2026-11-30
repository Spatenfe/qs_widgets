# U-Bahn departures (MVG)

The next U-Bahn departures from your station in the bar, shown only when it's time to go home.
The bar shows the line badge and the minutes until the next train; hover for the next four with
destination, delay and platform; click to refresh.

![Demo](docs/demo.gif)

Out of the box it shows the **U6 from Garching-Forschungszentrum** (TUM Garching campus). The
widget only appears while **all** of these are true:

1. you are connected to **eduroam on a known access point** (at the university, not eduroam elsewhere)
2. it is between **14:00 and 23:00**
3. your **first eduroam connection today was at least 4 hours ago** (you've done a day's work)

Data comes from the public MVG departures API (`mvg.de/api/bgw-pt/v3/departures`), polled every
minute while the widget is active and not at all otherwise.

## How "at the university" works
`uni-ap-learn.sh` compares the BSSID (MAC address) of the eduroam access point you're connected to
against `~/.config/illogical-impulse/uni-access-points.txt`. While you're on a known access point it
adds every eduroam access point it can see, so the list grows as you walk around the campus.

**First run:** the list starts empty. Once you're at the university, run
```bash
~/.config/illogical-impulse/uni-ap-learn.sh --learn
```
to add the access points around you. Repeat in other buildings if the widget doesn't show there.

"First eduroam connection today" is read by `eduroam-first-login.sh` from the NetworkManager journal
(`journalctl -u NetworkManager --since today`), so it survives reboots and Quickshell restarts.

## Requirements
- [illogical-impulse](https://github.com/end-4/dots-hyprland) Quickshell config
- NetworkManager (`nmcli`) with an eduroam connection named `eduroam`
- permission to read the system journal (on Arch: be in the `wheel` or `systemd-journal` group)
- `curl`

## Files
| File | Goes to |
|---|---|
| `bar/MvgDepartureIndicator.qml` | `~/.config/quickshell/ii/modules/ii/bar/` |
| `services/MvgDepartures.qml` | `~/.config/quickshell/ii/services/` |
| `ii-config/uni-ap-learn.sh` | `~/.config/illogical-impulse/` |
| `ii-config/eduroam-first-login.sh` | `~/.config/illogical-impulse/` |

## Install
```bash
./install.sh ubahn
```
Then add to `modules/ii/bar/BarContent.qml`:
```qml
BarGroup {
    Layout.alignment: Qt.AlignVCenter
    visible: MvgDepartures.active
    MvgDepartureIndicator {}
}
```

## Settings
At the top of `services/MvgDepartures.qml`:

| Property | Default | |
|---|---|---|
| `stationId` | `de:09184:460` | MVG global station ID, see below |
| `stationName` | `Garching-Forschungszentrum` | shown in the popup |
| `line` | `U6` | line to show (also the badge text) |
| `activeFromHour` / `activeUntilHour` | `14` / `23` | time window |
| `minHoursAtWork` | `4` | hours since today's first eduroam login |

To find a station ID:
```bash
curl -s 'https://www.mvg.de/api/bgw-pt/v3/locations?query=Marienplatz' | jq '.[] | select(.type=="STATION") | {name, globalId}'
```
For a tram or bus, change `transportTypes=UBAHN` in the `fetcher` command (e.g. `TRAM`, `BUS`, `SBAHN`),
and the badge colour (`#005f95`, U6 blue) in `MvgDepartureIndicator.qml`.

> The MVG API is not officially documented and may change.
