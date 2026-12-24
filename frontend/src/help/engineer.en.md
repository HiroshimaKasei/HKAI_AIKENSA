# AIKENSA user manual — for engineers

## Introduction {#intro}

This manual is for the engineers who install, set up and maintain AIKENSA: the PC, cameras, calibration, PLC, parts (recipes), AI models, data collection and maintenance. For the workers' screens (daily check, select part, inspection, results) see "For workers".

### How it works

1. One to eight cameras (DFK 33UX178, 3072×2048) take a picture of the part.
2. Each image is corrected for lens distortion, then merged by a homography onto one **canvas** (in the template board's coordinates: 6751×3638 px for two cameras, 24012×2362 px for eight in a row). Every **camera set** has a canvas of its own.
3. The part image is cut from the canvas with the part's **crop area**.
4. The part's **recipe** (steps such as detection, classification and pitch measurement) runs on the part image and gives OK / NG / RECHECK.
5. The result is stored in this PC's database and image folder, and sent to MySQL (the central server).

### Where settings are stored

Settings live in two places: the part file and this PC. Always be aware which one you are changing.

| Stored in | What | To other PCs |
|---|---|---|
| Part file (`data/parts/<customer>/<vehicle>/<part>.yaml`) | Recipe, variants, camera set used, crop area, windows, mm/px, nominals, tolerances, bundle / pack intervals, result display time, inspection timer, AI settings | Moved with a part package (.zip) or the [asset manager](#assets) |
| This PC (`data/settings/<station id>/`) | Camera roles, image settings, PLC protocol, address, inputs / outputs and timing, inspection layouts, position and tolerances of the daily check, display, running time, image retention and sharing, MySQL, engineering password (the number of cameras and the camera sets are in `data/station/station.yaml`) | Set on each PC |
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
| Inspection builder | Make layouts that inspect several parts with one press |
| Models | AI model status, import, linking and history |
| Detection viewer | Run a recipe on one image without inspecting |
| Data acquisition | Save images for training |
| Calibration | Lens calibration, homography, merged canvas |
| I/O (PLC) | Input / output states and events |
| Settings | This PC's settings (cameras, image, PLC, MySQL and more) |
| System | Version, folders, station file |

> [!TIP] The engineering screens can be locked
> Set a password on [Settings → Lock](#lock): the workers then no longer see the engineering screens and buttons. Until a password is set, everybody can open them.

## Install and start {#install}

### Prerequisites

- Windows 11, NVIDIA GPU (RTX 50xx needs driver 570.65 or newer)
- Git, Node.js LTS, Python 3.11 (64-bit, only to install uv)
- The Imaging Source "IC4 GenTL Driver for USB3Vision Devices"
- WebView2 (part of Windows 11)
- Microsoft Visual C++ runtime (x64) 14.40 or newer (https://aka.ms/vs/17/release/vc_redist.x64.exe)

### Install

1. Clone the repository **outside Documents and Desktop** (e.g. `C:\AIKENSA`). Use a clone, not a copy of the folder: the automatic update needs it.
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

### Start at logon (optional)

1. In PowerShell run `.\scripts\install-autostart.ps1` (`-WhatIf` to preview, `-Uninstall` to remove). No administrator rights are needed.
2. Set up Windows automatic sign-in yourself (netplwiz).
3. At logon it updates, starts the server (restarted automatically if it stops) and opens the full-screen window.

### Automatic update

At every start, `scripts\update.ps1` does a git fast-forward update, and re-syncs the backend or rebuilds the UI when needed. With local changes or when offline it does not update and starts the current version. When GitHub does not answer it is tried for about 1 minute, then AIKENSA starts offline (seconds: `AIKENSA_UPDATE_WAIT_S` in `.env`). The log is `data\logs\update.log`. To turn it off, put `AIKENSA_AUTO_UPDATE=0` in `.env`.

### Quit and restart

- **Quit** in the header → **Quit** stops AIKENSA (the logon supervisor stops too). Double-click the icon to start it again.
- The Quit button is only shown on the station PC itself (not from other PCs on the LAN). It is refused during an inspection.
- If the server crashes, the logon supervisor restarts it within seconds.

## Setup {#setup}

The checklist for bringing a new PC into service. Work from top to bottom. The state of each step is read from the PC; press **Check again** after a change.

![Setup](img/e-setup.jpg)

| # | Step | Done when | Where |
|---|---|---|---|
| 1 | This PC (station name) | The station has a name | [Settings → This PC](#settings) |
| 2 | Install | AIKENSA runs (without a GPU, slowly on the CPU) | [System](#system) |
| 3 | Cameras | All cameras run | [Settings → Cameras](#cameras) |
| 4 | Lens calibration | Each camera is calibrated | [Calibration](#calibration) |
| 5 | Merging the cameras (homography) | The homographies of every camera set are valid | [Calibration](#calibration) |
| 6 | Parts, AI models and crops | Parts exist and their models are ready | [Parts & recipes](#parts), [Models](#models) |
| 7 | Lock for engineering (password) | A password is set (inspecting works without) | [Settings → Lock](#lock) |

- Each step has a badge: Done (green), Check (yellow), To do (red). The buttons on the right open the screen where the step is done.
- When everything is done: "Every step is done. Inspection can start."

### Bringing a new PC into service

1. Install and start AIKENSA. The first start creates this PC's station file (`data\station\station.yaml`) from the "Production line (2 IC4 cameras + SiO)" template.
2. When "Give this PC a station name" appears, enter the name on Setup → 1. This PC.
3. Decide the **Number of cameras** (it is locked from then on). AIKENSA restarts if it is not two. Then assign the cameras ([Cameras](#cameras)).
4. Do the lens calibration and the homography ([Calibration](#calibration)).
5. Export a part package on the source PC and import it on this PC ([Export / import](#transfer)). If the models are published, a small package without AI models is enough: enter an access key for this PC on [Settings → Model updates](#updates) and the models are downloaded automatically.
6. On [Models](#models), check that every part is "Ready".
7. On [Parts & recipes → Area & windows](#parts-area), check the crops with this PC's images.
8. Try a few parts on the [Detection viewer](#detection) and press **Check again** on Setup.
9. Set up the PLC and MySQL ([PLC input](#plc), [MySQL](#mysql)).
10. Set the engineering password, so that workers do not change settings ([Lock](#lock)).

## Settings {#settings}

Settings of this PC only, in tabs: This PC, Cameras, Image, PLC input, Inspection screen, Running time, Image storage, Image sharing, MySQL, Model updates, SAM 2, Assistant, Agents (MCP), Lock.

Common behaviour of most cards:

- **Save** records the value on this PC (`data/settings/<station id>/`).
- **Back to the station file** removes this PC's change and uses the station file's value again.
- A value changed on this PC has an orange "Changed on this PC" badge.

### This PC {#pc}

![Settings → This PC](img/e-settings-pc.jpg)

1. **Station name** (required, up to 40 characters): shown in the header and on exports. It can be changed at any time (e.g. Line 2, Line 3 JC2D).

- **Machine number**: the value of MySQL's machineNo column (empty = none).
- **ID**: made from the Windows computer name; it never changes. It names the data folders (`data\settings\<ID>`, `data\calibration\<ID>`).
- **Kind of machine**: the station template (e.g. Production line (2 IC4 cameras + SiO)). Change it with **Change kind of machine…** → **Change and restart** (not during an inspection).

> [!NOTE]
> The pictures in this manual were taken on a simulated development station. That is why they say "Running a development station", do not show the kind of machine, and the number of cameras cannot be changed there. A real station shows all of this.

### Cameras {#cameras}

![Settings → Cameras](img/e-settings-cameras.jpg)

**Number of cameras and camera sets**: decide first how many cameras this PC uses.

![Number of cameras and camera sets](img/e-camera-sets.jpg)

1. Set the **Number of cameras** (1 to 8), with names if you like (e.g. front 1).
2. A **camera set** is a group of cameras that are merged together. Every set has its own canvas, its own template board and its own homographies. If everything goes into one picture, keep the set "Main". For separate views, such as front and back, use **Add a camera set**. A camera may be in two sets (its lens is calibrated once, for both).
3. The **Template board** that fits the number is chosen for you ([list of boards](#calibration)). Print the **PDF to print** in its true size and enter the size measured with a ruler under **Measured square**.
4. Press **Save and restart**; a question shows what will happen. If the present number is right, press **Use this number**.
5. After the restart, choose the serial numbers of the added cameras under Camera roles below. Calibrate the lens of every new camera and the homography of every new set ([Calibration](#calibration)).
6. Each part says which set it is inspected with: Parts & recipes → Area & windows → **Camera set used** (shown when there are two or more sets). Check the crop after changing it.

**Locked number**: once chosen, the number and the sets are locked. To change them:

![The question before unlocking](img/e-camera-unlock.jpg)

1. Press **Change (unlock)**, read the warning, tick the box and press **Unlock**. It locks itself again after 15 minutes, when you save, or with **Lock**.
2. Change the number or the sets and press **Save and restart**. Before anything is saved, you see how many parts go on working, and every part, inspection layout and daily check that cannot be inspected any more, with the reason.

![Parts that cannot be inspected any more](img/e-camera-change.jpg)

> [!WARNING] After a change, the parts made so far might not work properly
> - **More cameras**: a set that parts use stays as it is, and a new set that merges all cameras is added for you. The parts made so far do not change. A set on a long board grows in length with everything in its place.
> - **Fewer cameras**: a part whose camera is gone is not inspected, so that it is never judged wrong. The part list shows "Cameras not ready".
> - **Going back**: unlock and choose **Put an earlier setup back**. Number, sets and boards are as before, and parts and calibrations work again (the last 5 setups are kept).

> [!NOTE]
> - The daily-check gauge measures the "Main" set only. There is no daily check for other sets yet.
> - When the number is reduced, the settings and calibration of the unused cameras are kept.
> - Several 3072×2048 cameras need separate USB3 controllers. On a single one the images lag or drop out.

**Camera roles**: choose by serial number which physical camera is cam1, cam2 and so on.

1. Check that "Connected cameras" lists as many DFK 33UX178 as you use, marked as supported.
2. Choose each **Camera (serial number)** and check on the live image what it sees (with two cameras: cam1 = left, cam2 = right; if they are the wrong way round, press **Swap cam1 and cam2**).
3. **Turn image 180°**: set it to match the mounting (template default ON).
4. **Requested fps (capture limit)**: the station default is 15 fps. Higher values load the CPU and USB more.
5. **Move calibration with the camera** (default ON): when cameras are swapped, the lens calibration, homographies and manual adjustments follow the physical camera (serial).
6. Press **Save roles**. The changed cameras restart and the header shows "Running".

> [!TIP]
> - Changing the 180° rotation converts the calibration exactly: no recalibration is needed.
> - After **replacing** a camera, assign the new serial and redo the lens calibration and the homography.
> - Only the DFK 33UX178 (3072×2048) can be used. Other models are shown as not supported.

### Image {#image}

![Settings → Image](img/e-settings-image.jpg)

The live views of the cameras are side by side, so you can compare their colour and brightness. With three or more cameras, choose under **Cameras side by side** which ones are shown (up to 4 at a time; at first the first two). The button of a camera set shows the cameras of that set. A camera that is not shown keeps its area and its unsaved changes; "Unsaved" stands next to its name.

Adjust exposure, gain, white balance, hue, saturation, gamma, black level, sharpness, contrast and noise reduction. Changes reach the camera at once (check them on the live view). The save button of each camera (**Save cam1** and so on) records them for that camera; they are applied at every start. The values stay with the camera itself (its serial number): when the roles are swapped, each camera keeps its own.

> [!TIP] Recommendation
> Once the lighting is final, turn auto exposure and auto white balance off and save fixed values. The images stay stable, and so do the AI results.

**Match the colour and brightness of the cameras**

1. Put the same white thing (white paper, a grey card) in front of each camera.
2. Press **Choose an area** and drag a box over the white part on the live view. Its **brightness** (0–255) and R, G, B are shown.
3. **① Match white balance and save**: sets red and blue (green stays) so that the area gets the **target colour of white**. Auto white balance goes off. R/G and B/G of 1.00 mean no colour cast.
4. **② Match brightness to 200 and save**: changes the **gain** or the **exposure time**, as chosen under **Match brightness with**, until the area has the target brightness. Auto exposure and auto gain go off; the other one of the two stays at its present value.
5. Do the same for the other cameras. With more than four, change **Cameras side by side** and go on.

The match buttons are off while a camera has unsaved changes: save them or go back to the saved values first.

The targets at the top right are the same for every camera of this PC. They are kept when a camera is matched. Use the same values on other PCs and the machines match too.

| Target | What |
|---|---|
| **① Target colour of white** (R/G, B/G, 0.50–1.50) | Normally 1.00 / 1.00 (no colour cast). Above 1: more red (blue). To copy the colour of another camera, enter the R/G and B/G shown for its area |
| **② Target brightness** (50–240) | Brightness of the white part |
| **Match brightness with** | **Gain**: the exposure stays the same, but more gain means more noise. **Exposure time**: no more noise, but moving parts blur when it is long (100 ms at most) |

If the target cannot be reached, the camera goes back to its old values and nothing is saved: use the other way or change the lighting, and match again. For the white balance, overexposed or very dark parts cannot be used.

### PLC input {#plc}

![Settings → PLC input](img/e-settings-plc.jpg)

**PLC connection, inputs and outputs**: how this PC talks to the PLC, and what every input and output does.

1. Put this PC's network adapter in the PLC's network (e.g. 192.168.0.x / 255.255.255.0).
2. Choose the **Protocol** and enter the IP address and port.
3. For Modbus and SLMP, set the range that is read (inputs) and, if you need it, **Write to the PLC** (outputs).
4. Press **Test connection**. "Answer received" means OK. The test reads the inputs once and writes nothing.
5. Assign the **inputs** and **outputs** and press **Save and connect** (not during an inspection). With outputs, a question comes first.

| Protocol | For | Note |
|---|---|---|
| SiO unit | The I/O unit of the present stations | Default 192.168.0.100, port 40001 |
| Modbus TCP | PLCs and remote I/O of many makers | Addresses from 0. Coils, discrete inputs and registers |
| SLMP (MC protocol 3E) | Mitsubishi iQ-R / iQ-F / Q / L | Open a TCP connection in binary code on the PLC. Only M, L, B, D, W (not X, Y) |

> [!WARNING] The output range belongs to AIKENSA
> AIKENSA writes the whole range of "Write to the PLC", also the points without a function. Choose addresses the PLC program uses for nothing else. If an output moves equipment, make sure it is safe before you save. Never use these signals for an emergency stop or a safety circuit.

**What inputs can do** (once, when they switch on):

| Function | Meaning |
|---|---|
| Start an inspection | The same as the inspect button |
| Inspection allowed | Inspections are possible only while it is on. No connection counts as not allowed |
| OK / NG count ±1, NG → OK, OK → NG | The same as correcting the counts on the Inspection screen. Only the **count** changes, never a saved result or its verdict |
| Reset the lot count | Held for at least 500 ms, against mistakes |
| Confirm bundling / packing | The same as the OK button on the screen |
| Select a part | One input stands for one part (or one inspection layout) |
| Bit of the part code + take over | For many parts. The PLC sets the code, then switches "take over" on. The codes are in the table **Part codes** |
| Next / previous part | In the order of the part codes |
| Part lies at a position | Part sensor of a position (P1 …) of the [inspection layout](#layouts). A position without a part is not inspected and not counted |
| Save a picture for training | With the settings of [Data acquisition](#acquisition) |
| Result has been read | Clears the result outputs (OK, NG …) |

- An input that is already on when the connection is made does nothing. Exception: when exactly one "Select a part" input is on, its part is selected (for a selector switch).
- When a layout inspects several parts, give every count input the part it counts. Without one it is refused.
- While there is no PLC, the protocol **Not connected (simulation)** lets you try the inputs on the I/O (PLC) page.

**What outputs can tell**: ready to inspect, inspecting, result is there, OK, NG, RECHECK, inspection failed, bundling / packing waits for confirmation, an input could not be carried out, code of the selected part, sign of life (blinks), camera problem. For every position of the [inspection layout](#layouts): OK, not OK, waiting, lamp (blinks = waiting, on = not OK).

- A result stays on until the next inspection. With a **Pulse** time it is on for that time only.
- "NG" is on for RECHECK too. When an inspection fails and there is no result, neither OK nor NG is given ("Inspection failed" is on).
- On the PLC, treat a sign of life that stops blinking as "AIKENSA is not running".

> [!NOTE] When the part the PLC asks for cannot be selected
> After a code that is not in the table, or a part that cannot be used, no inspection is possible until a part is selected again. Otherwise the part before it would be inspected by mistake.

**PLC inspect button timing**: used for every input. A press is recognised when it lasts at least "poll interval + debounce".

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

### Running time {#metrics}

![Settings → Running time](img/e-settings-metrics.jpg)

**Gap that counts as stopped** (default 10 min): a gap between two inspections longer than this is left out of the running time. Output (pcs/h) = inspections ÷ running time.

### Image storage {#storage}

![Settings → Image storage](img/e-settings-storage.jpg)

Each inspection saves two images: the raw image (nama) and the result image (kekka). Days older than **Keep for** (default 30 days, 0 = never delete) are deleted automatically (about 30 s after the start, every 6 hours and right after a save). The results data (database, MySQL) is never deleted.

> [!WARNING]
> Saving a shorter period deletes the older images at once. This cannot be undone.

### Image sharing {#share}

![Settings → Image sharing](img/e-settings-share.jpg)

Each station sends a share of its inspection images to one place, and the collecting PC (the publishing PC) downloads them. It is **on** from the start. To stop it, switch **Send inspection images** off.

- **Send to**: empty = next to the [model updates](#updates) place (on Hugging Face a private bucket `<owner>/aikensa-images`; for a folder, `aikensa-images` inside it).
- **Access key that may write**: empty = the model updates key. If that key may only read, enter a key that may **write** to the bucket here (saved encrypted). Check it with **Test connection**.
- **Share sent** (default 30 %) and **Always send every NG / recheck** (default on): which inspection is sent is decided per inspection and stays the same after a restart. Choose **Image as taken (nama)** and **Result image (kekka)**.
- Sending runs in the background of the server: nothing is sent during an inspection, a few files go between inspections, so the operator never waits. When it cannot send (no network, …) it goes on later where it stopped. **Send now** sends without waiting. Inspections made before sending was switched on are not sent.
- **Days kept in the shared place** (default 14): older images are not sent, and the collecting PC **deletes them there automatically** (about every 30 minutes).
- **Collecting PC** (default: the publishing PC): downloads the new images about every 30 minutes into `data\collected_images\<station>\<date>\<part>\` (stops when less than 5 GB is free). The table shows the images of each station there and on this PC. **Collect and delete now** runs it at once. **Open the downloaded images** opens their folder in Windows Explorer (only on the screen of this PC).
- **This PC**: **Automatic** makes the publishing PC the collecting PC. Change it with **Collects** / **Does not collect**. On the collecting PC, automatic deleting and automatic downloading can each be switched off.

> [!WARNING]
> Images deleted from the shared place cannot be brought back. Only the collecting PC deletes. Images downloaded to this PC are not deleted.

> [!NOTE]
> An inspection is about 2 MB (nama + kekka). 1,000 inspections a day at 30 % is about 600 MB a day per station, about 9 GB in 14 days. Hugging Face's free private storage is 100 GB for the whole organization (models included).

### MySQL {#mysql}

![Settings → MySQL](img/e-settings-mysql.jpg)

Sends the results to the central MySQL server (`AIKENSAresults.inspection_results`).

1. Enter the **Server**, **Port** (3306), **User ID** and **Password**. The password is stored encrypted for this PC's Windows user.
2. Enter the **Machine number (this PC)** (MySQL's machineNo column).
3. Set **Send to MySQL** to ON (or follow the station file).
4. Press **Save**.
5. Press **Test connection (read-only)** and check that "Connected · … : N rows" appears.
6. After the next inspection, check that it shows "connected · 0 unsent".

- When the server cannot be reached, the state is "**offline (kept on this PC)**". Inspection goes on. The results wait on this PC; the connection is tried about every 30 s, and once it is back all waiting rows are sent, oldest first. A restart does not lose them.
- "**error**" means that the server refused (login, table and so on). It is tried again with pauses of up to 5 minutes.
- One unsent row right after a result is normal. If "oldest unsent" stays at an old time, there is still no connection: read the error and test the connection.
- On test stations every row is sent with the part name (partName) "AIKENSA_TEST".

> [!IMPORTANT]
> Do not copy the login from the legacy `mysql/id.yaml`. The person in charge types the login on this screen.

### Model updates {#updates}

![Settings → Model updates](img/e-settings-updates.jpg)

Lets this PC take published AI models automatically. Update a model on one PC (the publishing PC) and [publish](#publish) it: the other PCs take it within about 30 minutes (a PC that is off: at its next start).

**Only the models change.** Part settings such as crop, mm/px, resolution, thresholds and tolerances stay as they are. Those move with a part package (.zip) or the [asset manager](#assets).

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
- When a new model does not have a class a part uses, that part goes on with its earlier model. If the model fits other parts on the same slot, only that part gets a slot of its own by itself and the others change to the new model. When the slot cannot be split, the new model is not used and the reason is shown.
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

**Box expansion for SAM (per part)**: the YOLO box is made larger on every side by "% of the box size + px" before it goes to SAM. The daily-check gauge comes with the program, so **Save on this PC** keeps a changed value for this PC only (**Back to the program's values** undoes it). Other PCs do not change. Any other part that uses SAM is saved in its part file. The same values are in the part page's **AI model settings**, and you can try them without saving in the **Detection viewer**.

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
- **Never possible, whatever the switches say**: PLC outputs; deleting results, pictures, parts or models; changing a calibration; the MySQL login and address; the address of the PLC; camera roles; importing part packages; quitting. Logins and server addresses are never part of an answer.
- **Numbers in the answers**: gauge measurements of the daily check are not counted as production (like the dashboard). The Results page shows both, so the agent also says how many it left out. A pitch that could not be measured is answered as "not measured", never as out of tolerance.
- Only programs on this PC can connect. The switches and Yes / No also work only on the screen of this PC.
- **Log**: everything agents asked for, also what was not done, is kept in `data\logs\assistant` with time, agent and old → new value (one file per month). If it cannot be logged, it is not done.

> [!WARNING]
> When an agent opens a page, values typed on the page before and not saved are lost.

You can also try commands by hand while AIKENSA runs. In PowerShell, pipe the inputs in as JSON:

```
backend\.venv\Scripts\python.exe -m aikensa mcp tools
'{"part": "TP1"}' | backend\.venv\Scripts\python.exe -m aikensa mcp call select_part -
```

### Lock {#lock}

Protects the engineering pages with a password. Until a password is set, everybody can open them as before.

![Settings → Lock](img/e-settings-lock.jpg)

1. **Set the password**: enter at least 4 characters, twice. The first password can only be set on the screen of the station PC itself. Every PC has its own password.
2. To lock, press the orange **Lock** at the top of the screen.
3. While locked, the left menu shows only **Engineering mode**. Press it and enter the password: all pages appear. When you open a locked page directly, it opens after you unlock.

![Unlocking with the password](img/e-unlock.jpg)

| While locked | What |
|---|---|
| Works | Dashboard, measuring in the daily check, part selection, inspection, results, image export, manual, quit |
| Locked | Setup, parts & recipes, inspection builder, models, detection viewer, data acquisition, calibration, I/O, settings, system. Also **Camera adjust** and **Edit recipe** (**Edit layout**) on the inspection page, the crop and frame of the daily check, and the model update button on the dashboard |

- Only the browser that was unlocked can use engineering. Other PCs and browsers stay locked.
- **Locks by itself** after 15 minutes (can be changed) without mouse or keyboard. Input that was not saved is lost. After a restart of AIKENSA everything is locked.
- After 5 wrong passwords you wait 30 seconds.
- Changing or removing the password needs the current one. A change locks every other browser.
- Agents (MCP) cannot test, save pictures or read settings either until somebody unlocks on this PC's screen.

> [!WARNING] Forgotten password
> Double-click `bat\reset-password.bat` in the AIKENSA folder of this PC and answer **y**. Only the password is removed (every other setting stays, no restart). Set a new one at once on Settings → Lock. Anybody who can open the AIKENSA folder in Windows can do this.

## Calibration {#calibration}

Calibration turns the camera images into one undistorted canvas. With two or more camera sets, choose the set at the top of the homography and merge tabs; a lens is calibrated once per camera. Do it in this order: **lens → homography → check**.

| Board | Size | Used for |
|---|---|---|
| Small ChArUco board | 24×16 squares, DICT_4X4_250, A3 | Lens calibration (per camera) |
| Template board | Depends on the number of cameras (next table) | Homography (on the jig) |

| Cameras in one set | Template board | Printed size (the pattern) |
|---|---|---|
| 1 | The A3 board of the lens calibration | 310×206 mm (squares of 12.9 mm) |
| 2 | A1 board, 30×20 squares, DICT_APRILTAG_36H10 | 840×560 mm (squares of 28 mm) |
| 3 | Long board, 44×16 squares, DICT_APRILTAG_36H10 | 1320×480 mm (squares of 30 mm) |
| 4 | Long board, 64×16 squares | 1920×480 mm |
| 5 | Long board, 83×16 squares | 2490×480 mm |
| 6 / 7 / 8 | Long board XL, 102 / 122 / 141×16 squares | 3060 / 3660 / 4230×480 mm |

Save the file to print with **PDF to print**, on the homography tab or in Settings → Cameras.

> [!NOTE] Having a board printed
> - Print at **100 % (true size)**, black on matt white, on a flat plate that does not bend. A long board is best one plate; if it has a joint, nothing may shift there.
> - Measure as many squares as you can in one go, along the long side (80 squares = about 2400 mm on the board for 5 cameras). The ruler button next to **Measured square** in Settings → Cameras works out the square from their number and the length. An error of 0.01 mm per square is about 0.8 mm over 2.5 m.
> - The board for 5 cameras also works for sets of 3 and 4. The one for 6 to 8 cameras is numbered differently and is a print of its own.
> - Print a replacement with squares of the same size. With another size, the crops and mm/px of the parts made so far no longer fit.

### 1. Lens (per camera)

![Lens calibration](img/e-calib-lens.jpg)

1. Choose the camera (cam1, cam2 …).
2. Hold the small board in front of the camera and press **Test board detection** to check that its corners are found.
3. Press **Add view**. Move and tilt the board between views (a view at the same place is refused).
4. Cover the centre, the edges and especially the **four corners**. Continue until the coverage grid has no red (empty) cell.
5. With 8 views or more (more is better), press **Calibrate**.
6. Check that the **reprojection error is below 1.0 px** (no "poor accuracy" badge) and press **Save**.
7. Do the same for the other cameras.

![Lens calibration coverage](img/e-calib-lens-quality.jpg)

After saving, a map shows which parts of the image are well calibrated. Aim for "85% well covered" or more and "The whole image is calibrated with enough views." Where it says data is missing, add views there and calibrate again.

Main reasons a view is refused:

| Message | Meaning |
|---|---|
| only N corners (need 12) | Too few corners (show the whole board) |
| corners lie on one line | Corners on a line (board tilted too far) |
| board has not moved since the last view | Same position as the previous view |

### 2. Homography (template)

![Homography](img/e-calib-homography.jpg)

1. Lay the template board flat, **at the height of the surface that is measured on the part** (put a plate under it if needed), with no creases and no lifted corners. A long board lies along the row of cameras.
2. Put the **red square (origin, column 1 / row 1)** at the top left, as in the placement guide. A board turned 180° swaps left and right in the merged image.
3. In each camera's live view, line the board's outer edge up with the yellow dashed outline. Neighbouring cameras must see some of the same columns.
4. Press **Test board detection** for each camera and check "Board orientation OK."
5. Without moving the board, press **Compute & save** for every camera of the set. Each camera needs at least 20 board corners.
6. Check that the state is OK and the reprojection error (RMS) is 1.5 px or less.
7. When all cameras are done, the page tells the **width the cameras see** and the smallest overlap of two neighbours. It must be more than the length of the part (about 3 m with 5 cameras). If it reports a gap, move the cameras and start again.

> [!WARNING] Height of the board and the part
> A part only 5 mm higher than the board was puts a pitch across the seam of two cameras off by 1 to 3 mm. Another mm/px does not cure that. For a part at another height, make the **scale** of the **manual adjustment** (below, "per part") smaller by the same amount for every camera, until the lines join at the seams.

### 3. Merged canvas & crop

![Merged canvas](img/e-calib-merge.jpg)

1. The live merged image of the set's cameras is shown. Dashed frames are each camera's area; the yellow frame is the crop check area.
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

- **Inputs** (IN0–): green = on; blue outline = the input that starts an inspection. The assigned functions are listed below.
- **Outputs** (OUT0–): only the outputs assigned on [Settings → PLC input](#plc) are written (none by default).
- **I/O events**: a live log of I/O events and inspection triggers. Press the PLC button and check that the input turns green and an event appears. An order that could not be carried out shows its reason.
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

There are five ways to add a part.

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
3. **AI models** (for a copy): **Own models** start with the source's models, and a model linked to this part later does not change the source. **Shared with the source** means a model update changes both parts.
4. Enter the part number, name, customer and vehicle, then press **Create draft**. The part file name is usually the part number.

A **draft** is not on Select part and cannot be inspected (the PLC button gives no verdict and no result is stored). Data acquisition, the detection viewer and the test below work. The part list marks it "[Draft]".

![The draft checklist](img/e-part-draft.jpg)

The **checklist** is at the top of the Basics tab. "Set" opens the screen for that setting.

| Item | What it checks |
|---|---|
| Part number & name | The part file has no error |
| Images (Data acquisition) | How many part-region images of this part were saved on Data acquisition with file names starting `OK_` / `NG_` |
| Part crop / Scale / Clip chain & specs | "Check it" while still as created (the source's values) |
| AI models | Every model linked and loadable (needed to publish) |
| Test | Runs the saved OK_ / NG_ images (newest first, up to 40) and compares the verdicts. RECHECK counts as NG. When the part file changes after a test, it asks to test again. |

5. When done, press **Publish**. Items not checked yet are listed. Once published, the part is on Select part and can be inspected.
6. To take back a publish, press **Undo** on the Variants card (it becomes a draft again).
7. **Remove draft** moves the part file and its pictures to `data/part_history/<part file>/deleted/` (put back by hand).

> [!NOTE] When Publish is refused
> The AI models are not ready, or the part file has an error. Link the models on Models → Import & link.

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

**Camera set used** (shown with two or more camera sets): the merged image this part is cut from. The choice is saved in the part file at once. Check the crop after changing it. If a part from another PC shows a red "This PC has no camera set …", make the set on [Settings → Cameras](#cameras) or choose another one.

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

**Scale (mm/px)**: kept per part, because each part sits at a different distance to the cameras. If measurements are off by a constant proportion, enter "AI measurement" and "Real length" in **Compute from a real measurement** to get the new value.

**Clip chain**: edit the number of clips, their types, the pitch nominals and the checks per clip.

- **+** adds a clip, **×** removes one. Removing a clip joins the two segments next to it (nominal = sum, tolerance = the larger). Yellow values must be checked.
- **Detected item (all clips)** chooses which class of the detection model this part's clips are. It changes every clip at once.
- To change a single clip, use the type dropdown on that clip.
- A copy of another part can still ask for that part's classes (e.g. CLIPWHITE): a red **Classes the model does not have** appears. Choose the **Detected item**, or press **Take … out of this part**, then save.
- **Take a kind out of the part**: for a kind the model does not have (e.g. no HOLE in the new model) or that is no longer looked at. Its clips leave the draft and the pitches around them become one (their sum). Rules that only look for that kind are switched off (shown in orange with their reasons). **This changes what is inspected**: check the yellow pitches and try the changes on an image before saving. Do it for each variant.
- Type the nominal (mm) in each segment cell. **Don't measure** takes that segment out of the pitch table.
- The **Markings** row: markings between clips and markings in a window (katabu). Click a marking to open its settings; **Add a marking** adds a new one.
  - **How it is found**: **Between clips** = a class the clip detector finds (e.g. MARKINGPINK), looked for between the clips you choose (end – C1, C2 – C3 …). **Own detector (window)** = like the katabu, its own model looks only in a window of the part image (move the window on **2. Area & windows**; link the model to its slot on the Models page).
  - **Check**: **There or not (no tolerance)** or **Distance (nominal ± tolerance)**. A distance is measured from the clip (end) on the left or on the right and shows as a column of the pitch table (not in TOTAL).
  - **Wrong colour (NG)**: that class in the marking's place = NG (e.g. MARKINGYELLOW where pink belongs → Wrong marking colour). Nothing found = the **NG reason when not found** (default: Marking not found).
  - On a part with RH / LH, a new marking goes into the other variants mirrored (place, window, side). Changes can also be saved for one variant.
  - On a part that checks clips and markings in one order (e.g. 828387YA1A), the purple markings belong to that order: click one to move it, change its colour or remove it (NG → Wrong clip colour / order, Wrong marking colour).
  - After **Try**, the markings found and the measured distances appear (green = OK, red = none / wrong colour).
- The rows below are the checks per clip (e.g. half-inserted). Click a check's name to open its settings: model, clips it looks at, NG reason and more.
- **Add check**: adds a new check per clip (cut out and classify). Choose the clips with the tick boxes in the table. From a check's settings you can add another one that looks only at the clips found OK, or judges the clips found NG again with another model. Without a model the check is saved switched off.
- **Measure clip heights**: cuts out the area around each clip and measures its height (mm) with a keypoint model. Every clip gets one more column in the pitch table (not in the total length).
- **Part ends** (only on parts with a model for the ends): choose whether the ends are found by **Keypoint** or **Segmentation**.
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

![Asset manager](img/e-parts-assets.jpg)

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

## Inspection builder {#layouts}

For inspecting **several parts with one press** in one merged image (for example three strips on one large jig). Which part lies where is saved as an **inspection layout**. It can hold the same part several times or different parts.

![Inspection builder](img/e-layouts.jpg)

1. Finish the [calibration](#calibration) and the settings of the parts (crop, models, tolerances) first. A layout uses the parts as they are.
2. Press **New** and enter a name.
3. Choose the **arrangement** (vertical, horizontal or grid). Under **Add positions**, choose the part and the number and press **Add**. At most 16 positions.
4. Drag the frames onto the parts in the merged image. Arrow keys move by 1 px, Shift + arrow keys by 10 px. Use **Rotation** for a part that lies at an angle.
5. **Run the test** inspects every position once, with the camera image of now or the saved image chosen above. Nothing is saved or counted.
6. Press **Save**, then **Use for inspection**. Workers can also choose the layout on the Select part screen.

**Copy** makes a new layout from the present one. Saving a layout that is in use changes it from the next inspection. A layout in use cannot be deleted.

**There are two arrangements**

| Setting | Meaning |
|---|---|
| Arrangement (on the merged image) | Where the parts really lie. Used when you add positions. **Re-arrange the positions** also moves the ones already placed, in the order P1, P2 … An empty distance is set automatically |
| Arrangement on the inspection screen | How the worker sees the positions. It does not change what is inspected. Vertical suits long strips; horizontal or grid suits short parts |

**For every position**

- **Camera set**: with two or more sets, the merged image it is cut from.
- **When nothing is found**: "NG" where a part must always lie, "Empty, not counted" where a part may be left out. When only some of a part is found, it is always NG.
- **Inspect this position**: when off, only this position is left out. The Inspection screen shows "Not inspected".
- **Name on the screen (optional)**: shown on the Inspection screen instead of P1, P2 …

**Name and display**

- **Name**: in Japanese, English and Indonesian.
- **Show results for**: empty = the setting of this PC ([Inspection screen](#display)).
- **Timer** and **Time for one press**: the Inspection screen shows the time left for one press.

**Results**

- Every part has its own verdict, count, images, result and MySQL row. The results are marked P1, P2 …
- The verdict of the whole press is NG if one part is NG, and RECHECK if there is no NG but a RECHECK.
- Bundling and packing count each part number over all its positions.
- Part sensors and a lamp for every position are possible ([Settings → PLC input](#plc)).

> [!NOTE] Other PCs
> Layouts are saved on this PC (`data\settings\<station>\layouts`). They are not in part packages or the asset manager. The positions depend on how the cameras are mounted, so make them on each PC.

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
3. If a class has another name than in the part, or is not wanted, correct it under **How the new model's classes are used**: for each class choose a name the part uses, or **Not used** (detection models only). **No new training is needed.** A copy of the model with these names is linked; the original stays. A class set to **Not used** is not detected.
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

1. The model slot `sam` and the step `refine` are already in the gauge that comes with the program. No part file has to be edited (a file with the same name in `data/parts` is not used).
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

For reference, a part of the gauge that comes with the program. It cannot be changed.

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

## Data acquisition {#acquisition}

Saves images only, without inspecting (no verdict, counters or MySQL). Use it to collect training images for a new part or model.

![Data acquisition](img/e-acquisition.jpg)

1. Choose **Image to save**: Part region (to retrain an existing part's model), [Inspection layout](#layouts) (one image per position), Merged, or Raw cameras.
2. For a part region choose the **Part**, for merged images the **Camera set**, for raw images the cameras to save. Use **PNG (lossless, recommended)**.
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

- All header badges are green (Server Connected, I/O Connected, cameras Running; with three or more cameras there is one badge such as "Cameras 4: Running").
- The bottom line of the dashboard shows "Cameras 2/2 running" (as many as the PC uses), "PLC connected", "MySQL unsent 0".
- The workers do the daily check.
- Check the amount of stored images on Settings → Image storage.

### Setup stops with "WinError 1114 … c10.dll"

Not a GPU or driver problem: PyTorch cannot start because the Microsoft Visual C++ runtime is too old.

1. Download https://aka.ms/vs/17/release/vc_redist.x64.exe and run it (administrator rights needed).
2. Restart Windows.
3. Run `bat\setup.bat` again. If it asks "Install the CPU-only build instead?", answer **N**.

### A camera drops out

- The red notice says what to do. It usually reconnects by itself. Replug the USB3 cable and wait about 10 s.
- Close other software that uses the camera (e.g. IC Capture). Check Windows USB power saving.
- If it keeps dropping, replace the cable or hub.
- After replacing a camera, assign the new serial on Settings → Cameras, then redo the lens calibration and the homography.

### The I/O (PLC) drops out

- The header shows "I/O: Disconnected", the dashboard "PLC not connected". It reconnects by itself (at least every 30 s).
- Check the LAN cable, the power of the PLC (or SiO unit) and the PC adapter's address and subnet, then **Test connection** and **Save and connect** on Settings → PLC input.

### The server does not answer

- The header shows "Server: Disconnected / Connecting".
- With autostart, the supervisor restarts the server within seconds.
- Read `data\logs\aikensa.log`, `fault.log` and `supervisor.log`. Check http://127.0.0.1:8000/api/health.
- When started from the icon, check that the console was not closed, and double-click the icon again.

### Results do not reach MySQL

- On Settings → MySQL, look at "n unsent" and "oldest unsent". Read the red error and press **Test connection**.
- Results wait on this PC and are sent in order when the server is back.

### Wrong verdicts

1. On the [Detection viewer](#detection), run the part on the live image and see which step gives NG.
2. Check the crop area and windows ([Area & windows](#parts-area)).
3. If the daily-check gauge length is off, check the calibration.
4. Try other confidence and image size values on the detection viewer ([Detection settings](#parts-detect)).
5. If needed, collect images with [Data acquisition](#acquisition) and retrain the model.

### Commands (PowerShell, in the repository folder)

| Command | What |
|---|---|
| `backend\.venv\Scripts\python.exe -m aikensa ml check` | Check PyTorch and the GPU |
| `backend\.venv\Scripts\python.exe -m aikensa parts check` | Check every part file |
| `backend\.venv\Scripts\python.exe -m aikensa models sam-download sam2_t` | Download a SAM 2 model and link it to the parts that use SAM (as Settings → SAM 2) |
| `backend\.venv\Scripts\python.exe -m aikensa mysql check` | Check MySQL (read-only) |
| `.\scripts\update.ps1 -DryRun` | Check for updates (changes nothing) |
