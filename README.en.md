<div align="center">

[日本語](README.md) | **English**

<img src="assets/aikensa-logo.svg" alt="AIKENSA" width="96">

# AIKENSA — AI visual inspection

</div>

> **Branch `agc`: the AGC machine.** For the AGC window-seal inspection machine (tray of 5 parts, PLC over Modbus TCP).
> Screens, menus and settings look like those of main; the inspection cycle and its screens are the AGC's (`docs/AGC_PLAN.md`).
> **Always commit, merge and push to the branch `agc`, never to `main`.**

Software that inspects AGC window seals, one tray of 5 at a time, with one camera and AI. The PLC sends the part, lot and
serial number and starts the check. For each position AIKENSA looks whether a part is there and where the end of the seal /
tape is, and answers the PLC: no part / OK / NG. It replaces the earlier AGC program (`AIKENSA_AGC`).

![Inspection screen of the AGC machine (simulated)](frontend/public/manual/agc/en/w-inspection.jpg)

| PLC instruction | What AIKENSA does |
|---|---|
| 1 set check | checks the end of the seal and answers for each position |
| 2 tape check | checks the end of the tape; this result is counted for the lot and sent to MySQL |
| 3 re-inspection | exactly the tape check (not counted) |
| 5 shut down | shuts the PC down, only when switched on in Settings → AGC (off at first) |

- **The PLC always gets an answer**: when an inspection cannot be done, or no part file fits, every position is NG.
- **The PLC chooses the part.** There is no part choice on the screen and no daily check.
- **Screens for inspection and settings** (web UI): for workers and engineers, in Japanese, English and Indonesian
- **Service** (Python): cameras, Modbus TCP server, AI inference, results (on this PC, MySQL)
- **Lock**: a password can protect the settings and part screens; the line goes on while they are locked

Manuals (PDF): [for workers](frontend/public/manual/agc/aikensa-agc-manual-worker-en.pdf) /
[for engineers](frontend/public/manual/agc/aikensa-agc-manual-engineer-en.pdf). The same text is on the screen under **Manual**, top right.

> Current state and next steps: [docs/STATUS.md](docs/STATUS.md)

## Requirements (Windows 10 / 11)

- An NVIDIA graphics card (for the AI) with a recent driver
- **Microsoft Visual C++ runtime** 14.40 or newer ([download](https://aka.ms/vs/17/release/vc_redist.x64.exe)); the setup
  tells you when it is too old
- Python 3.11 (64-bit, python.org), used once to install `uv`; not needed when `uv` is there
- Node.js LTS (builds the screens)
- Git (installation and automatic update)
- For real cameras: The Imaging Source **IC4 GenTL driver for USB3Vision** (IC Imaging Control 4)

Install it outside Documents and Desktop, for example in `C:\AIKENSA`.

## Installation

An AGC machine PC gets the branch **`agc`**; the automatic update follows that branch.

1. Close the old AGC program and stop it from starting with Windows (both use the same camera and Modbus port
   502: they cannot run at the same time).
2. Clone the branch `agc` (do not copy the folder).

   ```powershell
   git clone -b agc https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA
   ```

3. Double-click **`bat\setup.bat`**. At the end it shows `SETUP OK` or the error; the window stays open.
4. Double-click **`bat\create-desktop-shortcut.bat`** for an **AIKENSA** icon on the Desktop.
5. Once, in an administrator PowerShell, let the PLC in (Windows Firewall, TCP 502):

   ```powershell
   C:\AIKENSA\scripts\agc-firewall.ps1
   ```

6. Import the old AGC's parts and its 22 AI models (replace `C:\AIKENSA_AGC` with the old AGC's folder; it is only read). The first command only shows what
   it would do, the second imports (`--results` also takes over the counters):

   ```powershell
   C:\AIKENSA\backend\.venv\Scripts\python.exe -m aikensa agc import-legacy C:\AIKENSA_AGC
   ```

   ```powershell
   C:\AIKENSA\backend\.venv\Scripts\python.exe -m aikensa agc import-legacy C:\AIKENSA_AGC --apply
   ```

7. Start it with the icon. On the first start this PC becomes an **AGC machine**. Follow the **Setup** page:
   name of this PC → cameras (inspection camera) → PLC → AGC parts and AI models → MySQL → lock (password).
   - **Settings → AGC**: the PLC listen address (old AGC: 192.168.3.11) and port 502.
   - **Settings → MySQL**: login and connection test; when the table is missing, **Settings → AGC → Prepare the table**.
   - **Camera colours**: look at the same tray in the old AGC and on the **Inspection** screen. If the old AGC shows red
     and blue swapped, the AI models need a setting changed (docs/AGC_PLAN.md, D).
8. To start with Windows, use `install-autostart.ps1` below.

Every check is listed in [docs/AGC_PLAN.md](docs/AGC_PLAN.md), "D. On the machine".

How to use it is in the **Manual** at the top right of the screen (for workers and for engineers).

## Start and stop

| File in `bat\` | Does |
|---|---|
| `AIKENSA.bat` | starts the service and the full-screen window (the same as the Desktop icon) |
| `AIKENSA-browser.bat` | starts the service and opens the browser |
| `setup.bat` | installs / updates (`setup.bat -Torch cpu` on a PC without NVIDIA) |
| `create-desktop-shortcut.bat` | makes the Desktop icon |
| `remove-desktop-shortcut.bat` | removes it |
| `reset-password.bat` | removes a forgotten engineering password (Settings → Lock) |

- To stop, press **Quit** at the top right. The black window that opens too is the service: closing it stops AIKENSA.
- To start with the Windows logon:

  ```powershell
  .\scripts\install-autostart.ps1
  ```

  Add `-WhatIf` to only look, `-Uninstall` to remove it.

## Automatic update

Every start first updates this folder to the latest state on GitHub (`scripts\update.ps1`) and rebuilds the service and the
screens when needed.

- Without internet, or when files were changed on this PC, it does not update and starts the present version. Nothing is
  thrown away.
- When GitHub does not answer, it is tried for about 1 minute, then AIKENSA starts offline (`AIKENSA_UPDATE_WAIT_S` in
  `.env`, seconds). Results also wait on this PC and are sent by themselves once the MySQL server can be reached.
- To switch it off, write `AIKENSA_AUTO_UPDATE=0` in `.env`. Log: `data\logs\update.log`.
- Pictures, AI models, parts, calibration and the database are in `data\` and never go to GitHub.

## Try it without hardware

```powershell
.\scripts\run.ps1 -Station agcdev
```

This starts an AGC machine with simulated cameras and PLC (Modbus on 127.0.0.1:15020). Open http://127.0.0.1:8000 in the
browser; on **I/O (PLC)** the **virtual PLC** writes part number, lot and instruction, and the tray is inspected.
A demo with drawn trays is `scripts\agc_manual_scene.py` (the manual's pictures are made with it).
Import the parts and models once first (`backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <old AGC folder> -s agcdev --apply`). `-Station dev` is the two-camera station of main.

## Development

```powershell
.\scripts\run.ps1 -Mode dev -Station dev
```

```powershell
.\scripts\check.ps1
```

The first starts with hot reload, the second runs all tests and checks.

| Document | Content |
|---|---|
| [AGENTS.md](AGENTS.md) | guide for developers and AI agents |
| [docs/STATUS.md](docs/STATUS.md) | current state and next steps |
| [docs/AGC_PLAN.md](docs/AGC_PLAN.md) | plan of the AGC machine, decisions, checks on the machine |
| [docs/AGC_LEGACY_NOTES.md](docs/AGC_LEGACY_NOTES.md) | how the earlier AGC program works |
| [docs/DECISIONS.md](docs/DECISIONS.md) | decisions and reasons |
| [docs/WORKFLOW_DESIGN.md](docs/WORKFLOW_DESIGN.md) | adding and setting up parts |
| [docs/ASSISTANT_PLAN.md](docs/ASSISTANT_PLAN.md) | AI assistant and MCP server |
| [docs/LEGACY_NOTES.md](docs/LEGACY_NOTES.md) | how the earlier programs work |
| [PROPOSAL.md](PROPOSAL.md) | the first plan |
