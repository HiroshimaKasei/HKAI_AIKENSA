# AIKENSA user manual — for engineers

## Introduction {#intro}

<!-- line -->
This manual is for the engineers who install, set up and maintain AIKENSA: the PC, cameras, calibration, PLC, parts (recipes), AI models, data collection and maintenance. For the workers' screens (daily check, select part, inspection, results) see "For workers".

### How it works

1. Two cameras (DFK 33UX178, 3072×2048) take a picture of the part.
2. Each image is corrected for lens distortion, then merged by a homography onto one **canvas** (6751×3638 px, in the template board's coordinates).
3. The part image is cut from the canvas with the part's **crop area**.
4. The part's **recipe** (steps such as detection, classification and pitch measurement) runs on the part image and gives OK / NG / RECHECK.
5. The result is stored in this PC's database and image folder, and sent to MySQL (the central server).

### Where settings are stored

Settings live in two places: the part file and this PC. Always be aware which one you are changing.

| Stored in | What | To other PCs |
|---|---|---|
| Part file (`data/parts/<customer>/<vehicle>/<part>.yaml`) | Recipe, variants, crop area, windows, mm/px, nominals, tolerances, bundle / pack intervals, result display time, inspection timer, AI settings | Moved with a part package (.zip) |
| This PC (`data/settings/<station id>/`) | Camera roles, image settings, PLC address and timing, display, running time, image retention, MySQL | Set on each PC |
| Calibration (`data/calibration/<station id>/`) | Lens calibration, homographies, manual adjustment | Set on each PC (only the offset per part travels in a part package) |

> [!IMPORTANT] Saving to the part file changes every station
> Values saved on the part screens go into the part file and reach every station that uses that part file (when moved with a package). Every save keeps the previous version in the history, and **Undo (n)** brings it back.

> [!NOTE] About Undo (n)
> **Undo (n)** on any card of the part screens undoes **the part file's last change**, whatever it was, not only that card's change.

### Menu

| Menu | What it is for |
|---|---|
| Setup | Checklist for preparing a new PC |
| Parts & recipes | Every setting of a part; export and import of part packages |
| Models | AI model status, import, linking and history |
| Detection viewer | Run a recipe on one image without inspecting |
| Data acquisition | Save images for training |
| Calibration | Lens calibration, homography, merged canvas |
| I/O (PLC) | Input / output states and events |
| Settings | This PC's settings (cameras, image, PLC, MySQL and more) |
| System | Version, folders, station file |

<!-- end -->
<!-- agc -->
This manual is for the engineers who install, set up and maintain AIKENSA on the AGC inspection machine: the PC, cameras, PLC (Modbus TCP), parts, AI models, data collection and maintenance. For the workers' screens (inspection, select part, results) see "For workers".

### How it works

1. The PLC connects to AIKENSA over Modbus TCP (AIKENSA is the server, the PLC the client) and writes the part number, lot, serial and an **instruction**.
2. When an instruction to inspect arrives, AIKENSA takes one new picture from the inspection camera (cam1, DFK 33UX178, 3072×2048). It does no lens correction and merges no pictures.
3. The 5 **positions** of the **part file** with the PLC's part number are cut from the camera picture.
4. The AI looks at each position to see if there is a part. A position without a part is "none": neither OK nor NG.
5. Where there is a part, its left end and right end are checked. The AI finds the point of the end and the point of the mark. When the sideways difference between them, **Δx** (px), is inside the range set for the part, the end is OK. When it is outside the range, or a point is not found, it is NG. An end that is switched off is not checked.
6. None / OK / NG of each position is written to the PLC's registers, and the "state" last of all ([I/O (PLC)](#io)).
7. The result is stored in this PC's database and image folder. The OK / NG of the tape check are counted and also sent to MySQL (the central server).

| PLC instruction | What AIKENSA does |
|---|---|
| 0 (idle) | Sets the results it wrote for the PLC back to 0 |
| 1 (set check) | Checks the position of the ends of the parts. Not counted |
| 2 (tape check) | Checks the position of the ends of the tape. Counted and sent to MySQL |
| 3 (re-inspection) | Exactly the same check as the tape check. Normally not counted (can be chosen for each part) |
| 5 (shut down PC) | Switches the PC off, only when this is on in [Settings → AGC](#agc) (default: off = only logged) |

> [!IMPORTANT] When it cannot inspect, AIKENSA answers NG for every position
> The PLC does not have to wait even when no camera picture comes, an AI model cannot be used, or no part file has the PLC's part number. The answer is then NG for every position. This tray is not counted and not sent to MySQL.

> [!NOTE] What this machine does not have
> There is no daily check, no choosing of the part on the screen, no calibration and no detection viewer. The PLC always chooses the part.

### Where settings are stored

The settings are in `data` in the AIKENSA folder of this PC. They do not go to other PCs by themselves.

| Stored in | What | Where to change it |
|---|---|---|
| Part file (`data/agc/parts/<ID>.yaml`, one file per part) | The 5 positions, the tray markers, the check values (range of Δx, threshold and so on), the PLC part number, the model slots and class names it uses | [Parts & recipes](#parts) |
| Earlier part files (`data/agc/part_history/<ID>/`) | The file as it was before each save | Parts & recipes → History |
| This PC (`data/settings/<station id>/`) | `agc.yaml` = Settings → AGC, `io.yaml` = DIO, `cameras.yaml` = camera assignment, `camera_controls.yaml` = image. Running time and image storage too | [Settings](#settings) |
| MySQL connection (`data/settings/mysql.yaml`) | Server, user ID, password (encrypted) | [Settings → MySQL](#mysql) |
| AI models (`data/models/`) | The model files, and which slot uses which file | [Command](#models) |
| Inspection results | Database (`data/db/aikensa.sqlite3`) and images (`data/images/<date>/agc/`) | — |

### Menu

The four "Production" screens (Dashboard, Select part, Inspection, Results) are for the workers. Engineers use the "Engineering" screens.

| Menu | What it is for |
|---|---|
| Setup | Checklist for preparing a new PC |
| Parts & recipes | Positions and check values of each part, test, history |
| Models | List of the registered AI models (view only) |
| Data acquisition | Save camera pictures only |
| I/O (PLC) | The PLC's Modbus registers, DIO, events |
| Settings | This PC's settings (cameras, image, AGC, DIO, MySQL and more) |
| System | Version, folders, station file |

<!-- end -->
> [!NOTE] The engineering screens can be locked
> With a password, only people who know it can open the engineering screens. See [Lock](#lock).

## Install and start {#install}

### Prerequisites

- Windows 11, NVIDIA GPU (RTX 50xx needs driver 570.65 or newer)
- Git, Node.js LTS, Python 3.11 (64-bit, only to install uv)
- The Imaging Source "IC4 GenTL Driver for USB3Vision Devices"
- WebView2 (part of Windows 11)
- Microsoft Visual C++ runtime (x64) 14.40 or newer (https://aka.ms/vs/17/release/vc_redist.x64.exe)

### Install

<!-- line -->
1. Clone the repository **outside Documents and Desktop** (e.g. `C:\AIKENSA`). Use a clone, not a copy of the folder: the automatic update needs it.
<!-- end -->
<!-- agc -->
1. Clone the branch `agc` of the repository **outside Documents and Desktop**: `git clone -b agc https://github.com/HiroshimaKasei/HKAI_AIKENSA.git C:\AIKENSA`. Use a clone, not a copy of the folder: the automatic update needs it (the update follows this branch too).
<!-- end -->
2. Double-click `bat\setup.bat`. On a PC without an NVIDIA GPU use `setup.bat -Torch cpu`.
3. It is done when the window ends with "SETUP OK".
4. Double-click `bat\create-desktop-shortcut.bat` to put the AIKENSA icon on the Desktop.

> [!WARNING]
> - Do not install inside Documents or Desktop: Windows "Controlled folder access" stops folders being created there and the install fails (uv reports os error 2).
> - Never run `uv sync` by itself: it removes the GPU build of PyTorch. To repair dependencies, run `bat\setup.bat` again.
> - Do not use the PC's `python` command; use `backend\.venv\Scripts\python.exe -m aikensa …`.

### Start

- Double-click **AIKENSA** on the Desktop. A minimised console (the server) and the full-screen window (http://127.0.0.1:8000) open. Closing the console stops AIKENSA.
- `bat\AIKENSA-browser.bat` opens it in a browser instead.
- Only one AIKENSA runs per PC: a second server refuses to start, a second window brings the open one to the front.

<!-- agc -->
### Do this once on the AGC machine

1. **Quit the old AGC program** and stop its autostart. It uses the same camera and the same Modbus port 502, so it cannot run together with AIKENSA.
2. Start AIKENSA once. The first start makes this PC from the template "AGC machine (IC4 camera + tape camera + PLC Modbus)" (`data\station\station.yaml`). The camera values are the same as on the old AGC ([Image](#image)).
3. **Firewall**: Windows blocks connections from outside, so the PLC cannot connect yet. Open PowerShell with **Run as administrator** and run `.\scripts\agc-firewall.ps1` in the AIKENSA folder. This allows incoming connections on TCP 502.
4. **Import the parts and AI models of the old AGC.** In PowerShell in the AIKENSA folder, first run line 1 (it only checks). Look at the parts and models it lists, then run line 2.

```
backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <old AGC folder>
backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <old AGC folder> --apply --results
```

| Option | What it does |
|---|---|
| `--apply` | Imports the part files and the 22 AI models. Without it, the command only checks and writes nothing |
| `--results` | Also copies the counts of the old AGC (its results database) |
| `--overwrite` | Also replaces the part files this PC already has, and links the slots to the models of the old AGC again. Without it, both stay as they are |

- The old AGC folder is only read. The MySQL login is not imported: type it on [Settings → MySQL](#mysql).
- A model marked "MISSING" was not found in the old AGC folder. Check that it is the right folder.
- Options of the firewall script: `-RemoteAddress <PLC IP>` = allow the PLC only, `-Port <number>` = when you changed the port on Settings → AGC, `-WhatIf` = only check, `-Remove` = remove the permission.

> [!WARNING] When you import again
> Running `--apply` a second time does not change the part files and the model slots this PC already has. With `--overwrite`, both go back to those of the old AGC. Values you changed on the screen and models you registered later are then no longer used, and the part files from before are not kept in the history.

<!-- end -->
### Start at logon (optional)

1. In PowerShell run `.\scripts\install-autostart.ps1` (`-WhatIf` to preview, `-Uninstall` to remove). No administrator rights are needed.
2. Set up Windows automatic sign-in yourself (netplwiz).
3. At logon it updates, starts the server (restarted automatically if it stops) and opens the full-screen window.

### Automatic update

At every start, `scripts\update.ps1` does a git fast-forward update, and re-syncs the backend or rebuilds the UI when needed. With local changes or when offline it does not update and starts the current version. When GitHub does not answer it is tried for about 1 minute, then AIKENSA starts offline (seconds: `AIKENSA_UPDATE_WAIT_S` in `.env`). The log is `data\logs\update.log`. To turn it off, put `AIKENSA_AUTO_UPDATE=0` in `.env`.

### Quit and restart

- **Quit** in the header → **Quit** stops AIKENSA (the logon supervisor stops too). Double-click the icon to start it again.
<!-- line -->
- The Quit button is only shown on the station PC itself (not from other PCs on the LAN). It is refused during an inspection.
<!-- end -->
<!-- agc -->
- The Quit button is only shown on the station PC itself (not from other PCs on the LAN).
- It is refused while a tray is inspected. While AIKENSA is not running, the PLC gets no answer: stop the machine first, then quit.
<!-- end -->
- If the server crashes, the logon supervisor restarts it within seconds.

## Setup {#setup}

The checklist for bringing a new PC into service. Work from top to bottom. The state of each step is read from the PC; press **Check again** after a change.

![Setup](img/e-setup.jpg)

<!-- line -->
| # | Step | Done when | Where |
|---|---|---|---|
| 1 | This PC (station name) | The station has a name | [Settings → This PC](#settings) |
| 2 | Install | AIKENSA runs (without a GPU, slowly on the CPU) | [System](#system) |
| 3 | Cameras | Both cameras run | [Settings → Cameras](#cameras) |
| 4 | Lens calibration | Each camera is calibrated | [Calibration](#calibration) |
| 5 | Merging the two cameras (homography) | The homographies are valid | [Calibration](#calibration) |
| 6 | Parts, AI models and crops | Parts exist and their models are ready | [Parts & recipes](#parts), [Models](#models) |
| 7 | Lock for engineering (password) | A password is set (inspecting works without) | [Settings → Lock](#lock) |

<!-- end -->
<!-- agc -->
| # | Step | Done when | Where |
|---|---|---|---|
| 1 | This PC (station name) | The station has a name | [Settings → This PC](#pc) |
| 2 | Install | AIKENSA runs and the GPU can be used (without a GPU: "Check"; it inspects slowly on the CPU) | [System](#system) |
| 3 | Cameras (inspection camera, tape camera) | Both cameras run. When only the tape camera has stopped it is "Check", and trays are still inspected | [Settings → Cameras](#cameras) |
| 4 | PLC (Modbus TCP) | AIKENSA is listening and the PLC is connected (while it waits for the PLC: "Check") | [Settings → AGC](#agc), [I/O (PLC)](#io) |
| 5 | AGC parts and AI models | There are part files, the models they use are registered and have the right class names | [Parts & recipes](#parts), [Models](#models) |
| 6 | MySQL (AGC results) | The login is entered and there is no sending error. Check with the connection test that it really connects (a PC with MySQL set to OFF may stay at "Check") | [Settings → MySQL](#mysql), [Settings → AGC](#agc) |
| 7 | Lock for engineering (password) | A password is set (inspecting works without) | [Settings → Lock](#lock) |

<!-- end -->
- Each step has a badge: Done (green), Check (yellow), To do (red). The buttons on the right open the screen where the step is done.
- When everything is done: "Every step is done. Inspection can start."

<!-- line -->
### Bringing a new PC into service

1. Install and start AIKENSA. The first start creates this PC's station file (`data\station\station.yaml`) from the "Production line (2 IC4 cameras + SiO)" template.
2. When "Give this PC a station name" appears, enter the name on Setup → 1. This PC.
3. Assign the cameras ([Cameras](#cameras)).
4. Do the lens calibration and the homography ([Calibration](#calibration)).
5. Export a part package on the source PC and import it on this PC ([Export / import](#transfer)). If the models are published, a small package without AI models is enough: enter an access key for this PC on [Settings → Model updates](#updates) and the models are downloaded automatically.
6. On [Models](#models), check that every part is "Ready".
7. On [Parts & recipes → Area & windows](#parts-area), check the crops with this PC's images.
8. Try a few parts on the [Detection viewer](#detection) and press **Check again** on Setup.
9. Set up the PLC and MySQL ([PLC input](#plc), [MySQL](#mysql)).

<!-- end -->
<!-- agc -->
### Bringing a new PC into service

1. Install the branch `agc` and do the [steps you do only once](#install) (quit the old AGC, firewall, import the parts and AI models).
2. When "Give this PC a station name" appears, enter the name on Setup → 1. This PC.
3. On [Settings → Cameras](#cameras), choose the serial number of the inspection camera (cam1). Check the picture of the tape camera (cam2) too. No lens calibration or homography is needed.
4. On [Settings → AGC](#agc), check the listen address for the PLC (old AGC: 192.168.3.11) and the port. When the PLC connects, step 4 of Setup changes to "Done".
5. On [Settings → MySQL](#mysql), type the login and test the connection. When the table is missing, press **Prepare the table** on Settings → AGC.
6. On [Parts & recipes](#parts), open the parts one by one, check that the 5 positions fit the tray, and **test** them.
7. **Check the camera colours**: compare the picture of the same tray in the old AGC and on AIKENSA's **Inspection** screen. If red and blue are swapped in the old AGC's picture, the AI models were trained on those colours. A setting of the models (`swap_rb`) must then be changed: contact the developer.
8. Run trays from the PLC and compare the values on [I/O (PLC)](#io) and the OK / NG of each position with the results of the old AGC. The old AGC and AIKENSA cannot run at the same time, so run the same tray on one after the other.
9. Set a password on [Settings → Lock](#lock) and, if needed, set up the [start at logon](#install). Then press **Check again** on Setup.

<!-- end -->
## Settings {#settings}

<!-- line -->
Settings of this PC only, in tabs: This PC, Cameras, Image, PLC input, Inspection screen, Running time, Image storage, MySQL, Model updates, SAM 2, Assistant, Agents (MCP), Lock.

Common behaviour of most cards:

- **Save** records the value on this PC (`data/settings/<station id>/`).
- **Back to the station file** removes this PC's change and uses the station file's value again.
- A value changed on this PC has an orange "Changed on this PC" badge.

<!-- end -->
<!-- agc -->
Settings of this PC only, in tabs: This PC, Cameras, Image, AGC, DIO, Running time, Image storage, MySQL, Lock.

Common behaviour of most cards:

- **Save** records the value on this PC (`data/settings/<station id>/`).
- **Back to the station value** (on Running time and Image storage: **Back to the station file**) removes this PC's change and uses the station file's value again.
- A value changed on this PC has an orange "Changed on this PC" badge.

<!-- end -->
### This PC {#pc}

![Settings → This PC](img/e-settings-pc.jpg)

1. **Station name** (required, up to 40 characters): shown in the header and on exports. It can be changed at any time (e.g. Line 2, Line 3 JC2D).

<!-- line -->
- **Machine number**: the value of MySQL's machineNo column (empty = none).
- **ID**: made from the Windows computer name; it never changes. It names the data folders (`data\settings\<ID>`, `data\calibration\<ID>`).
- **Kind of machine**: the station template (e.g. Production line (2 IC4 cameras + SiO)). Change it with **Change kind of machine…** → **Change and restart** (not during an inspection).

> [!NOTE]
> The pictures in this manual were taken on a simulated development station. That is why they say "running on a development station" and do not show the kind of machine or the SiO settings. A real station shows them.

<!-- end -->
<!-- agc -->
- **ID**: made from the Windows computer name; it never changes. It names the settings folder (`data\settings\<ID>`).
- **Kind of machine**: the station template. On the AGC machine, "AGC machine (IC4 camera + tape camera + PLC Modbus)" has the badge "running". Changing to another kind restarts AIKENSA, and the AGC inspection no longer works. Do not change it.

> [!NOTE]
> The pictures in this manual were taken on a simulated station with drawn trays. That is why some things look different on a real station, such as the badge of the kind of machine, the choice of the cameras and the PLC address.

<!-- end -->
### Cameras {#cameras}

![Settings → Cameras](img/e-settings-cameras.jpg)

<!-- line -->
**Camera roles (cam1 = left / cam2 = right)**: choose by serial number which physical camera is cam1 and which is cam2.

1. Check that "Connected cameras" lists two DFK 33UX178 marked as supported.
2. For cam1 (left) and cam2 (right), choose the **Camera (serial number)**. Check left and right on the live images; if they are the wrong way round, press **Swap cam1 and cam2**.
3. **Turn image 180°**: set it to match the mounting (template default ON).
4. **Requested fps (capture limit)**: the station default is 15 fps. Higher values load the CPU and USB more.
5. **Move calibration with the camera** (default ON): when cameras are swapped, the lens calibration, homographies and manual adjustments follow the physical camera (serial).
6. Press **Save roles**. The changed cameras restart and the header shows "Running".

> [!TIP]
> - Changing the 180° rotation converts the calibration exactly: no recalibration is needed.
> - After **replacing** a camera, assign the new serial and redo the lens calibration and the homography.
> - Only the DFK 33UX178 (3072×2048) can be used. Other models are shown as not supported.

<!-- end -->
<!-- agc -->
**Camera assignment (cam1 = inspection camera / cam2 = tape camera)**: choose which camera of this PC is cam1 and which is cam2.

| | cam1 = inspection camera | cam2 = tape camera |
|---|---|---|
| Camera | DFK 33UX178 (USB3, 3072×2048) | An ordinary USB camera (1280×720) |
| Used for | Inspecting the tray | Only showing the tape |
| Chosen by | **Camera (serial number)** | **Camera index (DirectShow)** (a number, counted from 0) |

1. Check that "Connected cameras" on the right lists the DFK 33UX178 marked as supported. The tape camera is not in this list.
2. For cam1, choose this camera under **Camera (serial number)**.
3. Check the picture of cam2. If there is none, or another camera is shown, change the **Camera index (DirectShow)** to 0, 1, 2 … and save (default 0).
4. **Requested fps (capture limit)**: the station file has 25 fps for cam1 and 30 fps for cam2. Higher values load the CPU and USB more.
5. Leave **Turn image 180°** off. When it is on, the picture is turned and the positions of the parts no longer fit the tray.
6. Press **Save roles**. The changed cameras restart and the header shows "Running".

- The picture shows simulated cameras. That is why it says "Simulator (nothing to assign)" where a real station lets you choose the camera.

> [!TIP] After replacing or moving the inspection camera
> Choose the new serial number and save, then check the positions of **every part** on [Parts & recipes](#parts). The image values are used for the new camera too. No lens calibration is needed.

<!-- end -->
### Image {#image}

![Settings → Image](img/e-settings-image.jpg)

<!-- line -->
The live views of cam1 and cam2 are side by side, so you can compare their colour and brightness. Adjust exposure, gain, white balance, hue, saturation, gamma, black level, sharpness, contrast and noise reduction. Changes reach the camera at once (check them on the live view). **Save cam1** / **Save cam2** records them for that camera; they are applied at every start. The values stay with the camera itself (its serial number): when you swap cam1 and cam2, each camera keeps its own.

> [!TIP] Recommendation
> Once the lighting is final, turn auto exposure and auto white balance off and save fixed values. The images stay stable, and so do the AI results.

**Match the colour and brightness of the cameras**

1. Put the same white thing (white paper, a grey card) in front of each camera.
2. Press **Choose an area** and drag a box over the white part on the live view. Its **brightness** (0–255) and R, G, B are shown.
3. **① Match white balance and save**: sets red and blue (green stays) so that the area gets the **target colour of white**. Auto white balance goes off. R/G and B/G of 1.00 mean no colour cast.
4. **② Match brightness to 200 and save**: changes the **gain** or the **exposure time**, as chosen under **Match brightness with**, until the area has the target brightness. Auto exposure and auto gain go off; the other one of the two stays at its present value.
5. Do the same for the other camera.

The targets at the top right are the same for every camera of this PC. They are kept when a camera is matched. Use the same values on other PCs and the machines match too.

| Target | What |
|---|---|
| **① Target colour of white** (R/G, B/G, 0.50–1.50) | Normally 1.00 / 1.00 (no colour cast). Above 1: more red (blue). To copy the colour of another camera, enter the R/G and B/G shown for its area |
| **② Target brightness** (50–240) | Brightness of the white part |
| **Match brightness with** | **Gain**: the exposure stays the same, but more gain means more noise. **Exposure time**: no more noise, but moving parts blur when it is long (100 ms at most) |

If the target cannot be reached, the camera goes back to its old values and nothing is saved: use the other way or change the lighting, and match again. For the white balance, overexposed or very dark parts cannot be used.

<!-- end -->
<!-- agc -->
The live view of cam1 (inspection camera) is on the left, cam2 (tape camera) on the right. Changes reach the camera at once (check them on the live view). **Save cam1** records them; they are applied at every start. **Back to saved** undoes the changes you have not saved. The tape camera has nothing to adjust on this screen.

cam1 starts with the same values as the old AGC:

| Setting | Value |
|---|---|
| Auto exposure, Auto gain, Auto white balance | All off |
| Exposure time | 25000 µs |
| Gain | 20 dB |
| Saturation | 150 |

> [!WARNING] Change these values only together with a test
> The AI models were trained on pictures taken with these values. When the brightness or colour changes, the verdicts can change too. After a change, check every part with **Test** on [Parts & recipes](#parts), with both OK and NG parts. If it does not work well, go back to the values in the table and save.

**Match the brightness and colour to a target**

Use this when the brightness or colour is no longer the same after the lighting or the camera was replaced. Only the inspection camera (cam1) can be matched. Write down the usual brightness and R/G and B/G: enter them as the targets at the top right to get the same picture as before.

1. Put something white (white paper, a grey card) in front of the inspection camera.
2. Press **Choose an area** and drag a box over the white part on the live view. Its **brightness** (0–255), R, G, B, R/G and B/G are shown.
3. **① Match white balance and save**: sets red and blue so that the area gets the **target colour of white** (R/G, B/G; 1.00 = no colour cast). Auto white balance goes off.
4. **② Match brightness to 200 and save**: changes the **gain** or the **exposure time**, as chosen under **Match brightness with**, until the area has the **target brightness** (50–240). Auto exposure and auto gain go off.
5. Check the verdicts of every part with **Test**.

- More gain means more noise. A longer exposure time blurs things that move (100 ms at most).
- If the brightness does not reach the target, the camera goes back to its old values and nothing is saved. Use the other way or change the lighting, and match again.
- Overexposed or very dark parts cannot be used for the white balance.

<!-- end -->
<!-- line -->
### PLC input {#plc}

![Settings → PLC input](img/e-settings-plc.jpg)

**SiO unit (PLC I/O) address** (shown on real stations only):

1. Put this PC's network adapter in the SiO unit's network (e.g. 192.168.0.x / 255.255.255.0).
2. Enter the **IP address** (default 192.168.0.100) and the **port** (default 40001).
3. Press **Test connection**. "The unit answers. Inputs 0–15: …" means OK. The test only reads the inputs once; it never writes outputs.
4. Press **Save and connect**. It reconnects at once and shows "Connected" (not during an inspection).

**PLC inspect button timing**: the inspect button is input 0. A press is recognised when it lasts at least "poll interval + debounce".

| Field | Default | Adjust |
|---|---|---|
| Poll interval (ms) | 50 | Lower if short presses are missed |
| Debounce (ms) | 40 | Higher if noise starts inspections |

With the defaults, the shortest recognised press is 90 ms.

### Inspection screen {#display}

![Settings → Inspection screen](img/e-settings-display.jpg)

- **Display time**: seconds the result image stays on screen after an inspection (default 3 s, 0 = until switched by hand). A part's own value wins.
- **Result image line width**: thickness of measurement lines and frames (default ×0.6). Applies from the next inspection.
- **Daily check** (default off): with **Daily check before inspecting** on, parts can be inspected only for **A daily check is valid for** (default 24 h) after the daily check was OK at every position. When that time has passed, when no daily check was done yet, or when the last one was NG, the inspection and part selection screens show a red "**Do the daily check first**" with the steps, and the inspect button is refused (the daily check itself is always possible). When it runs out, the employee number is cleared once too, and the next person enters theirs (PPMS stays). A gauge position whose model was updated must be measured again. A station without a daily check part only gets a notice; nothing is stopped.

<!-- end -->
<!-- agc -->
### AGC {#agc}

![Settings → AGC](img/e-settings-agc.jpg)

Settings of the PLC, the use of the cameras, the inspection cycle and the MySQL table. The values are saved on this PC (`data/settings/<station id>/agc.yaml`) and apply at once. Each card has its own **Save** button.

**PLC (Modbus TCP server)**: AIKENSA is the server; the PLC connects to it.

1. **Listen address**: 0.0.0.0 = every address of this PC (old AGC: 192.168.3.11). In the PLC, set the IP address of this PC.
2. **Port**: the Modbus standard is 502. When you change it, also run `.\scripts\agc-firewall.ps1 -Port <number>` ([Install](#install)).
3. **Save** switches at once (not while a tray is inspected).
4. The connection works when the badges at the top right show "listening" and "PLC connections 1" (green). When it says "cannot listen" (red), the reason is shown in red too.

**Cameras**: the **Inspection camera** that sees the tray (cam1) and the **Tape camera (view only)** (cam2). On a PC without a tape camera, choose **none**.

**Inspection cycle**:

| Field | Default | What |
|---|---|---|
| **PLC instruction 5 shuts the PC down** | off | On = PLC instruction 5 switches the PC off, as on the old AGC. Off = it is only logged |
| **Pause before writing the results (ms)** | 150 | After an inspection, AIKENSA waits this long before it writes the results for the PLC |
| **Wait for a part (ms)** | 2000 | When an instruction arrives while no part file has the PLC's part number, NG for every position is answered after this time |

**MySQL (AGC results)**: the **Database** (default aikensa_agc) and the **Table** (default inspection_results) that get the results. The login and ON / OFF are on [Settings → MySQL](#mysql).

- **Prepare the table**: makes the same database, table, columns and indexes as the old AGC, only what is missing. Existing data is not changed. The MySQL login needs CREATE / ALTER rights.

### DIO {#dio}

![Settings → DIO](img/e-settings-dio.jpg)

Settings of the digital I/O unit (SiO). Use it only when you want to show the result on lamps or the like. The PLC talks to AIKENSA over Modbus, so trays are inspected without a DIO too. The values are saved on this PC and apply at once (they cannot be saved while a tray is inspected).

**DIO (SiO unit)**:

1. Choose **Used** (default: **Not used**).
2. Enter the **IP address** and the **port** (default 40001).
3. Press **Test connection**. "The unit answers. Inputs 0–15: …" means OK. The test only reads the inputs once; it never writes outputs.
4. Press **Save and connect**. The badge at the top right changes to "Connected", and the inputs and outputs are shown below.

On the AGC machine the inputs are only shown. A DIO input does not start an inspection.

**Output bits**: choose which output bit is used for what. Empty = not used (default: all empty).

| Output | On when |
|---|---|
| **OK** | The last tray had parts and no NG |
| **NG** | The last tray had an NG. Also on when it could not be inspected |
| **Busy** | While a tray is inspected |
| **Error** | The last tray could not be inspected |

- OK, NG and Error go off when the inspection of the next tray starts. For a tray without any part, both OK and NG are off.
- When you change a bit, the bit that was used before is switched off.

<!-- end -->
### Running time {#metrics}

**Gap that counts as stopped** (default 10 min): a gap between two inspections longer than this is left out of the running time. Output (pcs/h) = inspections ÷ running time.

<!-- agc -->
On the AGC machine the running time is worked out from the times of the counted trays (tape checks), and one position counts as one piece. This setting is used for the numbers on the **Dashboard**. "Per hour" on the **Inspection** screen is worked out in another way (gaps of more than 30 minutes are taken as breaks and left out), so this setting does not change it.

<!-- end -->
### Image storage {#storage}

![Settings → Image storage](img/e-settings-storage.jpg)

<!-- line -->
Each inspection saves two images: the raw image (nama) and the result image (kekka). Days older than **Keep for** (default 30 days, 0 = never delete) are deleted automatically (about 30 s after the start, every 6 hours and right after a save). The results data (database, MySQL) is never deleted.

<!-- end -->
<!-- agc -->
Each inspection saves two images for every position with a part: the raw image (nama) and the result image (kekka). There are no images of positions with "none", of trays with an inspection error, and of trays that used the result of the IV4 sensor. Days older than **Keep for** (default 30 days, 0 = never delete) are deleted automatically (about 30 s after the start, every 6 hours and right after a save). The results data (database, MySQL) is never deleted.

The images are in `nama` and `kekka` under `data\images\<date>\agc\<part ID>\<check>\<OK / NG>\`. `<check>` is set = set check, tape = tape check, reinspection = re-inspection. The file name has the date and time, the position (pos1 to pos5), the lot and the serial.

<!-- end -->
> [!WARNING]
> Saving a shorter period deletes the older images at once. This cannot be undone.

<!-- line -->
### Image sharing {#share}

Each station sends a share of its inspection images to one place, and the collecting PC (the publishing PC) downloads them. It is **on** from the start.

- **Send to**: empty = next to the [model updates](#updates) place (on Hugging Face a private bucket `<owner>/aikensa-images`; for a folder, `aikensa-images` inside it).
- **Access key**: empty = the model updates key. If that key may only read, enter a key that may **write** to the bucket here (saved encrypted). Check it with **Test connection**.
- **Share sent** (default 30 %) and **Always send every NG / recheck** (default on): which inspection is sent is decided per inspection and stays the same after a restart. Choose **Image as taken (nama)** and **Result image (kekka)**.
- Sending runs in the background of the server: nothing is sent during an inspection, a few files go between inspections, so the operator never waits. When it cannot send (no network, …) it goes on later where it stopped. Inspections made before sending was switched on are not sent.
- **Days kept in the shared place** (default 14): older images are not sent, and the collecting PC **deletes them there automatically** (about every 30 minutes).
- **Collecting PC** (default: the publishing PC): downloads the new images about every 30 minutes into `data\collected_images\<station>\<date>\<part>\` (stops when less than 5 GB is free). The table shows the images of each station there and on this PC. **Collect and delete now** runs it at once. **Open the downloaded images** opens their folder in Windows Explorer (only on the screen of this PC).

> [!WARNING]
> Images deleted from the shared place cannot be brought back. Only the collecting PC deletes. Images downloaded to this PC are not deleted.

> [!NOTE]
> An inspection is about 2 MB (nama + kekka). 1,000 inspections a day at 30 % is about 600 MB a day per station, about 9 GB in 14 days. Hugging Face's free private storage is 100 GB for the whole organization (models included).

<!-- end -->
### MySQL {#mysql}

![Settings → MySQL](img/e-settings-mysql.jpg)

<!-- line -->
Sends the results to the central MySQL server (`AIKENSAresults.inspection_results`).

1. Enter the **Server**, **Port** (3306), **User ID** and **Password**. The password is stored encrypted for this PC's Windows user.
2. Enter the **Machine number (this PC)** (MySQL's machineNo column).
3. Set **Send to MySQL** to ON (or follow the station file).
4. Press **Save**.
5. Press **Test connection (read-only)** and check that "Connected · … : N rows" appears.
6. After the next inspection, check that it shows "connected · 0 unsent".

<!-- end -->
<!-- agc -->
Sends the number of OK and NG of the counted inspections to the central MySQL server (`aikensa_agc.inspection_results`). One tray (part, lot, serial) is one row. When the same tray gets another tape check, the new result replaces that row.

| Column | What |
|---|---|
| partName | The part's "Result partName" (5–8, as on the old AGC) |
| lotNumber, serialNumber | The lot and serial from the PLC |
| ok_add, ng_add | The number of OK and of NG on this tray |
| timestamp | Date and time of the inspection |
| kensainName | The employee number on the **Inspection** screen (stays empty when none was entered) |

1. Enter the **Server (host name / IP)**, **Port** (3306), **User ID** and **Password**. The password is stored encrypted for this PC's Windows user.
2. Set **Send to MySQL** to **ON**. **Follow the station file** is ON too with the AGC machine template. On a PC that does not use MySQL, set it to **OFF**.
3. Press **Save**.
4. Press **Test connection (read-only)** and check that "Connected · … : N rows" appears. If the error says that the database or the table is missing, press **Prepare the table** on [Settings → AGC](#agc) and test again.
5. After the next tape check, check that the top right shows "Sending: connected" and that nothing stays "unsent".

<!-- end -->
- When the server cannot be reached, the state is "**offline (kept on this PC)**". Inspection goes on. The results wait on this PC; the connection is tried about every 30 s, and once it is back all waiting rows are sent, oldest first. A restart does not lose them.
- "**error**" means that the server refused (login, table and so on). It is tried again with pauses of up to 5 minutes.
- One unsent row right after a result is normal. If "oldest unsent" stays at an old time, there is still no connection: read the error and test the connection.
<!-- line -->
- On test stations every row is sent with the part name (partName) "AIKENSA_TEST".
<!-- end -->

> [!IMPORTANT]
> Do not copy the login from the legacy `mysql/id.yaml`. The person in charge types the login on this screen.

<!-- line -->
### Model updates {#updates}

![Settings → Model updates](img/e-settings-updates.jpg)

Lets this PC take published AI models automatically. Update a model on one PC (the publishing PC) and [publish](#publish) it: the other PCs take it within about 30 minutes (a PC that is off: at its next start).

**Only the models change.** Part settings such as crop, mm/px, resolution, thresholds and tolerances stay as they are. Those move with the part package (.zip).

**Connect a new PC**:

1. On the publishing PC copy "Connection code for other PCs", paste it into **Connection code** here and press **Connect**. Not needed if a part package was imported with "Get the models from …".
2. For Hugging Face: open **Make a read-only key for this PC**, create the key there, enter it in **Access key** and press **Save**. A shared folder needs no key.
3. Press **Test connection** (it only tests the connection and takes no models).
4. Press **Check now** to download the missing models.

**To use a new release at once on a PC that keeps running**: press **Check now** there. It is done when the part shows "release N" and "up to date" in the table "Models on this PC". For a day, the dashboard also says "AI models were updated".

**Update automatically** (on by default): about 20 seconds after the start, and then every 30 minutes, AIKENSA looks for new models, downloads them and switches between two inspections. Off: the dashboard only tells you, and **Update** takes them. Without internet, inspection goes on with the models on this PC (it looks again every 10 minutes).

| State | Meaning |
|---|---|
| up to date | Same as the published model |
| update waiting | There is a newer model |
| went back | A person went back to the earlier model. It stays until the next release |
| only on this PC | A model linked on this PC. Never changed automatically; **Use the published model** switches |
| not published | Not published yet |

- **Go back** returns to the model from before the update.
- A new model without a class this part uses is not used. Inspection goes on with the earlier model and the reason is shown.
- All models of one part change together.
- When the daily-check model changes, that day's daily check has to be done again.
- SAM 2 and the assistant's model are not updated here.

> [!IMPORTANT]
> Make one access key per PC and never send keys by chat or e-mail. The key is stored encrypted on this PC; it is not in packages or connection codes. If a PC is lost, delete its key on Hugging Face.

**Prepare the publishing PC (once)**:

1. On Hugging Face turn on two-factor authentication, then create an organization and a **private** model repository (e.g. `company/aikensa-models`). Leave it empty.
2. On the publishing PC enter `company/aikensa-models` in **Hugging Face repository or folder** and press **Save**.
3. Under **Publish from this PC** enter a name and press **Make this a publishing PC**.
4. Open **Make this PC's publishing key (write)**, create the key, enter it and save. **Test connection** must say "This PC may publish".
5. Publish all models on [Models → Publish](#publish).

If the company network is filtered, allow `huggingface.co` and `*.hf.co`.

### SAM 2 (daily check) {#sam}

![Settings → SAM 2](img/e-settings-sam.jpg)

The SAM 2 model that outlines the daily-check gauge ([two-step detection](#gauge-sam)), and the box expansion before SAM. Only parts with a sam_refine step use SAM: today only the daily-check gauge. Production parts are not affected.

**SAM 2 model** (one setting for this whole PC):

1. Choose the **Model**. Try tiny first (about 156 MB, fast); use base+ (about 324 MB) if the outline is not stable. SAM 2.1 is the improved version of SAM 2.
2. Press **Download and link to the parts that use SAM**. A model this PC does not have is downloaded by the program: it tries Hugging Face (Meta's official repositories), then Meta's official server, then ultralytics, and uses a file only when it arrived whole and loads as that SAM 2 model.
3. The progress is shown. When it is done you see "… linked to …", and the **Linked model** of **Parts that use SAM** (the daily-check gauge) turns green. No other part is linked.

- When every source fails, a red error gives each source's reason. Nothing is linked, so the part stays NG (no model). Check the internet connection / proxy, then press the button again.
- With **Download automatically at the start** on (default), 20 s after the start the SAM slots without a model get the chosen model (downloaded and linked). A model linked by hand is never changed. A failure shows on this screen and in the log.
- The previous model stays in the model history (roll back on the Models page).
- On a PC without internet, bring the model from another PC in a part package (.zip), or import the weights file on **Models → Import & link**.

**Box expansion for SAM (per part)**: the YOLO box is made larger on every side by "% of the box size + px" before it goes to SAM. Enter it per part and press **Save to the part file** (saved in the part file: every station that uses the part). The same values are in the part page's **AI model settings**, and you can try them without saving in the **Detection viewer**.

**Preview**: with a gauge in place, it runs the daily check on the live cameras with the values as typed (not saved) and shows the result image at the gauge (nothing is recorded). Choose the position (1 2 3) under the table. How to read the image: "Reading the result image" in [two-step detection](#gauge-sam). Save once the border sits a little outside both ends of the gauge.

### Assistant {#assistant}

![Settings → Assistant](img/e-settings-assistant.jpg)

An AI that runs only on this PC answers the workers' questions, typed or spoken (how to use AIKENSA, today's results, why a part was NG, small talk). If you allow it, it also takes orders. **It is off at first**; while it is off nothing runs and no GPU memory is used. Questions and results are never sent to the internet.

**Needed**: an NVIDIA graphics card (8 GB or more) with driver 551.61 or newer (580 or newer for the RTX 50 series). The recommended model uses about 3.3 GB of GPU memory. Do not run other large programs at the same time.

1. Under **Get a model → Recommended**, press **Download** for **Qwen3.5 4B** (about 3.1 GB; the first time also the AI program, about 0.7 GB).
2. It can be used once it passed the checksum and the **self-test** (loading, Japanese, looking up data). The progress is shown and can be cancelled. An interrupted download goes on where it stopped.
3. Switch on **Use the assistant**. The character **Ai-chan** appears on the screen, and the button **Ask Ai-chan** at the bottom of the left menu. From the next start on it starts by itself.

- **Think first for "why" questions**: leave it on (default). Answers about NG reasons become more accurate.
- **Reading memory**: automatic (default) takes 16k or 32k, depending on the graphics card.
- **Hugging Face**: search for models in the GGUF format by word, link or publisher/model. Only the text you enter is sent. These models were not tested with questions about AIKENSA: check the publisher and the licence first.
- **Own file**: a `.gguf` on this PC or a USB stick, also for a PC without internet (the AI program must be there first). Formats that can contain program code, such as `.pt`, are refused.
- **Go back**: returns to the model used before. **Delete** frees the disk space of a model you do not use.

**Let it take orders** (off at first): the inspect button, part, employee number, PPMS, current count, bundle / pack prompt and daily check. Every order shows **Yes / No**, and is done only after **Yes**, only on the screen of this PC. Engineer settings (tolerances, models, cameras …), deleting and quitting are not possible. The program refuses numbers and parts nobody said.

**Talking** (off at first):

1. Press **Download the voice program** (about 2.2 GB). Speech is recognised by Whisper; the Japanese voice is VOICEVOX, the English and Indonesian voice Supertonic. Everything runs on this PC.
2. Connect a speaker, and a microphone for spoken questions (without one, the answers to typed questions are still read aloud). Switch on **Use the voice** and press **Try the voice** to hear her (the speaker is set in Windows). If she is too quiet or too loud, change **Voice volume** (100 % ≈ as loud as the OK / NG sounds; those do not change). When a worker presses the microphone beside Ai-chan for the first time, allow the use of the microphone.
3. She answers aloud, only when called "Ai-chan". Typed questions are answered in text only. What is said without her name becomes text, is thrown away at once, and is neither shown nor stored.

- It needs about 1.1 GB more GPU memory. When that is short, the processor listens instead (1 to 2 seconds slower). The memory of the inspection is never used.
- **Speech recognition (Whisper)**: can be chosen once the voice program is installed. **large-v3-turbo** (included) hears best. **small** (about 0.5 GB to download) is for a PC with little GPU memory, **base** (about 0.15 GB) for one that has to use the processor. The smaller ones mishear words such as 公差, 梱包 and NG more often.
- **Japanese voice**: Kasukabe Tsumugi (default) or Zundamon. Only the voices are used, never pictures of the characters. **Zundamon is for use inside our company only**: do not choose it on a machine for another company.
- **Voice credits**: VOICEVOX:春日部つむぎ / VOICEVOX:ずんだもん. The terms of the voices ask for them, so they stand on this page and in the manual. Do not remove them.

**The inspection always comes first**: the moment the inspect button is pressed, the assistant stops, and it goes on after the result. When GPU memory is short, the assistant does not start, or it ends. Inspections work as usual.

- **What it does not answer**: for adding parts, tolerances, cameras, calibration and so on it says to call an engineer.
- The program compares the numbers and NG reasons of an answer with the data and leaves out sentences that do not fit. **The AI can still be wrong**: the inspection screen has the right verdict.
- What it looked up and the log of the AI program are in `data\logs\assistant`. Models are in `data\models\assistant`.

**Ai-chan's outfits and animations** (at the bottom of this page): see the 60 outfits and play any of the 60 animations. **Put it on Ai-chan** dresses the Ai-chan on the screen in that outfit (until she sleeps again; it is not saved). The special days (New Year 1/1–1/7, Christmas 12/15–12/25 and others) are listed here too: on those days she wears that day's outfit and mostly plays its animations. She does not move during an inspection.

### Agents (MCP) {#agents}

![Settings → Agents](img/e-settings-agents.jpg)

The way in (MCP server) for AI agents on this PC, such as Claude Code. **Everything is off at first**, and while it is off AIKENSA works exactly as without it. This is separate from the AI inside AIKENSA ([Assistant](#assistant)).

1. Switch on the **MCP server**. Agents can then **read** the state, results, pictures, settings and this manual (R).
2. **Test (T)**: test a part or run the detection. Nothing is stored or counted. Refused during an inspection.
3. **Operate (O)**: select a part, the inspect button, employee number, PPMS, finished count, bundle / packing prompt, daily check, training pictures. Switch it on only when you need it.
4. **Switch per area**: switch off the areas agents should not use. Commands that are off are not listed, and are refused when called.
5. Copy a line under **How to connect** into the agent. The URL with `?access=read` gives a connection that can only read.

![The question at the bottom left](img/e-agent-question.jpg)

**Confirmation**: for every operation a question appears at the bottom left of the screen, such as "Change the part to …. Is that right?", with the name of the agent that asks. It is done only when someone presses **Yes**. After **No**, or 20 seconds without an answer, nothing happens. There is one question at a time. If the part or the counts changed while the question was open, nothing is done either. Only changing the screen language asks nothing.

- Agents are refused in the same cases as the buttons on the screen (inspection running, no employee number, draft part …). Inspections started by an agent have the trigger `assistant` in the results.
- **Never possible, whatever the switches say**: PLC outputs; deleting results, pictures, parts or models; changing a calibration; the MySQL login and address; the address of the SiO unit; camera roles; importing part packages; quitting. Logins and server addresses are never part of an answer.
- Only programs on this PC can connect. The switches and Yes / No also work only on the screen of this PC.
- **Numbers in the answers**: gauge measurements of the daily check are not counted as production (like the dashboard). The Results page shows both, so the agent also says how many it left out. A pitch that could not be measured is answered as "not measured", never as out of tolerance.
- **Log**: everything agents asked for, also what was not done, is kept in `data\logs\assistant` with time, agent and old → new value (one file per month). If it cannot be logged, it is not done.

> [!WARNING]
> When an agent opens a page, values typed on the page before and not saved are lost.

You can also try commands by hand while AIKENSA runs. In PowerShell, pipe the inputs in as JSON:

```
backend\.venv\Scripts\python.exe -m aikensa mcp tools
'{"part": "TP1"}' | backend\.venv\Scripts\python.exe -m aikensa mcp call select_part -
```

<!-- end -->
### Lock {#lock}

Protects the engineering pages with a password. Until a password is set, everybody can open them as before.

![Settings → Lock](img/e-settings-lock.jpg)

1. **Set the password**: enter at least 4 characters, twice. The first password can only be set on the screen of the station PC itself. Every PC has its own password.
2. To lock, press the orange **Lock** at the top of the screen.
3. While locked, the left menu shows only **Engineering mode**. Press it and enter the password: all pages appear. When you open a locked page directly, it opens after you unlock.

<!-- line -->
| While locked | What |
|---|---|
| Works | Dashboard, measuring in the daily check, part selection, inspection, results, image export, manual, quit |
| Locked | Setup, parts & recipes, models, detection viewer, data acquisition, calibration, I/O, settings, system. Also **Camera adjust** and **Edit recipe** on the inspection page, the crop and frame of the daily check, and the model update button on the dashboard |

<!-- end -->
<!-- agc -->
| While locked | What |
|---|---|
| Works | Dashboard, part selection, inspection (also correcting the counts, the employee number and inspecting from the screen), results, manual, quit |
| Locked | Setup, parts & recipes, models, data acquisition, I/O (PLC), settings, system |

> [!NOTE] The lock does not stop the PLC's inspections
> The exchange with the PLC, the inspections, storing the results and sending them to MySQL go on, locked or not.

<!-- end -->
- Only the browser that was unlocked can use engineering. Other PCs and browsers stay locked.
- **Locks by itself** after 15 minutes (can be changed) without mouse or keyboard. Input that was not saved is lost. After a restart of AIKENSA everything is locked.
- After 5 wrong passwords you wait 30 seconds.
- Changing or removing the password needs the current one. A change locks every other browser.
<!-- line -->
- Agents (MCP) cannot test, save pictures or read settings either until somebody unlocks on this PC's screen.
<!-- end -->

> [!WARNING] Forgotten password
> Double-click `bat\reset-password.bat` in the AIKENSA folder of this PC and answer **y**. Only the password is removed (every other setting stays, no restart). Set a new one at once on Settings → Lock. Anybody who can open the AIKENSA folder in Windows can do this.

<!-- line -->
## Calibration {#calibration}

Calibration turns the two camera images into one undistorted canvas. Do it in this order: **lens → homography → check**.

| Board | Size | Used for |
|---|---|---|
| Small ChArUco board | 24×16 squares, DICT_4X4_250, A3 | Lens calibration (per camera) |
| Large template board | 30×20 squares, DICT_APRILTAG_36H10, about A1 | Homography (on the jig) |

Make a printable image with `backend\.venv\Scripts\python.exe -m aikensa calib board out.png --board template`.

### 1. Lens (per camera)

![Lens calibration](img/e-calib-lens.jpg)

1. Choose the camera (cam1 / cam2).
2. Hold the small board in front of the camera and press **Test board detection** to check that its corners are found.
3. Press **Add view**. Move and tilt the board between views (a view at the same place is refused).
4. Cover the centre, the edges and especially the **four corners**. Continue until the coverage grid has no red (empty) cell.
5. With 8 views or more (more is better), press **Calibrate**.
6. Check that the **reprojection error is below 1.0 px** (no "poor accuracy" badge) and press **Save**.
7. Do the same for the other camera.

![Lens calibration coverage](img/e-calib-lens-quality.jpg)

After saving, a map shows which parts of the image are well calibrated. Aim for a "sufficient area" of 85 % or more and "The whole image is calibrated with enough views." Where it says data is missing, add views there and calibrate again.

Main reasons a view is refused:

| Message | Meaning |
|---|---|
| only N corners (need 12) | Too few corners (show the whole board) |
| corners lie on one line | Corners on a line (board tilted too far) |
| board has not moved since the last view | Same position as the previous view |

### 2. Homography (template)

![Homography](img/e-calib-homography.jpg)

1. Lay the large template board flat on the jig, with no creases and no lifted corners.
2. Put the **red square (origin, column 1 / row 1)** at the top left, as in the placement guide. A board turned 180° swaps left and right in the merged image.
3. In each camera's live view, line the board's outer edge up with the yellow dashed outline. The middle columns must be seen by both cameras.
4. Press **Test board detection** for each camera and check "Board orientation OK."
5. Without moving the board, press **Compute & save** for cam1 and for cam2.
6. Check that the state is OK and the reprojection error (RMS) is 1.5 px or less.

### 3. Merged canvas & crop

![Merged canvas](img/e-calib-merge.jpg)

1. The live merged image of both cameras is shown. Dashed frames are each camera's area; the yellow frame is the crop check area.
2. Put the yellow frame on the seam between the cameras and use **Show crop (full resolution)** to check that lines meet at the seam.
3. If they do not, use **Manual adjustment** to shift, scale and rotate each camera a little, then **Save adjustment**. A per-part adjustment (for parts at another distance to the cameras) is possible too. The same manual adjustment opens from the **Camera adjust** button on the **Inspection** screen (previewing that part's crop, with "Per part" chosen).
4. **Save full-resolution canvas** saves a merged image that can be used to set part crops (without cameras or parts).

### When to redo it

| Change | What to do |
|---|---|
| Lens or focus changed | Lens calibration (the homographies are recomputed automatically) |
| Camera moved / replaced | Template (homography); for a new camera also the lens |
| 180° rotation changed | Nothing (converted automatically) |

> [!NOTE]
> - Saving a new homography resets that camera's profile-wide manual adjustment.
> - Every replaced calibration file is kept in `data\calibration\<station id>\history\`.
> - A homography that no longer matches is shown as "Stale" and is left out of the merge.

## I/O (PLC) {#io}

![I/O (PLC)](img/e-io.jpg)

- **Inputs** (IN0–IN15): green = on; blue outline = the inspection trigger (IN0).
- **Outputs** (OUT0–): written only when output bits are set in the station file (none by default).
- **I/O events**: a live log of I/O events and inspection triggers. Press the PLC button and check that IN0 turns green and an event appears.
- With simulated I/O, clicking an input toggles it, and **Press inspect button** sends a 200 ms pulse.

> [!WARNING] The software trigger is a real inspection
> **Software trigger** works like the PLC button: it runs a real inspection (counts, saved results, MySQL). Be careful when trying it.

## Parts & recipes {#parts}

Every setting of a part, in the order you set them up. The tabs at the top switch between "Part settings", "Export / import" and "Asset manager".

![Parts & recipes — Basics](img/e-parts-basic.jpg)

- **Part**: choose the part file.
- **Variant**: choose the part number inside the part file (e.g. LH / RH, 090P / 080P). The settings below are for the variant chosen now; values shared by both sides apply to both.
- **Sections**: 1. Basics, 2. Area & windows, 3. Clips & pitch, 4. Detection settings.

- **New**: makes a new part file as a draft ("New parts" below).
- **Delete**: deletes the chosen part from this PC (e.g. a part made by mistake). The part file and its pictures go to "Deleted parts". Results, models, camera offsets and versions on the server stay. The part selected for inspection and the 日常点検 gauge that comes with the program cannot be deleted.
- **Deleted parts (n)**: the parts deleted on this PC. **Restore** puts a part back where it was (if a part with the same file name is there, delete that one first).

### New parts {#parts-new}

There are four ways to add a part.

| Way | When |
|---|---|
| Variants → **Add** | A part inspected the same way (LH / RH, another length). The simplest. |
| Export / import | A part another PC already has. |
| Asset manager | A part the publishing PC published on the server. |
| **New** (this section) | A new part file with other steps or checks. |
| Write the file by hand | A new kind of inspection. Check it with `aikensa parts check`. |

![New — a new part](img/e-new-part.jpg)

1. Press **New** right of the part.
2. Choose how to **start**.
   - **A copy of a part** (recommended): copies the steps, verdict rules, specs, crop, mm/px and detection settings. Not copied: the legacy information and the part picture.
   - **A template**: only how the part is inspected (steps and verdict rules); every value is a placeholder.
3. **AI models** (for a copy): **Own models** start with the source's models, and a model linked to this part later does not change the source. **Shared** means a model update changes both parts.
4. Enter the part number, name, customer and vehicle, then press **Create draft**. The part file name is usually the part number.

A **draft** is not on Select part and cannot be inspected (the PLC button gives no verdict and no result is stored). Data collection, the detection viewer and the test below work. The part list marks it "[Draft]".

![The draft checklist](img/e-part-draft.jpg)

The **checklist** is at the top of the Basics tab. "Set" opens the screen for that setting.

| Item | What it checks |
|---|---|
| Part number & name | The part file has no error |
| Images (Data collection) | How many part-region images of this part were saved on Data collection with file names starting `OK_` / `NG_` |
| Part crop / Scale / Clip chain & specs | "Check it" while still as created (the source's values) |
| AI models | Every model linked and loadable (needed to publish) |
| Test | Runs the saved OK_ / NG_ images (newest first, up to 40) and compares the verdicts. RECHECK counts as NG. When the part file changes after a test, it asks to test again. |

5. When done, press **Publish**. Items not checked yet are listed. Once published, the part is on Select part and can be inspected.
6. To take back a publish, press **Undo** on the Variants card (it becomes a draft again).
7. **Remove draft** moves the part file and its pictures to `data/part_history/<part file>/deleted/` (put back by hand).

> [!NOTE] When Publish is refused
> The AI models are not ready, or the part file has an error. Link the models on Models → Import & assign.

### 1. Basics (variants, picture, prompts) {#parts-basic}

**Variants** are part numbers inspected the same way, kept in one part file. They are not recognised automatically: the worker chooses one on Select part. Each variant holds only what differs from the base (its own values).

| Column | What |
|---|---|
| Order | ↑ ↓ reorder (the order on Select part) |
| ID / Part number / Name / Side | The variant |
| Own values | How many values differ from the base (hover the badge for the list) |
| Actions | Edit (pencil), Split off (scissors), Remove (bin) |

![Add a variant](img/e-variant-add.jpg)

**Add a variant**:

1. Press **Add**.
2. The first time, the current part number also gets an ID (e.g. RH).
3. Enter the **ID** (letters, digits, _ and -, e.g. LH), **Part number**, **Name (Japanese / English)** and **Side**.
4. **Start from**: the base (no own values) or a variant to copy.
5. Press **Add**.

- **Fill in from another part**: choosing a part of another part file **moves** that part into this file. If the old file held nothing else, it goes to `data/part_history/<file>/moved`. Earlier results stay, but the counts restart at 0 under the new ID.
- **Split off**: makes the variant a part file of its own (for a part that needs other steps).
- **Remove**: removes the variant. Inspection results stay. Its picture goes to the history, so a variant added later with the same ID does not show the old picture. **Undo** brings both back.
- When **Undo** changes the ID of the part being inspected (a rename or the first added variant undone), inspection goes on under the ID with the same part number. If that part number is gone, no part is selected: choose it again on Part selection.
- The part being inspected ("In inspection" badge) cannot be split off or removed: select another part first.
- A part number can belong to only one part on the PC.

**Picture on part selection**: upload the picture shown on the Select part card (png / jpeg / webp / bmp, saved as a JPEG of at most 640 px), for one variant or for every variant.

**Bundle / pack prompts**: when the lot's OK count reaches a multiple of N, the inspection screen shows a prompt with a sound (0 = none). Shared by every variant.

- **Bundle every**, **Pack every**, **Reset the lot count after packing**
- **Result display time**: this part's own display time (0 = stays until switched). **Use each PC's default** follows the PC setting.
- **Inspection timer**: switch **Show the timer** on, enter the seconds per part (1 to 3600) and save: the inspection screen then shows the time left as a bar above the image (off by default). It starts when the part is selected and again with every result (OK / NG / RECHECK); after 0 it goes on below zero in red. It pauses during the inspection and while a bundle / pack prompt is open. When a capture fails (no result) it goes on where it was. After a program start it waits for the first result. It never changes verdicts, records or the PLC.

### 2. Area & windows {#parts-area}

Set them in this order: ① the part's area on the canvas → ② check and test the windows inside the part image → ③ add a window check if needed.

**Image used for cropping**: live (the cameras now) or a saved merged image. With a saved merged image you can work without parts or cameras.

![Part area on the canvas](img/e-parts-area.jpg)

**Part area on the canvas**:

- **Rectangle**: click the canvas to move the area's centre there. x, y (top-left corner), w, h (width, height) and rotation (−45 to +45°, + = clockwise) can also be typed. Blue = current area, yellow = unsaved, grey dashed = the part file's value.
- **4 corners** (parts whose file uses 4 corners): **Move together** (a click moves all four corners) or **Corner by corner** (drag a corner, or type TL / TR / BR / BL x, y).
- **Save** writes it to the part file. "Cut result" shows the part image of the saved area.
- **Copy to other parts**: copies the crop area and mm/px to other parts.

> [!WARNING]
> It cannot be saved when a window would fall outside the new area. Move the window or make it smaller first.

![Windows](img/e-parts-windows.jpg)

**Windows (steps that look at part of the part image)**: the area of the part image a step looks at (e.g. the katabu detector only sees a 480×240 px window).

1. Click a step in the list or its frame on the image.
2. Click the image, or type x, y, w, h, to move the window.
3. **Test this window (unsaved)** runs the detection in that window (nothing is saved, judged or sent to the PLC).
4. If it is right, press **Save in the part file**.

The window's shape and its surroundings are all changed here too (no hand edits of the part file):

- **Window shape**: **Whole image** / **Left strip** / **Right strip** (strip width in px) / **Rectangle** (x, y, w, h). The choice shows in yellow on the image and can be tried with **Test this window (unsaved)** before saving. The padding stays when the shape changes.
- **Padding**: a border (white / black) put around the window before the model sees it; also for steps that look at the whole image. Use the same as in training.
- **Crop around each detection**: steps that look around each detection of another step (e.g. the half-inserted classifier) change the crop size or the margin around the box.

**Window checks (extra detection / classification)**: add a detection (count check) or classification (OK / NG classes) inside a window.

1. Press **Add check** and choose "Detect and count" or "Cut out and classify".
2. Draw the window on the part image, and set the name (a-z, 0-9, _), the NG reason and the model slot.
3. For detection, set the count rule (at least / exactly / at most) and the classes; for classification, the OK and NG classes.
4. Press **Add to the part file**. Without a model the check is saved switched off: link a model, then switch **On**.

### 3. Clips & pitch {#parts-clips}

![Clips & pitch](img/e-parts-clips.jpg)

**Scale (mm/px)**: kept per part, because each part sits at a different distance to the cameras. If measurements are off by a constant proportion, enter "AI measurement" and "real measurement" in **Compute from a real measurement** to get the new value.

**Clip chain**: edit the number of clips, their types, the pitch nominals and the checks per clip.

- **+** adds a clip, **×** removes one. Removing a clip joins the two segments next to it (nominal = sum, tolerance = the larger). Yellow values must be checked.
- **Detected item (all clips)** chooses which class of the detection model this part's clips are. It changes every clip at once.
- To change a single clip, use the type dropdown on that clip.
- A copy of another part can still ask for that part's classes (e.g. CLIPWHITE): a red **Classes the model does not have** appears. Choose the **Detected item**, or press **Remove … from this part**, then save.
- **Take a kind out of the part**: for a kind the model does not have (e.g. no HOLE in the new model) or that is no longer looked at. Its clips leave the draft and the pitches around them become one (their sum). Rules that only look for that kind are switched off (shown in orange with their reasons). **This changes what is inspected**: check the yellow pitches and try the changes on an image before saving. Do it for each variation.
- Type the nominal (mm) in each segment cell. **Don't measure** takes that segment out of the pitch table.
- The **Markings** row: markings between clips and markings in a window (katabu). Click a marking to open its settings; **Add a marking** adds a new one.
  - **How it is found**: **Between clips** = a class the clip detector finds (e.g. MARKINGPINK), looked for between the clips you choose (end – C1, C2 – C3 …). **Own detector (window)** = like the katabu, its own model looks only in a window of the part image (move the window on **2. Area & windows**; link the model to its slot on the Models page).
  - **Check**: **There or not (no tolerance)** or **Distance (nominal ± tolerance)**. A distance is measured from the clip (end) on the left or on the right and shows as a column of the pitch table (not in TOTAL).
  - **Wrong colour (NG)**: that class in the marking's place = NG (e.g. MARKINGYELLOW where pink belongs → Wrong marking colour). Nothing found = the **NG reason when not found** (default: Marking not found).
  - On a part with RH / LH, a new marking goes into the other variants mirrored (place, window, side). Changes can also be saved for one variant.
  - On a part that checks clips and markings in one order (e.g. 828387YA1A), the purple markings belong to that order: click one to move it, change its colour or remove it (NG → Wrong clip colour / order, Wrong marking colour).
  - After **Try**, the markings found and the measured distances appear (green = OK, red = none / wrong colour).
- The rows below are the checks per clip (e.g. half-inserted). Click a check's name to open its settings: model, clips it looks at, NG reason and more.
- Every edit is a draft. **Try** runs it on an image; check with **Diff**, then **Save in the part file**.
- **Teach from image**: puts the count, types and measured values found on the tried image into the draft as nominals.

![Pitch spec and tolerance](img/e-parts-pitch.jpg)

**Pitch spec and tolerance**:

- **Nominal (mm)**: the drawing value. Save with **Save nominal to the part file**.
- **Judging ±**: the tolerance that decides OK / NG.
- **Displayed ±**: only shown on the inspection screen and the result image.
- **Set − and + separately (asymmetric tolerance)**: OK range = nominal − (− side) to nominal + (+ side).
- Save with **Save tolerances in the part file**.
- The daily-check gauge (GAUGE_100MM) comes with the program, so its file is not changed. Its nominal cannot be changed; its tolerances are saved in this PC's settings with **Save tolerances on this PC** (**back to the program's value** undoes it). Send them to the other PCs with the daily-check row of the [asset manager](#assets).

> [!WARNING]
> If the judging tolerance is larger than the displayed one, parts pass over a wider range than shown. Check the yellow warning when it appears. Saving nominals or tolerances changes the verdict on every station that uses this part file.

### 4. Detection settings {#parts-detect}

![Detection settings](img/e-parts-detect.jpg)

Set the **image size** and **confidence** of each step that uses AI.

| Field | What |
|---|---|
| Image size (px) | Size of the image given to the model (a multiple of 32; empty = the training size) |
| Confidence | Detectors: lower = fewer misses, more false detections. Classifiers: below it the result is "unsure" (NG / recheck / next classifier) |
| Applies to | Every variant, or this variant only |
| Note | A memo (e.g. retrained 2026-12) |

**Try in the detection viewer** tests the values before saving. If they are right, press **Save to the part file**.

### Export / import {#transfer}

![Export / import](img/e-transfer.jpg)

Make part packages (.zip) to move parts to other PCs, and import them. Parts are not installed with AIKENSA: a new PC gets them from a package.

**Export**:

1. Tick the part files (**Select all** / **Select none**).
2. Choose **Include AI models** (normally on; may be off when the models are published and the other PC has internet) and **Include this PC's values** (normally on).
3. Press **Export (.zip)** (it can take some tens of seconds).

The place the models come from ([Model updates](#updates)) goes along, without the access key. The lens and homography calibration is not included (each PC needs its own).

**This PC's values** are the camera offset per part (the per-part offset of the [manual adjustment](#calibration), also for the three daily-check positions) and the position of the daily-check crop. They are the start for a new PC. The manual adjustment shared by all parts is not included: it corrects the camera position of that one PC. "Warnings" lists missing models, sounds and similar.

**Import**:

1. Press **Choose .zip** and pick the package. It is checked first and the changes are listed; nothing changes yet.
2. Check the states: new / same / changed / different. Rows with missing models can only be ticked while **Get the models from …** is on (the models are downloaded after the import).
3. If needed, turn on **Replace parts marked "changed"**. When a part's crop differs, **Also import the crop** appears (off = this PC's crop stays). **Also import the camera offsets** and **Also import the settings per PC** are on by themselves while this PC has no such values yet. If it has its own, they are off; turning them on replaces those (the earlier ones stay in the history).
4. Press **Import n**. The backup folder of replaced files is shown.

### Asset manager {#assets}

The publishing PC sends part settings (part file and pictures) to the same place as the AI models ([Model updates](#updates)). The other PCs see that a newer version is there and take it **by hand**. Nothing comes by itself, so a wrong setting on the server changes no PC until somebody takes it.

The page reads the newest list from the server when it opens (**Check now** reads it again). State of each part:

| State | Meaning |
|---|---|
| Up to date | The same as the newest version on the server. |
| Newer version | This PC has an earlier version. The dashboard shows a notice too. |
| Not on this PC | The part is only on the server. |
| Changed on this PC | Differs from every version (changed here). Taking a version replaces it. |
| Not published | The part is only on this PC. |

**Take**:

1. Press **Take version …**. It is downloaded and checked, and the files that would change are listed (nothing changed yet).
2. If an orange "Models not published yet" appears, ask the publishing PC to publish them on [Models → Publish](#publish). Until then that part cannot be inspected. Published models come with the [model updates](#updates) after taking.
3. When this PC already has the part, choose **Also take the server's crop** (off = this PC's crop stays, only the other settings change) and **Also take the camera offsets (per part)** (on when this PC has none yet). A different crop or offset alone does not make a part "Changed on this PC" (the "This PC" column says "Crop: this PC's own").
4. Press **Take**. Replaced files are kept in data\backups.

**Go back**: choose a version from **Earlier** and take it. Every earlier version stays on the server.

**Publish** (publishing PC only): the crop and this PC's camera offsets of the part (per part) are published with the part settings ("With camera offsets"). Tick the parts, write **What changed** and press **Publish**. Drafts cannot be published. When you add a new check (e.g. half-inserted), publish its model on [Models → Publish](#publish) too (the row says "Model not published"). Publishing changes no other PC until it takes the version.

**Daily-check gauge**: the gauge comes with the program, so its file is never published nor replaced. Its row says "Daily check: comes with the program", and what is published and taken is only each PC's **position and tolerances** (crop, rotation, windows, mm/px: the values of Daily check → adjust position; tolerances: **Save tolerances on this PC** on the part page) and its **camera offsets** (per part). The AI values (SAM border, [SAM 2](#sam)) stay each PC's.

- Publishing PC: after setting the position and tolerances, tick the gauge like any part and press **Publish**. Every change of the position, tolerances or offsets makes a new version.
- Each PC: **Take version …**, then choose **Also use the server's daily-check position and tolerances** (off = this PC's values stay) and **Also take the camera offsets (per part)**. The current position stays in the settings history. After taking the newest version the gauge is "Up to date" also when this PC keeps its own position (the "This PC" column says which version was taken).
- Going back to an earlier version and archive / restore / delete work as for any part.

**Archive / restore / delete** (publishing PC only): choose it from **⋯** at the right of the row.

- **Archive**: the other PCs no longer see the part (a PC that already has it sees "Archived"; its part file stays). Every version stays, and **Restore** shows it again.
- **Delete from the server**: every version is removed from the server; this cannot be undone. The part files on the PCs stay, so this PC can publish it again.

## Models {#models}

Check AI models (.pt) and link them to a part's model slots. Recipes refer to models by an alias (e.g. `828XXW0X0P/clip@current`), so updating a model never edits a recipe.

### Status per part

![Models — Status per part](img/e-models-status.jpg)

- For each part: AI models, classes, crop and state (Ready / Not ready / Recipe error).
- A part that is not Ready gives NG when inspected.
- **Details** opens the model and class check of that part.
- The **search box** narrows the list by a piece of the part number, model name or file name (also on Registered models).
- **Check now** at the top looks for newly published models (and takes them when automatic updates are on). The list on **Registered models** shows for each model "release N" (the same as the published one), "update waiting" and so on.

### Import & link

![Models — Import & link](img/e-models-import.jpg)

1. **1. Import a model**: press **Choose a model file (.pt)**, or pick an imported model.
2. **2. Link to**: choose the part (recipe) and the model slot.
3. If a class has another name than in the part, or is not wanted, correct it under **How the new model's classes are used**: for each class choose a name the part uses, or **Not used**. **No new training is needed.** A copy of the model with these names is linked; the original stays. A class set to **Not used** is not detected.
4. Look at the table **Old and new model compared**: each class with its ID and name in both models. **match** and **other ID (same name)** are fine. Do not link the model when a class marked **used** is **not in the new model** or **written differently**. Other parts with the same model (LH / RH …) are checked too. When only another part uses a class the new model does not have (e.g. HOLE), **Keep the current model for …** is ticked: that part keeps its model on a slot of its own, and the chosen part and the other parts on this slot change to the new one.
5. Read the check. A wrong task (detect / classify …) cannot be linked. Class warnings can be accepted with the confirm tick box.
6. Enter a **Note** and press **Link**. The model is used from the next inspection.
7. **3. History**: **Restore this version** brings back an earlier model.

> [!NOTE]
> **When you train a model again, keep the class names the same** (capital letters too, e.g. `CLIPWHITE`). The class IDs (their order) may change. Older part files that list IDs are changed to names automatically at the start (the earlier file stays in the history folder). The names are those of the model that was linked when the IDs were written.

> [!TIP]
> Models of clip checks and window checks can also be linked from that check's settings ("Link model"), together with the OK / NG classes.

### Publish {#publish}

![Models → Publish](img/e-models-publish.jpg)

Sends a retrained model to every PC. Only on the publishing PC ([preparation](#updates)).

1. On **Import & link**, link the new model to the part on this PC.
2. Try it in the [detection viewer](#detection) with OK and NG parts.
3. Open the **Publish** tab. Only models that differ from the published ones are shown.
4. Tick the models, write **What changed** and press **Publish**.

- PCs with automatic updates use the model within about 30 minutes. A new gauge model makes the daily check of that day necessary again.
- When a model cannot be published because a part uses a class it does not have, press **Keep the earlier model for …** if it is shown. That part gets a model slot of its own and both models can be published. Publish the part's settings on [Asset manager](#assets) too. The other PCs split the slot the same way by themselves when they update. No part changes what it inspects.
- A PC with an older program does not use a list of this kind and goes on with its models ("update AIKENSA"). Restart AIKENSA there to update it; the new model then arrives.
- If it was not good: restore the earlier model under **3. History** and publish again. Every PC then goes back to it.

> [!WARNING]
> A .pt file uploaded directly on the Hugging Face website is not used by other PCs. Always publish from this page. For safety, models without the publishing PC's signature are refused.

### Daily-check gauge: YOLO + SAM 2 (two-step detection) {#gauge-sam}

The ends of a YOLO box can be a few pixels off, so the gauge length (100 mm ≈ 627 px, 1 px ≈ 0.16 mm) may not be stable. With two-step detection **YOLO finds the gauge**, **SAM 2 cuts out its exact outline**, and the length is measured on the outline.

- The YOLO box is made a little larger (default: 10 % + 8 px on every side) before it goes to SAM 2, so the outline covers the whole gauge even when YOLO cut off its ends.
- SAM 2 looks only at a crop around the box: the gauge fills SAM's 1024 px input, so the outline keeps the image's own resolution.
- The length is the long side of the smallest rotated rectangle around the outline (a slightly tilted gauge keeps its true length). The mask is not turned into an upright bounding box first (only `measure: box` measures the upright box).
- No outline, or an outline whose length differs from the YOLO box by more than 30 % (SAM outlined something else), is NG **Gauge outline not found** (GAUGE_OUTLINE_NG). The YOLO box is never measured instead.

How to use it:

1. Add the model slot `sam` and the step `refine` to the gauge's part file (`data/parts/DAILY_CHECK/GAUGE/GAUGE_100MM.yaml`), as in the example below.
2. On **Settings → [SAM 2](#sam)**, choose a model (e.g. SAM 2 tiny) and press **Download and link to the parts that use SAM**. The program downloads it and links it to the slot **sam**.
3. Change the box expansion on **Settings → SAM 2** ("Box expansion for SAM", or the part page's AI model settings). Try values without saving in the **Detection viewer**.
4. Run a daily check and look in the result image (or **Settings → SAM 2 → Preview**, the **Detection viewer**) whether the white rectangle sits on both ends of the gauge.

**Reading the result image** (daily check, detection viewer, preview):

| Shown | Meaning |
|---|---|
| Dashed yellow box "SAM border" | The box given to SAM (the YOLO box enlarged). Right when it is a little outside both ends of the gauge. |
| Yellow line | The outline SAM returned (the largest piece of the mask) |
| White rectangle | What the length is measured on (the smallest rotated rectangle around the outline); its long side is the value |
| Dashed orange "SAM border (not used)" | No outline, or its length differed too much from the YOLO box, so it was not used (NG: gauge outline NG) |

```yaml
models:
  gauge: { alias: DAILY_CHECK/gauge@current, task: detect }
  sam:   { alias: DAILY_CHECK/sam@current, task: sam }        # SAM 2 tiny / base
pipeline:
  # … detect and gauge stay as they are …
  - { id: count, step: count_check, source: gauge, expect: 1 }
  - id: refine                  # YOLO box → SAM 2 outline
    step: sam_refine
    source: gauge
    model: sam
    margin: 0.1
    margin_px: 8
    context: 0.25
    measure: rotated
  - { id: length, step: span, source: refine, mode: box_width, column: "100mm" }
  - { id: length_ok, step: tolerance_check, source: length, spec: length, tol: tolerance }
verdict:
  - { when: empty(gauge), reason: GAUGE_NOT_FOUND }
  - { when: fail(count), reason: GAUGE_COUNT_MISMATCH }
  - { when: empty(refine), reason: GAUGE_OUTLINE_NG }
  - { when: fail(length_ok), reason: GAUGE_LENGTH_NG }
```

| Setting | Default | Meaning |
|---|---|---|
| margin / margin_px | 0.1 / 8 | How much larger, on every side, the YOLO box is when it goes to SAM (% and px on screen). Larger when YOLO cuts off the ends; smaller when something else lies next to the gauge. |
| context | 0.25 | Extra room of the crop SAM looks at (part of the box size). |
| measure | rotated | rotated = long side of the rotated rectangle (recommended); box = width of the outline's upright box. |
| max_change | 0.3 | An outline whose length differs from the YOLO box by more than this is not used. |

> [!TIP] Tiny or base
> On the GPU (RTX 5060) SAM 2 tiny takes about 6 s to load the first time, then less than 0.1 s per position: only the first daily check is a little slower. Try tiny first; use base+ if the outline is not stable (switch on Settings → SAM 2).

> [!IMPORTANT]
> The gauge's scale (mm/px) was set with the width of the YOLO box. The SAM 2 outline is more exact than the YOLO box, so check the scale (does it read 100 mm?) after switching.

## Detection viewer {#detection}

Runs a part's recipe on one image. It is not an inspection: nothing goes to the results, counters, PLC or MySQL.

![Detection viewer](img/e-detection.jpg)

1. Choose the **Part** (the daily-check gauge is in the list too).
2. Choose the **Image**: Live (camera), Saved canvas, or File (a part image / a whole canvas).
3. Press **Detect**.
4. Read the verdict, reason, result image, the result of each step and the detection / classification tables (class, confidence, position, size).

Change values in the AI model settings card and press **Detect** to try them without saving (orange rows = unsaved). If the result is good, press **Save to the part file**; otherwise **Discard changes**.

<!-- end -->
<!-- agc -->
## I/O (PLC) {#io}

This screen shows the PLC's Modbus registers: the values the PLC wrote and the answers AIKENSA wrote, always up to date.

![I/O (PLC)](img/e-io.jpg)

- **Badge at the top right**: AIKENSA's address and port, and the state of the PLC (connected / waiting / server stopped).
- **From the PLC (written by the PLC)**: part number and part name, lot, serial, PLC instruction. **Registers (raw values)** below them lists every value the PLC wrote.
- **To the PLC (written by AIKENSA)**: serial echo, results of the set check and the tape check, state. The marks for positions 1 to 5: no part = orange, OK = green, NG = red.
- **DIO**: the inputs and outputs of the SiO unit ([Settings → DIO](#dio)).
- **I/O events**: a log of the PLC connection, part changes, inspection results and so on.
- **Virtual PLC**: only on development stations. It writes values and instructions in place of the PLC. A real station does not have it.

### Registers the PLC writes

These are holding registers. The addresses are the same as on the old AGC.

| Address | Name | What |
|---|---|---|
| 50 | Part number | 1 = J59J RH, 2 = J59J LH, 3 = 910930 RH, 4 = 910931 LH. 0 = keep the last part |
| 52–59 | Lot, letters | 2 letters per word (low byte first). 0 ends the text |
| 60 / 61 | Lot, digits (front / back) | Lot = letters + 5 back digits + 5 front digits (e.g. ISSKG,0000033937) |
| 62 / 63 | Serial (front / back) | Serial = 5 back digits + 5 front digits |
| 85 / 86 | OK / NG of the IV4 sensor | Used as the result of the tape check when the lot is "IV4" and **IV4 lots take the IV4 sensor's result** is on for the part |
| 100 | PLC instruction | 0 = idle, 1 = set check, 2 = tape check, 3 = re-inspection, 5 = shut down PC |

The other registers (0–24, 70–72, 80–84) are only shown on the screen and not used.

### Registers AIKENSA writes

| Address | Name | What |
|---|---|---|
| 126 / 127 | Serial echo (front / back) | Shows which tray the result belongs to |
| 134 / 135 / 136 | Set: no part / OK / NG | Position bits |
| 137 | Pallet error | 0 = none. 1 for a wrong tray, when the part checks the tray markers (the value is in the part file) |
| 154 / 155 / 156 | Tape: no part / OK / NG | Position bits. The result of a re-inspection is written here too |
| 164 | State | 0 = idle, 1 = set result written, 2 = tape result written (also for a re-inspection) |

**Position bits**: bit 0 = position 1 (top of the picture) … bit 4 = position 5. In the picture above, positions 1, 2 and 4 are OK, so Tape: OK is 11 (1 + 2 + 8). Position 3 is NG, so Tape: NG is 4. Position 5 has no part, so Tape: no part is 16.

### The order of the exchange

1. The PLC writes the part number, lot and serial, and after them the instruction (1, 2 or 3).
2. AIKENSA inspects, writes the serial echo and the results, and **the state last**. The PLC reads the results only after the state is 1 or 2.
3. When the PLC sets the instruction back to 0, AIKENSA sets all results and the state back to 0.

- An instruction is carried out only once. To ask for the same check again, set the instruction to 0 first, then write it again.
- An instruction that is not in the table above (such as 4) does nothing. No answer is written either.
- When the lot or serial is empty (all 0), the last values stay in use.
- After a restart of AIKENSA all registers start at 0. Until the PLC writes its values again, the part is "Waiting for the PLC's part".

> [!IMPORTANT]
> The addresses are in `config/agc/registers.yaml`. It works only when the PLC program uses the same numbers. Never change only one side.

## Parts & recipes {#parts}

On this screen you open the AGC part files one by one, fit the positions on the camera picture, change the check values, test them and then save.

![Parts & recipes](img/e-parts.jpg)

1. **Part**: choose the part to change. The PLC part number is in brackets. At first, the part the PLC has chosen now is open.
2. **Camera picture**: the 5 **positions** (green, 1 at the top) and the **tray markers** on the left and right (violet, L and R). Drag a corner point to change the shape, drag inside to move all of it. **New picture** takes the camera picture of now.
3. **Left end / Right end** (**Checks** tab): **Check** on / off, and the range that is OK (**Δx min**, **Δx max**). The set check and the tape check have their own values: switch between them with **set check** / **Tape / re-inspection** above.
4. **Test**: inspects the camera picture of now with the values you changed. Nothing is saved, counted or sent to the PLC.
5. **Save**: saves to the part file. It is used from the next tray. Until you save, "unsaved" is shown next to the part. **Undo changes** goes back to the saved values.

### What Δx means

The AI model of an end finds two points. **WS** is the end of the part (in the tape check: of the tape), **MARKER** is the point of the mark. **Δx** is the sideways difference between these two points.

- Δx = x of MARKER − x of WS (in px of the cut picture, not mm). 0 does not mean the right position.
- Between **Δx min** and **Δx max** the end is OK, outside it is NG. When one of the points is not found, it is "miss" and NG.
- The order of the subtraction is the order of `classes` in the part file (second − first). Only at the right end of the tape check of J59J (RH / LH), as imported from the old AGC, the order is the other way round. There, plus and minus are swapped too.

**How to choose the range**: **Test** several OK and NG parts and write down the numbers of L (left end) and R (right end). Choose a range with all numbers of the OK parts inside and those of the NG parts outside. To see the numbers from production, press a row on **Results**.

### The other values on the Checks tab

| Field | What |
|---|---|
| **Detection threshold** | A lower value finds more. There are fewer "miss", but the AI finds a wrong point more easily |
| **Centre check** (tape check, re-inspection) | Checks the area between the two ends. It cannot be used with the models of the old AGC (see the note below) |
| **IV4 lots take the IV4 sensor's result** (tape check) | When the lot is "IV4", AIKENSA does not inspect and returns the IV4 sensor's result that is in the PLC. It is not counted. A re-inspection does not use it: it inspects with the camera |
| **Re-inspection counts for the lot too** | Off by default. When it is on, the result of the re-inspection replaces the earlier result of the tray and is sent to MySQL too |

The re-inspection (PLC instruction 3) uses exactly the values of the tape check. It has no ranges or threshold of its own.

> [!NOTE] Why the centre check cannot be used
> The centre models imported from the old AGC are of a kind this check cannot use (detection models). That is why its switch is grey and cannot be switched on.

> [!NOTE] Why the check of the right end is off
> On the old AGC the checks of the right end and the centre did not work: they were always taken as OK. In the imported parts both are off, and the result shows "—" (not checked). Before you use the right end, **test** it with both OK and NG parts.

### The Basic and Tray markers tabs

| Field | What |
|---|---|
| **Part name** (ja / en / id) | The name on the screens, for each language |
| **PLC part number** | The number the PLC uses to choose this part. A number that another part has cannot be saved |
| **Result partName** | The number in the results and in MySQL (old AGC: 5–8). When you change it, the counts go on as those of another part |
| **Check the tray markers** | Off by default = only shown. When it is on, the AI reads the marks at the left and right of the tray, and a tray with other IDs gives the PLC a pallet error. OK / NG of the positions does not change |
| **Left marker ID** / **Right marker ID** | The numbers of the marks on the correct tray |

### The test result

![Test result of the set check](img/e-parts-test.jpg)

1. Choose **set check** or **Tape / re-inspection** and press **Test (…)**. The tray under the camera must be in the state of that check.
2. The **Test result** appears below. At its top right are the number of OK and NG and the time it took.
3. Look at the frames and numbers of each position. Green frame = OK, red frame = NG, grey "OFF" = an end that is not checked. The small dots are the WS and MARKER the AI found.
4. If a part is cut off in its picture, or sits too high or too low, correct the position on the camera picture above and test again.

In the picture above, Δx of position 2 is −43.7. This is outside the range (−40 to −20), so it is NG. Position 5 has no part, so it is "none".

- A test is not possible while a tray is inspected. Wait a moment and press it again.

### History

Every save keeps the file as it was before in `data/agc/part_history/<ID>/`. To go back, choose the date and time on the **History** tab and press **Back to this version**. The file from before going back stays in the history too.

### Adding a part, moving parts to another PC

The screen cannot make a new part, and there are no part packages. Copy the part files in `data\agc\parts\` instead.

1. Copy the file of a similar part and use the new ID as the file name (e.g. `AGC_NEW.yaml`). When you only move a part to another PC, put the file into the same folder there and go on with step 3.
2. In the file, change `id`, `plc_code` (PLC part number), `result_part`, `name` and the slots (`alias`) under `models` to those of the new part. No other part may have the same `id` or `plc_code`.
3. Register the models with the command on [Models](#models).
4. Check that the new part is green in **5. AGC parts and AI models** on Setup. Then fit its positions on this screen and **test** it.

> [!WARNING] Stop the machine before you change the files
> A part file with a mistake in it is not used. When two files have the same `plc_code`, neither is used. When two files have the same `id`, only the one whose file name is the `id` is used. For a part that is not used, the PLC gets NG for every position. The other parts are inspected as usual. Always check step 5 of Setup after a change: it shows a red mark with the name of the file that is not used and the reason.

## Models {#models}

The list of the AI models (.pt) the AGC parts use. This screen is view only. To replace a model, use the command in PowerShell.

![Models](img/e-models.jpg)

Press a slot (alias) in the list on the left: its file, type, classes (id → name) and more are shown on the right. To shorten the list, type a piece of the part or file name into the search field.

| Slot | Used for | Classes used |
|---|---|---|
| `AGC/exist@current` | Is there a part (all parts) | `nashi` = no part |
| `AGC/tray@current` | Tray markers (all parts, only when their check is on) | The number of the mark = the number at the end of the class name (e.g. `m_2` = 2) |
| `AGC<part>/set_left@current`, `set_right` | Left end and right end in the set check | `WS`, `MARKER` |
| `AGC<part>/tape_left@current`, `tape_right` | Left end and right end in the tape check and re-inspection | `WS`, `MARKER` |
| `AGC<part>/tape_center@current` | Centre check (leave it off) | — |

`<part>` is J59JRH, J59JLH, J30RH or J30LH.

### Replacing a model

Use this command in PowerShell in the AIKENSA folder (`<file.pt>` = the file of the new model, `--alias` = the slot to replace):

```
backend\.venv\Scripts\python.exe -m aikensa models add <file.pt> --alias AGCJ59JRH/tape_left@current
```

1. Stop the machine and run the command.
2. Open Models again and check the file name and the classes of the slot.
3. Press **Test** for this part on [Parts & recipes](#parts). If the class names do not fit, the error appears here. The new model is also loaded now, so the next tray does not have to wait for it.
4. Check that **5. AGC parts and AI models** on Setup is still "Done".

- AIKENSA does not need a restart. The new model is used from the next inspection.
- **Going back to the earlier model**: run the same command with the earlier file. The files of registered models stay in `data\models\store\`.
- This registers the model on this PC only. Run the same command on each other PC.

> [!IMPORTANT] Keep the class names when you train again
> The part files name the classes of the models (the end models: `WS` and `MARKER`; is there a part: `nashi`; upper and lower case must match too). The class ids (their order) may change. A model without a name that is needed gives an inspection error (`model … has no class …`): every set check and tape check of that part is then NG for every position. Step 5 of Setup shows "class mismatch(es)".

<!-- end -->
<!-- line -->
## Data acquisition {#acquisition}

Saves images only, without inspecting (no verdict, counters or MySQL). Use it to collect training images for a new part or model.

![Data acquisition](img/e-acquisition.jpg)

1. Choose **Image to save**: Part region (to retrain an existing part's model), Merged, or Raw cameras.
2. For a part region, choose the **Part**. Use **PNG (lossless, recommended)**.
3. **Destination**: base folder (empty = the default place; USB or network folders work too), folder (e.g. `<part>/OK`) and file name prefix (OK_ / NG_).
4. Capture:
   - **Capture**: one image
   - **Series**: automatic captures with an interval (s) and a count
   - **Inspect button captures**: while on, the PLC inspect button captures instead of inspecting. About 20 s after the page is closed it goes back to inspecting by itself.
5. Check the saved images and counts under "Recent images".

Train outside AIKENSA (Ultralytics), then link the new .pt on [Models](#models).

### Export the images of inspections {#acquisition-export}

![Export inspection images](img/w-export.jpg "small")

**Export inspection images** at the top right (**Export images** on the inspection screen) puts the images that were saved automatically with the inspections into one .zip. Images captured on this page are not in it.

1. Choose the **part** and the **period** (today, last 7 days, all, from – to). "All variants" exports RH / LH etc. together.
2. Choose the **verdicts** and **images**. At first only the raw images (nama) of OK and NG are chosen; tick RECHECK and the result images (kekka) when you need them.
3. Check the numbers and the size, then press **Export**.

The .zip has folders such as `<part>/OK/nama/` and `<part>/NG/nama/`, and `results.csv`, the table of these inspections with the file name of each image. Images deleted after the [storage days](#storage) cannot be exported. The export waits while an inspection runs, so it can be used during production.

<!-- end -->
<!-- agc -->
## Data acquisition {#acquisition}

Saves camera pictures only, without inspecting (no verdict, counters or MySQL). Use it to collect training images for a new part or model.

![Data acquisition](img/e-acquisition.jpg)

1. **Image to save**: this machine only has **Raw cameras**. Tick **cam1** (inspection camera) and untick **cam2** (tape camera).
2. Use **PNG (lossless, recommended)**.
3. **Destination**: base folder (empty = the default place `data\datasets`; USB or network folders work too), folder (e.g. `J59JRH/OK`) and file name prefix (OK_ / NG_).
4. Capture:
   - **Capture**: one image
   - **Series**: automatic captures with an interval (s) and a count
5. Check the saved images and counts under "Recent images".

- The PLC's inspections go on as usual while you capture.
- Nothing can be captured when a ticked camera gives no picture.

**Training with the images saved by inspections**: the AI does not see the whole camera picture, but the pictures cut out for each position. The raw images (nama) saved with every inspection are these cut pictures. Copy the ones you need from `data\images\<date>\agc\<part ID>\` to another folder (they are deleted automatically after the [storage days](#storage)).

Train outside AIKENSA (Ultralytics), then register the new .pt with the command on [Models](#models).

<!-- end -->
## System {#system}

![System](img/e-system.jpg)

Shows the version, the station (name and ID), Python, OS, the folders, and the station configuration in use (JSON, read-only).

Logs are in `data\logs\`:

| File | What |
|---|---|
| aikensa.log | The server log (10 MB × 10) |
| fault.log | Crashes |
| supervisor.log | The logon supervisor |
| update.log | Automatic updates |

## Maintenance and troubleshooting {#trouble}

### Daily checks

<!-- line -->
- All header badges are green (Server Connected, I/O Connected, cam1 / cam2 Running).
- The bottom line of the dashboard shows "Cameras 2/2 running", "PLC connected", "MySQL unsent 0".
- The workers do the daily check.
- Check the amount of stored images on Settings → Image storage.

<!-- end -->
<!-- agc -->
- All header badges are green (Server Connected, PLC Connected, cam1 / cam2 Running).
- The bottom line of the dashboard shows "PLC connected", "Cameras 2/2 running", "MySQL unsent 0" (no MySQL there on a PC with MySQL set to OFF).
- The employee number is entered on the **Inspection** screen.
- There is no tray marked "error" on **Results**.
- Check the amount of stored images on Settings → Image storage.

<!-- end -->
### Setup stops with "WinError 1114 … c10.dll"

Not a GPU or driver problem: PyTorch cannot start because the Microsoft Visual C++ runtime is too old.

1. Download https://aka.ms/vs/17/release/vc_redist.x64.exe and run it (administrator rights needed).
2. Restart Windows.
3. Run `bat\setup.bat` again. If it asks "Install the CPU-only build instead?", answer **N**.

### A camera drops out

- The red notice says what to do. It usually reconnects by itself. Replug the USB3 cable and wait about 10 s.
- Close other software that uses the camera (e.g. IC Capture). Check Windows USB power saving.
- If it keeps dropping, replace the cable or hub.
<!-- line -->
- After replacing a camera, assign the new serial on Settings → Cameras, then redo the lens calibration and the homography.
<!-- end -->
<!-- agc -->
- Check that the old AGC program is not running. It uses the same camera, so the two cannot be used at the same time.
- When an instruction arrives while cam1 (inspection camera) has stopped, the PLC gets NG for every position. When only cam2 (tape camera) has stopped, the notice is orange and the inspections go on.
- After replacing the inspection camera, assign the new serial on Settings → Cameras and check the positions of every part on [Parts & recipes](#parts).
<!-- end -->

<!-- line -->
### The I/O (PLC) drops out

- The header shows "I/O: Disconnected", the dashboard "PLC not connected". It reconnects by itself (at least every 30 s).
- Check the LAN cable, the SiO power and the PC adapter's address and subnet, then **Test connection** and **Save and connect** on Settings → PLC input.

<!-- end -->
<!-- agc -->
### The PLC does not connect

The header shows "PLC: Disconnected", the dashboard "PLC not connected". Look at the badges of the PLC card on [Settings → AGC](#agc).

- "**cannot listen**" (red): the listen address is not an address of this PC, or another program (such as the old AGC) uses the same port. Quit the old AGC and set the address to 0.0.0.0 or to an address of this PC. AIKENSA tries again by itself every 5 seconds.
- "**listening**" and "**PLC connections 0**": AIKENSA is waiting for the PLC. Check the PLC's power, the LAN cable, this PC's IP address, and the address the PLC connects to (IP address and port of this PC). On a PC that is connected for the first time, check that `.\scripts\agc-firewall.ps1` was run in an administrator PowerShell ([Install](#install)).

When it is connected but no inspection starts, look at the PLC instruction on [I/O (PLC)](#io). If the value does not change to 1, 2 or 3, the problem is on the PLC side. When the same instruction is written twice in a row, the second one does nothing (set it to 0 first). Instructions 1, 2 and 3 always get an answer: when AIKENSA cannot inspect, it is NG for every position. Then see "Every position is NG" below.

<!-- end -->
### The server does not answer

- The header shows "Server: Disconnected / Connecting".
- With autostart, the supervisor restarts the server within seconds.
- Read `data\logs\aikensa.log`, `fault.log` and `supervisor.log`. Check http://127.0.0.1:8000/api/health.
- When started from the icon, check that the console was not closed, and double-click the icon again.

### Results do not reach MySQL

- On Settings → MySQL, look at "n unsent" and "oldest unsent". Read the red error and press **Test connection**.
- Results wait on this PC and are sent in order when the server is back.
<!-- agc -->
- When it says "table … not found", press **Prepare the table** on [Settings → AGC](#agc).
- Set checks, re-inspections that are not counted, inspection errors and results of the IV4 sensor are not sent to MySQL.
<!-- end -->

<!-- agc -->
### Every position is NG

When a red "Inspection error → all NG to the PLC" is shown on the **Inspection** screen, the inspection was not possible. The English text below it tells you the cause.

| English text | Cause | What to do |
|---|---|---|
| no frame from cam1 | No picture comes from the inspection camera | See "A camera drops out" above |
| no AGC part file has PLC part number 9 | No part file has the PLC's part number (here: 9). When (not used: …) follows, the part file named there cannot be used | Check the part setting of the machine and the **PLC part number** on [Parts & recipes](#parts). With (not used: …), read the reason given there and correct the part file |
| model alias '…' is not defined | No model is registered in this slot | Register one with the command on [Models](#models) |
| model … has no class … | The new model does not have a class name that is needed | Use a model with the right class names, or go back to the earlier model ([Models](#models)) |
| model … is a … model, not … | A model of the wrong kind is registered in the slot (e.g. a detection model for an end) | Register the right model with the command ([Models](#models)) |
| the part file does not name the classes of … | The part file has no class names (`classes`) for this model, because the model it was made with is not on this PC | Write the class names into `classes` in the part file (e.g. `[WS, MARKER]`). If you are not sure, contact the developer |
| centre check needs a classifier … | The **Centre check** was switched on by editing the part file directly | Switch it off on Parts & recipes and save |

When there is no inspection error, the AI judged "outside the range" or "not found". See "Wrong verdicts" below.

<!-- end -->
### Wrong verdicts

<!-- line -->
1. On the [Detection viewer](#detection), run the part on the live image and see which step gives NG.
2. Check the crop area and windows ([Area & windows](#parts-area)).
3. If the daily-check gauge length is off, check the calibration.
4. Try other confidence and image size values on the detection viewer ([Detection settings](#parts-detect)).
5. If needed, collect images with [Data acquisition](#acquisition) and retrain the model.

<!-- end -->
<!-- agc -->
1. Open the tray on **Results** and look at the result pictures and the numbers of L (left end) / R (right end).
2. Check that the part and the side (LH / RH) on the **Inspection** screen match the parts on the tray.
3. On [Parts & recipes](#parts), check that the 5 positions fit the tray. When the camera or the tray has moved, all positions are off.
4. If the numbers are just outside the range, check the position of the parts and the tape first, then think about the range of Δx. If there are many "miss", check the brightness of the picture and the **Detection threshold**, and try it with **Test**.
5. Check that the values on [Settings → Image](#image) and the lighting have not changed.
6. If needed, collect images ([Data acquisition](#acquisition)) and retrain the model.

<!-- end -->
### Commands (PowerShell, in the repository folder)

<!-- line -->
| Command | What |
|---|---|
| `backend\.venv\Scripts\python.exe -m aikensa ml check` | Check PyTorch and the GPU |
| `backend\.venv\Scripts\python.exe -m aikensa parts check` | Check every part file |
| `backend\.venv\Scripts\python.exe -m aikensa models sam-download sam2_t` | Download a SAM 2 model and link it to the parts that use SAM (as Settings → SAM 2) |
| `backend\.venv\Scripts\python.exe -m aikensa mysql check` | Check MySQL (read-only) |
| `.\scripts\update.ps1 -DryRun` | Check for updates (changes nothing) |
<!-- end -->
<!-- agc -->
| Command | What |
|---|---|
| `backend\.venv\Scripts\python.exe -m aikensa agc import-legacy <old AGC folder>` | Check the import of the old AGC's parts and AI models (`--apply` imports them; only once, at the beginning) |
| `backend\.venv\Scripts\python.exe -m aikensa models add <file.pt> --alias AGCJ59JRH/tape_left@current` | Register an AI model and link it to a slot |
| `backend\.venv\Scripts\python.exe -m aikensa models list` | List the slots and their files |
| `backend\.venv\Scripts\python.exe -m aikensa ml check` | Check PyTorch and the GPU |
| `.\scripts\agc-firewall.ps1` | Allow connections from the PLC (in an administrator PowerShell) |
| `.\scripts\update.ps1 -DryRun` | Check for updates (changes nothing) |
<!-- end -->
