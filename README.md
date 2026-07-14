# Final Hit Tracker

Count Marvel Rivals **final hits** from the on-screen kill icons — no game injection, just screen capture + image matching.

Made by Dirac.

---

## Features

- Live final-hit counter overlay
- Detection zone calibration (frozen screen snip)
- Game resolution presets: **1080p**, **1440p**, **2160p**
- Pause / resume / reset from a small control window

---

## Requirements

- Windows 10 / 11
- Python **3.12+** (to run from source)
- Marvel Rivals in **borderless windowed** mode (recommended)

---

## Install from source

```powershell
git clone https://github.com/AdityaGupta3011/final-hit-tracker.git
cd final-hit-tracker

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.main
```

Or double-click `Run Final Hit Tracker.bat` after the venv is set up.

---

## Download the Windows exe

Grab the latest `FinalHitTracker.exe` from
[Releases](https://github.com/AdityaGupta3011/final-hit-tracker/releases).

1. Put the exe in its own folder
2. Run it
3. Set **Game resolution**, recalibrate, then **Start tracking**

Windows SmartScreen may warn on unsigned builds — More info → Run anyway.

---

## First-time setup in the app

1. Set **Game resolution** to match Marvel Rivals (`1080p` / `1440p` / `2160p`)
2. Click **Recalibrate detection zone**
3. Draw a box around the kill icon near the **centre-right** of the screen — the one with **2 crossed swords**
4. Keep the box **snug**, with a little **padding** around the icon
5. Click **Save zone**, then **Start tracking**

Optional:

- Uncheck **Lock overlay position** to drag the counter overlay
- **Hardcode pixel values** to edit the zone as numbers
- Rebuild after changing resolution or HUD scale

---

## Package a Windows `.exe`

```powershell
.\build.ps1
```

Output: `dist\FinalHitTracker.exe`

The exe writes `config.json` and copies templates beside itself on first run.

---

## How resolutions work

| Setting | Effect |
|---------|--------|
| Game resolution (in app) | Sets the profile used for template scaling |
| Detection zone | Stored as fractions of the game window so it adapts with window size |
| Overlay position | Screen pixels — may need a quick drag after changing monitors |

Recalibrate if you change in-game resolution, HUD scale, or monitors.

---

## Project layout

```
src/                 App + detector + UI
templates/           Red + white final-hit icon templates
config.example.json  Default config shipped with the project
requirements.txt     Python dependencies
FinalHitTracker.spec PyInstaller one-file build
build.ps1            Build helper
```

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Capture is black / no detections | Use **borderless windowed**, not exclusive fullscreen |
| Wrong area | Recalibrate with the game visible; box the crossed-swords kill icon |
| Overlay in the wrong place | Unlock → drag → lock |
| Windows SmartScreen on exe | Unsigned builds — More info → Run anyway |

---

## Privacy

The app only watches a small region of your screen for the final-hit icons. It does not modify Marvel Rivals, read game memory, or send data online.

---

## License

MIT — see [LICENSE](LICENSE).
