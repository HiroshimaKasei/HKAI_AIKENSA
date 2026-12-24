# AIKENSA Universal: plan

Branch `universal`, cut from `main` at `ae0a2f5` (2026-12-22), checked out in `AIKENSA_COMPLETE\AIKENSA_UNIVERSAL`.
`main` was merged in again at `c7438a6` and `8e24306` (2026-12-23). What came with it and how it works here:

- **Engineering password** (設定 → ロック): 検査ビルダー, カメラ, PLC入力 and calibration are behind it. Choosing a layout, inspecting
  with it, the pictures of its positions and the PPMS of each part are a worker's and go on while it is locked.
- **Matching the cameras** (設定 → 画質): one target per PC for all cameras; with more than two cameras choose which ones stand side
  by side, a camera set at once or single cameras, at most four.
- **Clip classes by name**: a layout names parts, never classes, so nothing changes in it.

## 1. Goal (user, 2026-12-22)

`main` was built for one kind of machine: 2 cameras and a SiO unit. The universal version is **one program** for any
inspection machine of the company:

- **1 to 8 cameras**, with the calibration and the merging in the program;
- **separate homography matrices for every camera configuration**;
- **training**: from images to a finished model, without leaving the program;
- **DIO to the PLC** over an industrial protocol, set on a screen, not in code;
- **several parts with one press** from one large merged picture, put together on a screen (§8).

## 2. What `main` already gives

Calibration, merging, data acquisition and the settings loop over the station's camera list. The number 2 was only in the
station templates, the texts and a few helpers. What was really fixed: every part uses **one** canvas, and the PLC is
**one** driver (SiO).

## 3. Camera sets (カメラ構成)

A **camera set** is a named list of cameras that are merged into one picture. Each set has its **own canvas and its own
homography matrix per camera**, stored in its own file (`data/calibration/<station>/homography/<set>.yaml`). A camera may be
in several sets; its lens calibration is measured once and shared.

| Machine | Camera sets |
|---|---|
| `main` today | `default` = cam1 + cam2 |
| 8 cameras along one long part | `default` = cam1 … cam8 |
| 2 stations with 4 cameras each | `left` = cam1 … cam4, `right` = cam5 … cam8 |
| 8 separate views | `top` = cam1, `side` = cam2, … |

- `default` always exists (all cameras unless it is given its own list), so every part file of `main` works unchanged.
- A part names its set in `image.calibration_profile` (領域・ウィンドウ → 使うカメラ構成).
- Number of cameras, names, sets and boards: 設定 → カメラ → カメラの台数とカメラ構成 (`GET/PUT /api/this-pc/cameras`, saved in the
  PC's station file, restart). Settings and calibration of a camera that is no longer used are kept.
- The 日常点検 gauge measures the main set only. **A check for the other sets is missing.**

### 3.1 Template boards for 1 to 8 cameras (`config/calibration_boards.yaml`)

Every camera of a set must see the template board at one board position, so a longer row needs a longer board. The board, its
canvas and the measured size of a square belong to the **camera set** (設定 → カメラ → テンプレートボード):

| Cameras in the set | Board (key) | Printed pattern | Canvas | mm per canvas px |
|---|---|---|---|---|
| 1 | the A3 board of the lens (`a3`), 24×16, DICT_4X4_250 | 310×206 mm, squares 12.9 mm | 4000×2700 | 0.163 |
| 2 (1–2) | A1 (`a1`), 30×20, APRILTAG_36H10 | 840×560 mm, squares about 28 mm (measure!) | 6751×3638, as in the legacy apps | 0.163 |
| 3 / 4 / 5 | long board (`row5`), 44 / 64 / 83×16 | 1320 / 1920 / 2490×480 mm, squares 30 mm | 9662 / 12532 / 15402×2362 | 0.203 |
| 6 / 7 / 8 | long board XL (`row8`), 102 / 122 / 141×16 | 3060 / 3660 / 4230×480 mm, squares 30 mm | up to 24012×2362 | 0.203 |

- `row5` with its canvas is the template of the company's 5-camera machine (`aikensa_fcam`), taken over exactly: with the matrices
  of that machine our calibration gives the same ones within 0.02–0.14 px. Its lens calibrations (1–6 views) are too weak to take
  over: calibrate the machine again.
- **A row grows without moving anything.** Fewer cameras use the left part of the same board and canvas; every camera more adds
  2870 px on the right. Crops stay valid from 3 to 8 cameras. `row8` is a print of its own (the marker numbers depend on the
  length of the board), so its homographies are made again; the crops are not touched.
- A homography is only valid for the canvas *and* the board it was made with (`CanvasSpec.same_place`, `BoardSpec.same_layout`). A
  stored one is never worked out again from the corner numbers of another board. With the wrong board on the jig the message says so.
- Print: PDF in true size (**印刷用 PDF**, `aikensa calib board out.pdf --key row5 --cameras 4`). The measured square is entered
  per set; it only changes mm per px. A replacement must have squares of the same size, else crops and mm/px of the parts move.
- A camera set can also keep a board set by hand in the station file (e.g. 2×2 cameras over one A1 board): it is shown as it is.
- Full merge on this PC: 0.07 s for 2 cameras, 0.12 s for 5, 0.2 s for 8 in a row (a picture of 162 MB, maps 123 MB).
- **2.5 m with five cameras** (checked 2026-12-24 with the matrices of the 5-camera machine): they see 3027 mm without a gap, 0.22 mm per
  camera px, overlaps 22 / 91 / 94 / 108 mm (the first one is tight: aim for two squares, 60 mm, when mounting). Each camera sees
  143 (ends) to 272 corners of the 83×16 board; 20 are needed. Rendered pictures: still found and right with a blur of 4 px (sigma), noise of
  50 grey levels, white at only 50 of 255, a mirrored lamp 500 px wide, 30° of tilt, or the camera 4 times as far away; not found when
  blurred by 8 px or with white at 35. A length of 2.5 m came out within 0.01 mm (lens calibrated too), so what counts in practice:
  - **the height of the board**: a part 5 mm higher than the board puts a pitch across a seam off by 1.3–2.6 mm (cameras 2.4–1.1 m
    above it), and 2.5 m by 0.5–0.8 mm. Lay the board at the height of the part, or use the scale of 手動補正 per part;
  - **the size of the print**: 0.01 mm per square is 0.8 mm over 2.5 m, so it is measured over many squares (ruler button on 設定 → カメラ).
  The calibration page tells the width the cameras of a set see, the smallest overlap, and a gap (`coverage` in `/api/calibration`).
- `a3` as a template and the canvases for 6–8 cameras are our design. **Nothing longer than two cameras has been tried on real
  cameras**, only on simulated ones (0.09–0.10 px).

### 3.2 The number of cameras is locked

User, 2026-12-24: "once a machine is chosen to use a certain number of camera, I want that machine to be locked. If I want to change
them, I need to unlock it from the settings … say that once it is changed, the previous part might not work properly. (please make
sure that it can still work though)".

- A new PC is open until a number is chosen (`cameras_decided: false` in its station file, first item of セットアップ → カメラ). From
  then on the server refuses every change of the number, the sets or the kind of machine (409) until 設定 → カメラ →
  **変更する (ロックを解除)**: a question with the warning, open for 15 minutes or until it is saved (`runtime/camera_lock.py`, only in
  memory). This is not the engineering password; that one comes on top.
- **Before saving**, `POST /api/this-pc/cameras/check` tells per part, layout and gauge what will not work and why, how many stay as
  they are, and which homographies are needed (`runtime/camera_change.py`).
- **More cameras never touch the parts made so far**: a set used by parts keeps its canvas (another one is refused, 422). If its board
  is too short, the screen keeps the set and adds a new one with all cameras (`frontend/src/cameraLayoutDraft.ts`).
- **Fewer cameras**: a part whose crop needs a missing (or not calibrated) camera is **refused** with reason `cameras`, on the
  screen and for the PLC (ready off), instead of being judged with a black part in its picture. More than 1 % of the crop
  (`homography.max_unseen`) counts; a border no camera ever saw does not. What a camera taken out of a set saw is kept
  (`taken_out` in the homography file), so the part stays refused after the other cameras are calibrated again.
- **Going back**: the last 5 configurations are kept (`data/settings/<station>/camera_layouts.yaml`, `runtime/camera_history.py`) and
  can be put back exactly; calibrations are kept by set name and camera, so parts work again at once.

**Known limits.** The crops of a part package are canvas px: a part from a 2-camera machine does not fit a set on the long board
(another canvas and scale): set its crop and mm/px again after the import. Rows only: no board is offered for cameras in a grid.

## 4. DIO protocols

The I/O driver interface stays (`hardware/io/base.py`). The PC is always the side that connects. Protocol, address, ranges
and functions are set on 設定 → PLC入力 and saved on the PC (`data/settings/<station>/dio.yaml`).

| Protocol | PLC | State |
|---|---|---|
| SiO (ASCII over TCP) | the present I/O unit | in `main` |
| **Modbus TCP** | most PLCs and remote I/O | done, tested with a fake PLC |
| **SLMP** (MC protocol 3E, binary) | Mitsubishi iQ-R, iQ-F, Q, L | done, tested with a fake PLC |
| EtherNet/IP | Omron, Keyence, Rockwell | U4 |
| PROFINET | Siemens | U4, needs hardware |

**PROFINET** is a real-time fieldbus: a normal Windows network card and a Python program cannot be a PROFINET device. It
needs a PROFINET interface card in the PC, or a PROFINET ↔ Modbus TCP gateway, which already works with the Modbus driver.
A Siemens PLC can also speak Modbus TCP itself. So the PLC model decides whether PROFINET is needed at all.

Safety rules:

- An output is written only when a bit was chosen for it. With no output chosen the program never writes to the PLC.
- The **whole** output range (first address + number of bits) belongs to AIKENSA: the PLC program must not use it.
- After every connection the outputs are written once, so an old OK from before a restart does not stay in the PLC.
- SLMP allows only internal devices (M, L, B, D, W). X / Y are refused: their numbers are octal on iQ-F and hexadecimal on
  iQ-R / Q / L, and a wrong Y would switch a real output. The ladder copies M to Y.
- 接続テスト reads the inputs once and never writes.
- At the stop of AIKENSA, and before another connection is used, all outputs are switched off.
- An input that is already on when the connection is made is not a press.

### 4.1 Functions of the inputs and outputs (`domain/dio.py`, `runtime/dio.py`)

User, 2026-12-22: "the dio should have option to control multiple function like changing the ok ng, do inspection,
change other". Every bit gets a function; the same functions for every protocol.

| Inputs (PLC → AIKENSA) | |
|---|---|
| Inspection | start; allowed (interlock: only while on, no connection = not allowed); result has been read (clears the result outputs) |
| Counts | OK ±1, NG ±1, one NG → OK, one OK → NG, reset the lot (held ≥ 500 ms) |
| Part | one input = one part; part code (bits + take over); next / previous |
| Other | confirm 拘束 / 梱包; save a picture for training |

| Outputs (AIKENSA → PLC) | |
|---|---|
| Result | OK, NG (RECHECK too), RECHECK, done, error (no result); until the next inspection or as a pulse |
| State | ready, busy, prompt waits, camera fault, heartbeat, code of the selected part, "an input could not be carried out" |

- **Counts only.** NG → OK corrects the counters like the buttons on 検査. A saved result, its picture, its MySQL row and
  the verdict are never changed: a PLC signal must not turn a measured NG into an OK.
- **Never the wrong part.** If the PLC asks for a part that cannot be selected, inspections are refused until a part is
  selected again.
- Not for safety: these signals are not an emergency stop.

## 5. Training

Planned as one workflow in the program:

1. **Collect**: データ収集 and the saved inspection images (exists).
2. **Label**: boxes, polygons, keypoints and classes on a screen; a present model proposes labels, a person corrects them.
3. **Dataset**: versions with a fixed split into training and validation. Pictures of the same part piece stay on one
   side, else the result looks better than it is.
4. **Train**: in a process of its own, never while an inspection runs; progress, stop, continue.
5. **Compare** with the model in use on the same validation pictures, then register it for the part (exists:
   モデル管理 → 取り込み, 公開).

Rules: models see RGB (AGENTS.md rule 4); training never replaces a model in use by itself.

## 6. Phases

| Phase | Content | State |
|---|---|---|
| U0 | Branch, own environment, this plan | done |
| U1 | 1–8 cameras, camera sets with their own homography, settings screen | done on simulated cameras |
| U1b | Rows of 3–8 cameras: long boards, canvas per set, lock on the number of cameras (§3.1, §3.2) | done on simulated cameras |
| U2 | Modbus TCP and SLMP, functions of the inputs / outputs, settings screen | done with fake PLCs |
| U2b | 検査ビルダー: several parts with one press (§8) | done on simulated cameras with real strip pictures |
| U3 | Training (§5) | **open, not started** |
| U4 | EtherNet/IP; PROFINET if a machine needs it | open |

## 7. Open questions for the user

1. Which PLC (maker and model) will the first universal machine have?
2. Which cameras? `camera_requirements` accepts only DFK 33UX178. Eight of them at 3072×2048 need several USB3 controllers;
   GigE cameras would be easier to cable.
3. Which kinds of model are trained first: detection (clips), classification (半入れ), segmentation or keypoints?
4. Is training done on each station PC or on one office PC with a larger GPU?

## 8. Inspection layouts (検査ビルダー)

User, 2026-12-22: "it need to have an inspection builder, it can have multiple parts inspected in a row (for example from
one big homography camera), we can add multiple parts", with the 9号機 program as the reference, and "layout should be
able to be changed (it can be grid, or horizontal or vertical)".

**What the reference does** (repository `stefanoKS/aikensa_fcam`, branch `aikensa9go`; read only, nothing copied): five cameras on one canvas of about
14 700 px; one press cuts five fixed windows P1–P5 of the *same* part; an empty window is not counted; every part found
gets its own verdict, count, row and picture; one photoelectric sensor and one lamp per position. Part, number of
positions, crop places and I/O bits are fixed in its code.

**Here** the same is data. An **inspection layout** (検査レイアウト) is a list of **positions** P1 … P16
(`domain/layout.py`; files `data/settings/<station>/layouts/L<n>.yaml`, `runtime/layouts.py`):

| Field | Meaning |
|---|---|
| `part` | recipe id; the same part several times or different parts |
| `camera_set` | the merged picture it is cut from |
| `x`, `y`, `rotation` | where its crop lies; size, models, tolerances stay in the part file |
| `empty` | nothing found: `ng` (a part must lie here) or `skip` (not counted) |
| `enabled`, `label` | switched off for now; a name instead of "P1" |

For the layout: name (ja / en / id), `arrangement` on the 検査 screen (`vertical`, `horizontal`, `grid` with `columns`),
result time, timer. Placing on the canvas in a column, a row or a grid is done by the builder when parts are added or
re-arranged (`frontend/src/layoutGeometry.ts`); only the resulting `x` / `y` are saved.

**A press.** The selection is a recipe id or `layout:<id>`. All cameras are asked for a frame at once, all positions are
inspected, then stored together: one row, one count, one nama / kekka pair and one MySQL row per part, with the same
time and `press` (columns `layout`, `position`, `press` of the local DB; the MySQL row is unchanged). The verdict of the
press is NG > RECHECK > OK > EMPTY. A position is empty when its sensor says so (it is not inspected then) or when nothing
at all is found and `empty` is `skip`; if only a part of it is found it is always NG. Counts, PPMS, 拘束 and 梱包 are per
part number, not per position.

**PLC.** Sensor per position (`position_present`), outputs per position (`position_ok`, `position_ng`, `position_wait`,
`position_signal`), a layout as the target of `part_select` or of a part code. With different part numbers in a layout a
count input must name its part.

**Speed** (this PC, 3 positions of real strips, 4 simulated cameras): 3.2–5.5 s for a press, of which up to 2 s is the wait
for the 0.5 fps simulated cameras and 1.4–3.8 s the AI. Before, 13–18 s: the cameras were read one after another, the
calibration file was parsed again for every merge, and the live pictures ran during the inspection.

**Not there yet:** layouts in part packages / アセット管理 (positions depend on how the cameras are mounted), agents
selecting a layout, 日常点検 of a camera set other than the main one.

## 9. Relation to the other branches

`main` = the line machines, `agc` = the AGC machine, `universal` = this one. Fixes of the platform come in by merging
`main` into `universal`. Whether `universal` replaces `main` one day is the user's decision.

Work is always merged and pushed to the branch, not to `main` (user, 2026-12-22; AGENTS.md §5 rule 12).
