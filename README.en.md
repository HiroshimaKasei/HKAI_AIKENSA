<div align="center">

[日本語](README.md) | **English**

<img src="assets/aikensa-logo.svg" alt="AIKENSA" width="96">

# AIKENSA — AI visual inspection

</div>

Software that inspects the clips of weatherstrip / seal parts with one to eight cameras and AI (this branch is the universal version: [plan](docs/UNIVERSAL_PLAN.md)). It checks that every clip is there,
the clip pitch, half-inserted and flipped clips, side markings and other markings, and judges OK / NG. Everything about a
part is configuration, so new parts are added on the screen.

It replaces the earlier AIKENSA programs of 7号機 and 2号機・3号機 with one program.

- **Screens for inspection and settings** (web UI): for workers and engineers, in Japanese, English and Indonesian
- **Inspection builder**: judges several parts in one large merged image with one press (placed in a column, a row or a grid)
- **Service** (Python): cameras, PLC inputs and outputs, AI inference, results (on this PC, MySQL)
- **AI assistant Ai-chan**: answers how to use AIKENSA and why a part was NG, typed or spoken; takes orders if you allow it
  (off at first)
- **MCP server**: the way in for AI agents (off at first)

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

1. Clone it to the place you want (do not copy the folder).

   ```powershell
   git clone https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA
   ```

2. Double-click **`bat\setup.bat`**. At the end it shows `SETUP OK` or the error; the window stays open.
3. Double-click **`bat\create-desktop-shortcut.bat`** for an **AIKENSA** icon on the Desktop.
4. Start it with the icon and follow the **Setup** page: name of this PC → cameras → lens → homography → parts.
5. Parts come from a **part package (.zip)** made on another PC: **Parts & recipes → Export / import**.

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
.\scripts\run.ps1 -Station dev
```

This starts with simulated cameras and PLC. Open http://127.0.0.1:8000 in the browser. With `-Station devcalib` you can
practise the calibration.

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
| [docs/DECISIONS.md](docs/DECISIONS.md) | decisions and reasons |
| [docs/WORKFLOW_DESIGN.md](docs/WORKFLOW_DESIGN.md) | adding and setting up parts |
| [docs/ASSISTANT_PLAN.md](docs/ASSISTANT_PLAN.md) | AI assistant and MCP server |
| [docs/LEGACY_NOTES.md](docs/LEGACY_NOTES.md) | how the earlier programs work |
| [PROPOSAL.md](PROPOSAL.md) | the first plan |
