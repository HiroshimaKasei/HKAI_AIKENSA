# AIKENSA Complete — AI外観検査システム

Universal, configuration-driven visual inspection platform for weatherstrip / seal parts.
Replaces the legacy AIKENSA 7号機 and 2号機・3号機 (`AIKENSA23_GO`) programs with one codebase:
**Python backend** (cameras, PLC I/O, AI inference, results) + **web UI** (operator and engineering
screens) + **MCP server** for AI agents (off by default; 設定 → エージェント).

> Status: **Phases 0, 1a and 1b done:** calibration wizard with the live two-camera merge, and the recipe engine with
> legacy parity. **Phase 2 core done on simulated hardware:** the 品番選択 / 検査 screens, the inspection cycle and
> the results DB with the MySQL outbox. Also done: Settings (cameras, image, regions, PLC timing, MySQL) and
> 拘束 / 梱包 per part. The current to-do list is [docs/STATUS.md](docs/STATUS.md); see also
> [PROPOSAL.md](PROPOSAL.md), [docs/DECISIONS.md](docs/DECISIONS.md) and
> [docs/WORKFLOW_DESIGN.md](docs/WORKFLOW_DESIGN.md).

## Requirements (Windows 10/11)

- Python 3.11 (64-bit) from python.org — only used once to install `uv` (AIKENSA itself runs on uv's own Python 3.11);
  not needed if `uv` is already installed
- Node.js LTS (to build the UI)
- Git (to install with `git clone` and for the automatic update)
- For real cameras: The Imaging Source **IC4 GenTL driver for USB3Vision** (IC Imaging Control 4)
- Windows 11 includes Microsoft Edge WebView2 (used by the full-screen station window)

## Quick start

```powershell
.\scripts\setup.ps1                                   # one time (and after every update)
.\scripts\run.ps1 -Station dev                        # simulated cameras + virtual inspect button
```

Without a PowerShell prompt: double-click **`bat\setup.bat`**. Its window stays open at the end and shows
`SETUP OK` or the error. (Double-clicking / "Run with PowerShell" on `setup.ps1` itself closes the window as soon as it
stops, so an error cannot be read.)

Open http://127.0.0.1:8000 — or add `-App` for the full-screen station window.

| Station | Hardware |
|---|---|
| `dev` | replays images from `data\samples\cam1` + synthetic camera, simulated I/O (`setup.ps1 -SamplesFrom <folder>` fills the samples) |
| `devcalib` | two simulated cameras showing rendered calibration boards (run `python -m aikensa calib synth-scene -s devcalib` once) — try the calibration wizard without hardware |
| `lab` | this engineering PC: two DFK 33UX178 (IC4) cameras, simulated I/O |
| `7go` / `23go` | production stations (7号機 / 2号機・3号機) |

Pick the station per PC with `AIKENSA_STATION` in `.env`, or `-Station` on the scripts.
Which physical camera is cam1 (left) / cam2 (right) is chosen on the **Settings** page (by serial).

## Double-click start and shortcuts

**First time on a PC:** double-click `bat\setup.bat` (install), then `bat\create-desktop-shortcut.bat`. It puts an **AIKENSA** shortcut (with the
AIKENSA logo) on the Desktop; double-clicking that shortcut starts AIKENSA and opens it.

| File (`bat\` folder) | Does |
|---|---|
| `setup.bat` | installs / updates everything (`setup.ps1`); window stays open with the result (`setup.bat -Torch cpu` without an NVIDIA GPU) |
| `create-desktop-shortcut.bat` | creates the Desktop shortcut to `AIKENSA.bat` (`… 7go` for a station, `-Browser` to open the web browser instead, `-StartMenu` to add Start-menu entries too) |
| `remove-desktop-shortcut.bat` | removes those shortcuts again (`… 7go` for the station one) |
| `AIKENSA.bat` | server + full-screen station window (`AIKENSA.bat 7go` for a specific station) |
| `AIKENSA-browser.bat` | server + the UI in the default web browser |

Shortcuts made before the launchers moved into `bat\` (2026-12-09) point to the old place: run
`create-desktop-shortcut.bat` again.

The console window that opens is the server: closing it stops AIKENSA. To stop AIKENSA from the full-screen
window, press **終了** (top right) and confirm: cameras and PLC are released, the window and the console close,
and auto-start does not restart it until the next logon. If AIKENSA already runs (autostart), the
launchers only open the window. Same from PowerShell: `.\scripts\create-shortcuts.ps1 -Station 7go -WhatIf`.

## Start automatically with Windows

```powershell
.\scripts\install-autostart.ps1 -Station 7go -WhatIf   # preview
.\scripts\install-autostart.ps1 -Station 7go           # install (current user, no admin needed)
.\scripts\install-autostart.ps1 -Uninstall
```

Then enable automatic sign-in for the station's Windows user (`netplwiz`).

## Automatic update at start

Every production start (`run.ps1`, the `.bat` launchers, the autostart task) first runs `scripts\update.ps1`: when
this folder is a **git clone** with an upstream branch, it fetches and fast-forwards to the latest source
(`git merge --ff-only`), re-syncs the backend if `backend\pyproject.toml` / `uv.lock` changed (installed extras and
PyTorch build kept) and rebuilds the web UI if `frontend\` changed. It never blocks the start and never discards
anything: offline, local edits to tracked files or local commits → a warning and the current version starts.
Log: `data\logs\update.log`. Not run in `-Mode dev` or while AIKENSA is already running.

```powershell
.\scripts\update.ps1 -DryRun          # fetch and show what would change
.\scripts\run.ps1 -Station 7go -NoUpdate   # skip once;  AIKENSA_AUTO_UPDATE=0 in .env = off for good
```

Install a station with `git clone <repo-url> AIKENSA_COMPLETE` (not by copying the folder), then `setup.ps1`.
Inspection images, models, calibration, the database and `.env` live in `data\` / `.env` and are never in git.

## Development

```powershell
.\scripts\run.ps1 -Mode dev -Station dev    # backend auto-reload + UI hot reload on http://localhost:5173
.\scripts\check.ps1                         # everything CI runs (lint, tests, configs, API types, UI build)
```

Developer and AI-agent guide: [AGENTS.md](AGENTS.md). Legacy behaviour reference: [docs/LEGACY_NOTES.md](docs/LEGACY_NOTES.md).
