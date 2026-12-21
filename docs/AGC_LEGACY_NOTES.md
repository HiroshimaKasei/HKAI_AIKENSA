# The legacy AGC app (`..\AIKENSA_AGC`): how it works

Read on 2026-12-21 for the `agc` branch. The legacy folder is a read-only reference (PyQt5, ~6 400 lines). Never copy
credentials from its `mysql/id.yaml`. Code here: `backend/src/aikensa/agc/` (map in AGENTS.md "AGC branch").

## 1. The machine

- One IC4 camera (DFK 33UX178, serial 37420968 in `cameraconfig/ic4_camera.yaml`), 3072 × 2048, 25 fps, exposure
  25 ms, gain 20 dB, WB 6500 K, saturation 150, every auto off. No homography in the inspection: every crop is a
  quadrilateral in **raw camera pixels** (`cameraconfig/part_pos.yaml`). The calibration screen (ChArUco, homography
  template) exists but its matrices are not used by the inspection. `camera_angle = 180.65` is unused.
- A second, plain USB camera ("tape camera", OpenCV DirectShow index 0, 1280 × 720) is only shown live (`TapeFrame`);
  nothing inspects it.
- A tray holds **5 parts** (positions 1..5, top to bottom in the image). Four part types (AGC window seals):

  | PLC part number | legacy widget / `partName` | part | label on the screen |
  |---|---|---|---|
  | 1 | 5 | J59JRH | AGC J59J RH |
  | 2 | 6 | J59JLH | AGC J59J LH |
  | 3 | 7 | J30RH | AG 910930 RH |
  | 4 | 8 | J30LH | AG 910931 LH |

## 2. PLC protocol (Modbus TCP, AIKENSA is the server)

`thread/modbus_thread.py`: a pymodbus TCP server on `192.168.3.11:502` (hard-coded), 1000 holding registers. The PLC
(client) writes and reads them. Map: `modbus/holding_register_map.yaml` → here `config/agc/registers.yaml` (same
addresses: the PLC's numbers; pymodbus' internal +1 cancels out).

PLC → AIKENSA: part number (50), lot ASCII (52–59, 2 chars per word, low byte first, NUL ends), lot front/back (60/61),
serial front/back (62/63), IV4 sensor OK/NG words (85/86), instruction (100). Also written but unused: part ASCII
(0–19), IV4 kensa number (20), drying temperature / limits / time (21–24), 70–72, IV4 details (80–84).

- lot = `ascii + f"{back:05d}{front:05d}"`, e.g. `ISSKG,0000033937`; serial = `f"{back:05d}{front:05d}"`.
- An all-zero lot / serial keeps the last valid one (the PLC clears them between trays).
- Part number 0 keeps the last valid part; 1..4 select; anything else → no part page (widget 0).

AIKENSA → PLC: serial echo (126/127: the **raw current** serial words), set part-exist / OK / NG (134–136), pallet
error (137), tape part-exist / OK / NG (154–156), state (164). Position words: position 1 = bit 0
(`list_to_16bit_int(reversed(list))`).

Instruction (100), handled in the camera loop, once per change (`InstructionCode_prev`):

| code | action | state written |
|---|---|---|
| 0 | every loop: state 0; on the change to 0: all result words 0, serial echoed | 0 |
| 1 | SET inspection → set words + pallet error | 1 |
| 2 | TAPE inspection (or the IV4 words for an "IV4" lot) → tape words (+ pallet error when `emit_pallet_error_for_tape`), counts stored | 2 |
| 3 | re-inspection (tape models, `reinspection` settings, not counted) | 2 |
| 5 | `shutdown /s /t 1`: the PC turns off | – |

Order: inspection → images to the screen → 150 ms pause → result words → state word → 150 ms pause.
An instruction while no part is selected is not handled until a part is (no widget config → nothing runs).
**IV4 lot**: lot words 1–2 = 22089, 52 (`"IV4"`): TAPE copies registers 85/86 into 155/156 (154 untouched), no counts.

## 3. One inspection (`thread/inspection_thread.py`, `parts_config/AGC/JXX_KENSA.py`)

Per position: warp the quad to **1771 × 121**, then `process_and_emit_parts` resizes it to **1701 × 109** and *replaces*
the crop: every check runs on the 1701 × 109 strip. So `crop_height: 128 / 124` (≥ 109) never cuts anything.

1. Part there? `WS_ALL_DETECTION.pt` (classify, classes `0 ari`, `1 nashi`) on the strip resized to 512 × 512
   (`imgsz` 512 for tape, the model default for set). Class 1 → 製品未検出: neither OK nor NG, bit in part-exist.
2. `JXX_Check(strip, …)`: optional vertical band + side trims; left / right end tiles (256 px) through a **pose**
   model (`max_det=2`, conf `yolo_conf`, `imgsz` 384); per class the best detection (mean keypoint confidence ≥
   `yolo_conf`), its mean keypoint x; Δx = x(class 1) − x(class 0) must lie in `dx_range_left/right`; a class not
   found = NG. Optional centre: tiles of 128 px between the end tiles, each classified, all must be class 0.
3. Tray markers: two 512 × 512 crops through `ARUCO/aruco.pt` (classify, 8 classes). `skip_expected_id_check` is true
   on every part, so the pallet error is always 0 (the crops are only shown).

Counts (TAPE only, `persist_counts`): OK positions / NG positions of the tray into SQLite
`inspection_results(partName, lotNumber, serialNumber, ok_add, ng_add, timestamp, kensainName)`, unique per
(part, lot, serial): the same serial again **replaces** its row. Then the same row to MySQL
`aikensa_agc.inspection_results` (`ON DUPLICATE KEY UPDATE`, schema in `mysql/init_inspection_results.sql`; the app
creates the database / table at start).

Screen counters: lot (current) = SUM over (part, lot); today = SUM over (part, today); 本日合計 = today over all 4 parts;
時間当たり = today's OK + NG ÷ elapsed time, where a gap > 30 min counts as 5 min between two lots, 3 min within a lot.
+1 / −1 / +10 / −10 and リセット only change in-memory offsets (lost on restart, reset with a new lot / day).

Images: `inspection_results/<part>/<YYYYMMDD>/<set|tape|reinspection>/<OK|NG>/{nama,kekka}/<ts>_part<i>_lot-…_serial-….jpg`
(absent positions not saved).

## 4. Screen (`qtui/AGC_LINE.ui`, one page, opened directly at start)

5 position strips (live, then the annotated result) with a status each (製品未検出 / セット OK / セット NG / テープ OK /
テープ NG), tray marker crops left / right, the tape camera, 品番, LOT No., SERIAL No., 現在 OK / NG (lot), 本日 OK / NG,
時間当たり, 本日合計, PLC CONNECTED / NOT CONNECTED, 検査員 number, +/− buttons, リセット, 検査 / テープ検査 buttons (manual
inspection), 日常点検 radio + part combo (manual part: combo 1..4 → part numbers **4, 3, 2, 1**), debug radio + ON/OFF
combo, and five radio buttons SET_L, SET_R, TAPE_L, TAPE_C, TAPE_R ("debug bypass").

## 5. Models (`models/`, 2.2 GB incl. training runs)

`WS_ALL_DETECTION.pt` (part exist), `ARUCO/aruco.pt` (tray markers), per part `SET/…_SET_LEFT|RIGHT.pt` and
`TAPE/…_TAPE_LEFT|RIGHT.pt` (pose, 1 keypoint, classes `WS` / `MARKER`, order differs per model: the Δx ranges were
tuned on the class ids) and `TAPE/…_TAPE_CENTER_DETECTION.pt`. `*_old*`, `*_NG`, `*_NEW`, `*_stable`, `models/models/`
(training runs) and `LH_new` / `RH_New` are not loaded by the app. Several checkpoints need **albumentations**
installed to unpickle (added to the `ml` extra on this branch).

## 6. Bugs and oddities found (decide before changing behaviour)

1. **Production runs with checks bypassed.** `defaults:` in `widget_inspection_config.yaml`: `debug_bypass_set_right`,
   `debug_bypass_tape_center`, `debug_bypass_tape_right` are **true**: those checks are forced OK on every part. Only
   SET-left and TAPE-left really decide. Imported here as `enabled: false` (reported "off", never "OK").
2. **The centre models are detection models** (`TAPE_CENTER_DETECTION.pt`: `detect`, class `item`), but the centre check
   classifies: `probs` is None → no class → every tile NG. Probably why the centre was bypassed. Here the centre check
   refuses a non-classifier with an error.
3. `kensainName` is always empty in the DB: the save reads `self.kensainName`, which is never set (the screen's
   number goes to `inspection_config.kensainNumber`).
4. A full bypass of a phase (all its checks forced OK) also turns "no part" into OK. Never the case with the
   production defaults. Here an absent part stays absent.
5. The global debug mode (`comboSelection_ONOFF`) makes every result OK (also written to the PLC). Not ported (rule 6).
6. Counter adjustments / リセット are in memory only (lost on restart). Here they are stored.
7. `skip_expected_id_check: tue` (J30LH) is a string, truthy: same as true.
8. Instruction 5 shuts the PC down with no question; here only when the station allows it.
9. The MySQL password sits in plain text in `mysql/id.yaml`. Here: Settings → MySQL (DPAPI), as on the main platform.
10. If the camera gives no frame, the loop `continue`s before handling the instruction: the PLC waits. Here: no
    result is written and `agc.error` is reported once.
