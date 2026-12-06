# Deye Widget

A small Windows desktop widget that shows the live state of a **Deye hybrid inverter**: grid, battery, load and (optionally) solar. It talks to the inverter's Solarman Wi-Fi stick **directly over your local network**, with no cloud, account or Solarman app.

<p>
  <img src="docs/screenshots/widget-dark.png" width="300" alt="Widget, dark theme">
  <img src="docs/screenshots/widget-light.png" width="300" alt="Widget, light theme with the solar node">
</p>

> Unofficial project, not affiliated with or endorsed by Deye or Solarman. The widget only **reads** data from the inverter and never changes its settings. Use at your own risk.

## Features

- **Energy-flow diagram**: grid, inverter, battery and UPS load, with animated flow dots. A solar node can be turned on in settings for systems with PV panels.
- **Battery runtime estimate**: "until empty" while discharging (down to the inverter's shutdown SOC) and "until full" while charging.
- **Outage alerts**: Windows notifications when the grid goes down or comes back, and when the battery is low.
- **History and charts**: power and battery charge over 24 hours, with outages marked. A month view shows daily grid energy split into day and night tariff zones, the cost, a month forecast and outage totals. Data can be exported to CSV.
- **Two-zone tariff**: set your day and night prices, the night hours and the currency, or use a single price.
- **Automatic discovery**: finds the logger on your network and reads its serial number, so there is nothing to type in.
- **Dark, light or system theme**; Ukrainian and English UI.
- Sits on the desktop layer behind other windows. Resize with Ctrl+mouse wheel or in settings, adjust opacity, and get it back automatically if it ends up off-screen.
- Tray icon showing the battery percentage and grid state. Optional start with Windows.
- **Automatic updates** from this repository's releases, verified by SHA-256 checksum. They can be turned off in settings.

<p>
  <img src="docs/screenshots/stats-day-dark.png" width="420" alt="24-hour statistics">
  <img src="docs/screenshots/stats-month-light.png" width="420" alt="Month statistics with day/night tariff">
</p>
<sub>Statistics screenshots use generated demo data.</sub>

## Supported hardware

Built and tested on a **Deye SUN-6K-SG05LP1-EU** (single-phase low-voltage hybrid) with an **LSW-5** Wi-Fi stick logger. It should work with other Deye single-phase hybrids (SUN-xK-SG0xLP1 family) and with LSW-3 or LSE loggers that serve Solarman V5 on TCP port 8899. Three-phase models use a different register map and are not supported yet. Pull requests are welcome; see [Adding a model](#adding-a-model).

The PC and the logger must be on the same local network.

## Install

Download `DeyeWidget-Setup-x.y.z.exe` from [Releases](../../releases) and run it. The installer:

- installs to `C:\Program Files\Deye Widget` and needs admin rights;
- offers to start the widget with Windows.

On first launch the widget searches the network for the logger and connects by itself. If it finds several loggers, or none, open **Settings → Connection** and press **Search**, or enter the logger IP and serial by hand. The serial is printed on the stick's label.

Settings, history and the icon are stored in `%APPDATA%\DeyeWidget`.

To uninstall, open **Windows Settings → Apps**, select **Deye Widget** and press **Uninstall**. This also removes the `%APPDATA%\DeyeWidget` folder and the autostart entry.

## Run from source

Requires Python 3.10 or newer on Windows.

```
pip install -r requirements.txt
pythonw main.pyw
```

### Build the installer

```
pip install -r requirements.txt pyinstaller
winget install JRSoftware.InnoSetup
python build.py
```

The result is `dist\DeyeWidget-Setup-<version>.exe`. The version comes from `deye_widget/__init__.py`.

### Release a new version

Releases are built by GitHub Actions ([.github/workflows/release.yml](.github/workflows/release.yml)):

1. Set the new version in `deye_widget/__init__.py`.
2. Write the release notes in `docs/releases/vX.Y.Z.md`. If the file is missing, GitHub generates notes from the commits.
3. Commit, then push a tag `vX.Y.Z` that matches the version.

The workflow builds the installer on a Windows runner and publishes the release with it. Installed widgets pick it up on their next update check. To build without releasing, run the workflow by hand from the Actions tab: the installer is attached to the run.

## How it works

The logger accepts Modbus RTU requests wrapped in Solarman V5 frames on TCP port 8899. The widget reads blocks of holding registers every 10 seconds; the interval is configurable. [deye_widget/inverter.py](deye_widget/inverter.py) lists the registers used.

Discovery first sends the standard `WIFIKIT-214028-READ` UDP broadcast to port 48899. Firewalls often block the reply, so it also scans each local /24 subnet for port 8899 and asks every host that answers for its logger serial.

### History accuracy

Neither the logger nor the inverter keeps a day-by-day archive that can be read locally. The inverter does keep **lifetime energy counters**, and the widget uses them, so nothing is lost while the PC is off:

- The first reading after a gap gives the exact energy used during the whole gap. Monthly totals and costs therefore stay exact.
- The part of the gap since midnight is exact too, from the inverter's daily counters.
- Only how the rest of the gap's energy spreads over hours and days is unknown. The widget spreads it evenly. Those days are hatched in the month chart, and so is their tariff split, because it follows from the spread.
- Power and battery-charge curves, and outage times, exist only for periods when the widget was running. Periods without readings are hatched on the 24-hour charts.
- Costs are an estimate. Your utility's meter is authoritative.

## Project layout

```
main.pyw                  entry point
deye_widget/
  app.py                  main window, animation, tray, notifications
  solarman.py             Solarman V5 client
  inverter.py             register map, polling thread
  discovery.py            UDP + TCP network discovery
  render.py               diagram and icon rendering (Pillow)
  charts.py               line and bar charts
  history.py              SQLite history and month aggregation
  tariff.py               one-zone or two-zone tariff
  settings_window.py      settings
  stats_window.py         statistics window
  theme.py  i18n.py  ui.py  winutil.py  toast.py
tools/
  discover.py             command-line logger search
  dump_registers.py       raw register dump for mapping new models
build.py  installer.iss   PyInstaller + Inno Setup build
```

## Adding a model

Run `python tools/dump_registers.py <logger-ip>` and compare the values with what your inverter's display or the Solarman app shows. Register addresses are kept in `read_status()` in [deye_widget/inverter.py](deye_widget/inverter.py).

## Translations

All UI text lives in [deye_widget/i18n.py](deye_widget/i18n.py). To add a language, copy the `"en"` dictionary in `STRINGS` under a new code and add that code with the language's name to `LANGUAGES`.

## Українською

Віджет для робочого столу Windows, що показує стан гібридного інвертора Deye: мережу, батарею, навантаження і, за потреби, сонячну генерацію. Він працює напряму через Wi-Fi логер Solarman у локальній мережі, без хмари.

Можливості:

- оцінка часу роботи від батареї;
- сповіщення про зникнення та появу світла;
- графіки за добу й місяць;
- двозонний тариф і вартість електроенергії;
- автоматичний пошук логера в мережі;
- темна та світла теми.

Встановіть `DeyeWidget-Setup-x.y.z.exe` з [Releases](../../releases). Під час першого запуску віджет сам знайде логер. Якщо цього не сталося, відкрийте **Налаштування → Підключення → Знайти**.

## Privacy

The widget has no telemetry, analytics or accounts, and it makes only these network connections:

- **To the logger on your local network**, to read inverter data: Solarman V5 over TCP port 8899. Network discovery also sends a UDP broadcast to port 48899 and checks hosts in your local subnets for port 8899. This traffic never leaves your network.
- **To GitHub** (`api.github.com` and `github.com`), to check this repository's releases for a new version: on start and every 12 hours. Downloading an update uses the same servers. The request contains only the standard HTTP headers, with the widget's version in the User-Agent. GitHub sees your IP address, as with any website; see the [GitHub Privacy Statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement). Turn off **Settings → General → Updates → Check for updates automatically** to stop these requests.

Inverter readings, history and settings are stored only on your PC, in `%APPDATA%\DeyeWidget`.

## Code signing policy

Releases are not code-signed yet. Free code signing through the SignPath Foundation has been applied for.

- Installers are built from this repository's source by GitHub Actions ([release.yml](.github/workflows/release.yml)) when a version tag is pushed, never on a developer's PC.
- The only binaries released are `DeyeWidget.exe` and the installer `DeyeWidget-Setup-x.y.z.exe`. Third-party components bundled with them (Python, Tcl/Tk, Pillow, pystray) are open source; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Team roles:

- Committers and reviewers: [ArtemYo8283](https://github.com/ArtemYo8283)
- Approvers: [ArtemYo8283](https://github.com/ArtemYo8283)

Changes from other contributors are merged only through reviewed pull requests.

## License

[MIT](LICENSE). The Windows build bundles third-party components under their own licences: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

"Deye" and "Solarman" are trademarks of their respective owners. They are used here only to describe compatibility.
