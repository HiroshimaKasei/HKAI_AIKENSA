# AGC machine on AIKENSA Complete (branch `agc`)

Started 2026-12-21. The AGC machine (tray of 5 AGC window seals, PLC over Modbus TCP) gets the same treatment as
7号機 / 2・3号機: the legacy PyQt5 app (`..\AIKENSA_AGC`, notes: [AGC_LEGACY_NOTES.md](AGC_LEGACY_NOTES.md)) is
replaced by the AIKENSA Complete platform (same web UI, menus, settings, models, results, MySQL outbox, assistant).

**Why a branch:** the AGC is a special machine (Modbus server, tray of 5 positions, PLC-driven part selection,
set / tape / re-inspection phases). The user decided not to merge it into `main`: the branch `agc` (worktree
`..\AIKENSA_AGC_COMPLETE`) keeps everything of the platform and adds the AGC cycle. Merging `main` into `agc` from time
to time keeps the platform parts current; AGC code lives in its own package so those merges rarely conflict.

**Git rule (user, 2026-12-22):** always commit, merge and push to the branch `agc`, never to `main` (AGENTS.md §5 rule 12).

## How the AGC maps onto the platform

| Legacy | Here |
|---|---|
| Modbus server thread (pymodbus, 192.168.3.11:502) | `agc/modbus.py`: `RegisterBank` + `ModbusServer`; address per PC (Settings → PLC) |
| `holding_register_map.yaml` | `config/agc/registers.yaml` → `agc/registers.py` (decode words, encode position bits) |
| `part_pos.yaml` + `widget_inspection_config.yaml` | one AGC part file per part `data/agc/parts/<id>.yaml` (`agc/parts.py`) |
| `JXX_KENSA.py` | `agc/check.py` on the platform's inference backend (`FakeBackend` in tests) |
| crops, part-exist, tray markers | `agc/tray.py` |
| SQLite `inspection_results` + MySQL `aikensa_agc` | `agc/store.py`: `agc_counts` (same rows) + `agc_runs` + `agc_adjustments` + `agc_outbox` |
| the camera loop + `InstructionCode` | `agc/controller.py` (`AgcController`, one worker thread) |
| debug bypass radio buttons | `enabled: false` per check in the part file (engineering), shown as "off" |
| models in `models/` | model registry aliases `AGC/exist`, `AGC/tray`, `AGC<part>/<set|tape>_<left|right|center>@current` |
| `AGC_LINE.ui` | the 検査 page of this branch (AGC layout: 5 strips, statuses, counters, PLC state) |

## Phases

**A. Core (done 2026-12-21, tested without hardware: `tests/test_agc.py`)**
register codec, Modbus server (real pymodbus client in the test), the check port, trays, store (counts, adjustments,
時間当たり, legacy DB import), the controller (instruction edges, IV4, waits for a part, failures write nothing,
shutdown only when allowed, manual part, screen inspections), `aikensa agc import-legacy` (dry run / `--apply`,
`--results`). Smoke run with the 22 real checkpoints on the GPU (synthetic frame): ~150–180 ms per tray phase.

**B. Station wiring + 検査 + 設定 → AGC (done 2026-12-21, `tests/test_agc_api.py`; tried in the browser on `agcdev`
with the 22 real models: PLC words through the virtual PLC, a real Modbus client read the answers)**
- the station file's `agc:` section (camera, tape camera, plc_host / plc_port, allow_shutdown, pause_ms, MySQL database /
  table, virtual_plc for development) instead of an I/O driver; every value but virtual_plc can be changed per PC on
  設定 → AGC (`data/settings/<station>/agc.yaml`), applied at once (a new address restarts the server, refused while
  a tray is inspected). The AGC tab replaces PLC入力 on an AGC station; MySQL login / on-off stay on 設定 → MySQL
  and drive the AGC sender (its 接続テスト checks the AGC table);
- 検査 on an AGC station = the AGC screen (5 positions live / result, status per position, lot / serial, PLC
  instruction and connection, lot / today counts, 時間当たり, 本日合計, +/−, リセット, 社員番号, 検査 / テープ検査,
  manual part for 日常点検, tape camera). Manual sections for workers and engineers (ja / en / id; since 2026-12-23 see C2);
- a part change loads and runs the part's models once in the background (the first tray is not slowed down by model
  loading: ~20 s cold when the tray comes right after the part).

What was planned for B (kept for reference):
- station template `config/station_templates/agc.yaml`: cam1 = IC4 (inspection), cam2 = OpenCV USB (tape camera, view
  only), I/O driver `modbus_server` (host / port per PC), `agc:` section (allow shutdown on instruction 5, pause_ms);
- `StationRuntime`: when the station is an AGC station, start the register bank + Modbus server + `AgcController`
  instead of the button-trigger production cycle; model handles from the registry, GPU priority, image retention;
- MySQL: an AGC sender for `agc_outbox` (`INSERT … ON DUPLICATE KEY UPDATE` into `aikensa_agc.inspection_results`,
  login from Settings → MySQL); the existing legacy-row sender stays off on AGC stations;
- API: `/api/agc/status`, `/api/agc/strips/{i}.jpg` (live / last result), `/api/agc/inspect` (screen buttons),
  `/api/agc/counters` (+/−, リセット), `/api/agc/manual-part`, `/api/agc/registers` (I/O page), websocket events.

**C. Screens (done 2026-12-21; tried in the browser on `agcdev`; tests in `tests/test_agc_api.py`)**
- 検査: the tray marker crops under the positions (live / of the result);
- 品番選択: only shows the part the PLC chose; **no manual choice anywhere** (decided 2026-12-21: the part is
  chosen automatically by the PLC; the controller has no manual part, the route is gone);
- 日常点検: **none on the AGC line** (decided 2026-12-21): no page, no menu entry, /daily-check goes to 検査, the
  daily rule card is hidden on 設定 → 検査画面;
- I/O page: the PLC words decoded, every register, AIKENSA's answers as position bits, the DIO, a virtual PLC by
  fields (part number, lot, serial, IV4, instruction) on stations with `agc.virtual_plc`;
- 検査結果: `agc_runs` with filters (days, part, phase, PLC / screen, result, text), a tray's positions with their
  saved result / raw pictures (paths stored per run), CSV;
- 品番・レシピ管理: the AGC part editor (positions and tray markers dragged on a fresh camera picture, checks per
  phase, names, PLC number, marker check; テスト on a fresh frame without saving; save with a backup in
  data/agc/part_history/<id>/, 履歴 → back to a version); the selected part follows a saved file at the next tray;
- manual sections for the inspection, the I/O and the part pages (ja / en / id; since 2026-12-23 see C2).

**C2. Kept level with main** (2026-12-23; `main` 8e24306 merged into `agc`)
- engineering password (設定 → ロック): the PLC cycle does not go through the API and goes on while locked; 検査,
  検査結果, the counters and the status are on the worker list (`api/lock_gate.py`), the AGC / DIO settings, part files,
  registers and the virtual PLC are not (`test_locked_engineering_leaves_the_line_running`);
- **classes by name** (main did it for clips): a part file names the two classes of each keypoint model, Δx = x(second) -
  x(first), and the class "no part". Needed: the legacy J59J tape-right models have (MARKER, WS), all others (WS,
  MARKER). Files with ids are rewritten once, with the names of the models linked when they were written
  (`agc/class_names.py`, the file with ids is kept). A model without a named class or of another kind is refused:
  every position NG, the reason on the screen and in セットアップ. The same when the names cannot be told (the model
  linked at that time is gone): never guessed. Tray markers go by the number in their class name (`m_2`);
- **one bad file in `data/agc/parts` stops only its own part** (before: the PLC got no answer for any part): a file
  that is no part, a copy with the id of another, two files with one PLC number. The PLC gets every position NG for it,
  the reason is on the screen, in the results and in セットアップ (`AgcParts.read`);
- `agc import-legacy --apply` a second time keeps the models that are linked by now (`--overwrite` replaces them);
- the dashboard counts the AGC's trays (before: always 0): one position = one inspection, tape checks only, the last
  check of a serial; NG reasons per end; PLC, lot and serial instead of the 2-camera line's part bar;
- not on an AGC station any more: 日常点検 on the dashboard, the 100 mm gauge and its SAM 2 download, 検出ビューア,
  キャリブレーション, 設定 → 検査画面 / 画像の共有 / モデル更新 / SAM 2 / アシスタント / エージェント, モデル管理 except the
  list of models. They read the 2-camera line's part files and inspections;
- a problem of the tape camera alone says so (orange, "trays are still inspected"); 終了 and another kind of machine are
  refused while a tray is inspected, and at the end the running tray is finished before the cameras stop; an
  inspection from the screen that fails no longer says that the PLC got NG, and counts only when the PLC has sent a lot
  and a serial; an IV4 lot shows the sensor's result per position; the lot counts are reset after a question;
- the MySQL login is tried at the start and after a change, also when no row waits (before: "connected" without ever
  having connected; a wrong login showed only after the first tray);
- the manual: the AGC machine has its own worker manual (`help/worker.agc.<lang>.md`), its parts of the engineer manual
  (`<!-- agc -->` … `<!-- end -->`), its own pictures and PDFs (`frontend/public/manual/agc/`), made from drawn trays
  that the real models check (`scripts/agc_manual_scene.py`, `scripts/manual-shots-agc.mjs`); the PDFs have white
  page margins (`help/manual.css`; those of the 2-camera line are still main's, with dark margins).

**Open, each a piece of work of its own:** replacing an AGC model on the screen (now: `aikensa models add <file.pt> --alias
AGCJ59JRH/tape_left@current`), released models and part files for AGC machines, sharing AGC pictures for training,
あい-ちゃん / agent commands that know trays.

**D. On the machine** (prepared 2026-12-21; not run on real hardware yet). Checklist for the client PC:
0. Install (README.md / engineer manual #setup): close the legacy app and its autostart first (same camera and
   port 502), `git clone -b agc …`, `bat\setup.bat`, the shortcut. The first start makes an AGC station (the
   `agc` template says `default: true`). Import once: `aikensa agc import-legacy <legacy folder>` (dry run), then
   `--apply` (`--results` keeps the counters). セットアップ on an AGC station: この PC → install → cameras → PLC →
   AGC parts + models → MySQL (no lens / homography).
1. Camera: 設定 → カメラ, cam1 = the DFK 33UX178 (legacy serial 37420968). The template sets the legacy values
   (exposure 25 000 µs, gain 20 dB, saturation 150, every auto off). **Colour order:** the legacy asked the camera
   for BGR8 first and, if the camera only gave Bayer, converted with `COLOR_BayerRG2BGR`, which swaps red / blue
   (the 7号機 bug). AIKENSA lets the IC4 SDK convert (always right). Compare a 検査 live picture with the legacy
   app's picture of the same tray (the coloured tape): if the legacy one has red / blue swapped, the models were
   trained on swapped pictures and need `swap_rb: true` at the model in the part file (`models:`, never in code). The training
   pictures in the legacy folder (`models/models/tape/*/val_batch0_labels.jpg`) show the tape brown-red: if the
   real tape is that colour, the models were trained on right colours.
2. PLC: run `scripts\agc-firewall.ps1` as administrator once (Windows blocks inbound TCP 502); 設定 → AGC address
   (legacy 192.168.3.11) / port 502; the badge says when the PLC is connected; I/O page shows its words.
3. MySQL: 設定 → MySQL login (needs CREATE / ALTER only for the next step), 接続テスト; 設定 → AGC →
   テーブルを準備 when `aikensa_agc.inspection_results` is missing (legacy DDL, only what is missing).
4. Comparison with the legacy app: both cannot run at once on this PC (camera, port 502). Run the same trays with
   the legacy app, then with AIKENSA, and compare the PLC words (I/O page) and OK / NG per position; then the switch.

## Decisions to confirm with the user / the line

1. Instruction 5 (PC shutdown): **decided 2026-12-21: a switch on 設定 → AGC, OFF by default** (template too).
   DIO (SiO unit): **decided 2026-12-21: 設定 → DIO on AGC stations** (used / not used + address, output bits for
   OK / NG / busy / error driven by the AGC cycle; none by default; the button input is not used on the AGC).
2. Failed inspection (no frame / model missing): **decided 2026-12-21: the PLC always gets an answer = every
   position NG** with the phase's words and state; the run is stored as an error (`source: error`), not counted, not
   sent to MySQL. An instruction while no part file has the PLC's part number: the same after `no_part_wait_ms`
   (設定 → AGC, 2 s).
   Re-inspection: **decided 2026-12-21: exactly the tape checks** (the legacy `reinspection` copy had drifted:
   J30LH right Δx [-28, 1] vs tape [-28, 0], J59JRH crop height 124 vs 128); a part file keeps only
   `reinspection.persist_counts` (legacy: not counted). Old part files load, their copy is dropped.
3. The checks the legacy ran bypassed (set-right, tape-right, tape-centre) stay off. Retrain the centre as a
   classifier if it should ever run.
4. `kensainName`: **decided 2026-12-21: wanted.** The 社員番号 entered on 検査 is stored with every run, in the CSV
   and sent to MySQL as `kensainName` (legacy: always empty).
