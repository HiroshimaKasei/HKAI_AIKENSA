# AGENTS.md — AIKENSA Complete

Guide for AI agents (Claude Code, Codex, …) and developers working in this repository.
`CLAUDE.md` imports this file. Keep it accurate: update it in the same change that makes it wrong.

## 1. What this is

> **This is the branch `universal`** (cut from `main`, own worktree): the version for any machine, 1–8 cameras in camera
> sets (カメラ構成), PLC protocols and assignable inputs / outputs, later training. Plan and state:
> [`docs/UNIVERSAL_PLAN.md`](docs/UNIVERSAL_PLAN.md). Fixes of the platform come from `main` by merging.
> **Commit, merge and push to the branch, never to `main`** (§5 rule 12).

**AIKENSA** (AI検査) is an AI visual inspection system for automotive rubber weatherstrips / seals with
clips, used on production lines (Windows PCs, 1–8 industrial cameras in camera sets, PLC over SiO / Modbus TCP / SLMP).
This repo replaces two legacy PyQt5 apps (`../AIKENSA7GO`, `../AIKENSA23_GO`) with one universal,
configuration-driven platform:

- **backend/** — Python 3.11 FastAPI service: cameras, I/O, geometry, inference, results, API.
- **frontend/** — React + TypeScript web UI (operator + engineering screens), served by the backend.
- **config/** — what comes with the program: kinds of machine, development stations, part templates, the 日常点検 gauge, NG reasons,
  model sources, sounds. A PC's own station and parts are in `data/`, not in git.
- **MCP server** (`/mcp`, off by default) — the same service layer for agents: read, test, operate (no edit commands yet).
- **Local AI assistant あい-ちゃん** (設定 → アシスタント, off by default) — worker questions, typed or spoken, answered on this PC; with its own
  switch it also operates (検査, 品番, 日常点検 …), every time behind はい / いいえ.

**Start here when resuming work:** [`docs/STATUS.md`](docs/STATUS.md) (state, next steps, what is not verified).
First page on GitHub: `README.md` (Japanese) and `README.en.md` (English); change both. Plan, rationale and roadmap: [`PROPOSAL.md`](PROPOSAL.md). Decisions taken since: [`docs/DECISIONS.md`](docs/DECISIONS.md).
Engineering workflow (add part / pitch / detection + crop classifier) and the Settings page:
[`docs/WORKFLOW_DESIGN.md`](docs/WORKFLOW_DESIGN.md).
MCP server and local AI assistant (typed chat: §14; operating, talking, memory: §15): [`docs/ASSISTANT_PLAN.md`](docs/ASSISTANT_PLAN.md).
Legacy-compatible results / MySQL row format: [`docs/RESULTS_SCHEMA.md`](docs/RESULTS_SCHEMA.md).
How the legacy apps work (parts, algorithms, calibration, PLC protocol, known bugs):
[`docs/LEGACY_NOTES.md`](docs/LEGACY_NOTES.md) — read it before porting anything.

**Where it stands (details and to-do list: docs/STATUS.md; plan of this branch: docs/UNIVERSAL_PLAN.md).** Built: inspection
cycle with local results DB, images and MySQL outbox; calibration, recipe engine with legacy parity; part page (領域・ウィンドウ,
クリップ構成, ウィンドウ検査), 新規, packages; 検査結果, dashboard, 日常点検; model updates, アセット管理, 画像の共有; MCP server and
あい-ちゃん; engineering password, matching the cameras, clip classes by name. **On this branch: U1** (1–8 cameras, camera sets),
**U1b** (boards for rows of 3–8 cameras, lock on the number of cameras), **U2** (PLC protocols and functions), **U2b** (検査ビルダー); `main` is merged in up to `8e24306`. **Next: U3** (training).
Tried on simulated hardware and with real strip pictures only: **no real PLC of any kind, not more than 2 real cameras, no real
MySQL server yet.**

## 2. Glossary (Japanese terms used in code, UI and data)

| Term | Meaning |
|---|---|
| 検査 kensa | inspection |
| 号機 gōki | station / machine number (7号機 = station `7go`; 2号機 and 3号機 share station `23go`) |
| 日常点検 nichijō tenken | daily check with a reference gauge before production |
| 完成 kansei / 不良 furyō | OK / NG (counters) |
| 検査員 kensain | inspector (operator ID number) |
| 品番 hinban | part number |
| クリップ / ピッチ | clip / distance between clips (the main measurement, mm) |
| 型部 katabu | side marking on the part (presence + distance checked) |
| 半入れ hanire | half-inserted clip (classifier) |
| 梱包 konpō | packing (prompt every N OK parts) |
| KENGEN / クリップ挿入機 CLIPSOUNYUUKI | MMC 5A45 W/STRIP-RR DOOR checks: KENGEN (with strip ends, retired 2026-12-09) / clip-insertion machine (clip→clip pitches only) |
| PPMS | lot / production management number entered by the operator |
| カメラ構成 | camera set: cameras merged onto one canvas, each set with its own homographies (設定 → カメラ) |
| エンジニアモード | the engineering pages, behind a password when one is set (設定 → ロック) |
| 検査レイアウト / 位置 | inspection layout: several parts inspected with one press; its positions P1, P2 … (made in the 検査ビルダー) |
| nama / kekka | raw image / annotated result image |

## 3. Repository map

```
backend/src/aikensa/
  cli.py            `aikensa serve | supervise | app | config | calib | ml | models | parts | mysql | mcp | reset-password | openapi | version`
  api/              FastAPI app factory, routers (system, cameras, io, calibration, parts, settings, sounds,
                    production = operator screen + /api/results (+ .csv) + /ws/production/live, daily_check,
                    new_part = 新規 / 下書き (/api/part-templates, /api/part-files …/draft, publish),
                    assistant = switches, はい / いいえ card and log of the MCP server,
                    local_ai = the local AI assistant: chat (NDJSON stream), settings, models,
                    acquisition = データ収集, setup = セットアップ checklist + /api/part-status,
                    layouts = 検査ビルダー (/api/layouts), this_pc = この PC, number of cameras (lock, check, put back), カメラ構成,
                    variants, transfer = part packages, image_share = 画像の共有, image_export = 画像を書き出す,
                    model_updates = 設定 → モデル更新, モデル管理 → 公開, part_updates = 品番・レシピ管理 → アセット管理,
                    engineering = unlock / lock / password (設定 → ロック),
                    uploads = big files in 8 MB pieces: the station window (WebView2) dies on a 1 GB request body),
                    lock_gate.py = what works while engineering is locked (WORKER list; everything else: 423),
                    schemas, deps, streams (every websocket stream ends as soon as its client goes:
                    stream_until_closed; otherwise 終了 waited 15 s for /ws/events)
  core/             paths (all filesystem locations), settings (env/.env), log_setup, events (bus),
                    files (replace_file: os.replace that waits for a reader), lifecycle (終了 / restart: exit codes 76 / 77),
                    fetch (downloads: resume, SHA-256, an access key never follows a redirect; certificates are
                    checked by Windows, then against certifi: use open_request / open_url, never plain urlopen),
                    secrets (DPAPI-encrypted values, e.g. the MySQL password from the Settings page),
                    explorer (open a folder on this PC's screen),
                    single_instance (one server / supervisor / station window per PC: named mutexes),
                    startup_status (start-up steps in data/logs/startup.json: update / install / server, written by
                    run.ps1, update.ps1 and serve; shown by the station window's loading page)
  domain/           Pydantic schemas: station.py (station files), recipe.py (part files), calibration.py (canvas,
                    camera sets), dio.py (what a PLC input does / an output tells), layout.py (検査レイアウト: positions),
                    reasons.py (config/reasons.yaml), results.py (inspector / PPMS / input status)
  hardware/cameras/ base (driver + Frame), stream (capture thread), sim (file/synthetic), opencv_cam, ic4_cam
  hardware/io/      base, sim (virtual I/O), sio (SiO Ethernet unit), modbus (Modbus TCP), slmp (Mitsubishi MC
                    protocol 3E binary), tcp (their connection), monitor (poll + debounce + trigger + hooks)
  runtime/          pc_station.py: this PC's own station (data/station/station.yaml: made from a template or taken
                    over from config/stations on the first start; name / kind of machine edited on この PC);
                    station.py: owns hardware + results store + MySQL writer, hands triggers to production; `part_files` = the lock
                    held by an inspection and while part files change together with their models (class ids -> names, import,
                    元に戻す, a model linked by hand): a press waits, it never judges with half of a change;
                    setup_status.py: onboarding checklist (この PC → install → cameras → lens → homography → parts → lock) and
                    which parts are ready (models registered, loadable, right task, class ids);
                    production.py: the inspection cycle (no_part / ready / busy), counters, prompts; the selection is a
                    recipe id or `layout:<id>` (one press = one result per part of the layout; docs/UNIVERSAL_PLAN.md §8);
                    camera_lock.py: the number of cameras is locked once chosen (`cameras_decided`); camera_change.py: what a change
                    does to parts, layouts and the gauge, told before saving; camera_history.py: the last 5 configurations, put
                    back exactly (data/settings/<station>/camera_layouts.yaml); docs/UNIVERSAL_PLAN.md §3.2;
                    layouts.py: the layouts of this PC (data/settings/<station>/layouts/L<n>.yaml), their check and test;
                    dio.py: carries out the PLC inputs (one worker thread) and keeps the outputs right;
                    part_timer.py: 検査タイマー (part file operator.timer): counts down per part, paused while
                    inspecting / while a 拘束 / 梱包 prompt is open; WORKFLOW_DESIGN.md §3.10;
                    acquisition.py: データ収集 = save images only (raw cameras / merged / part region) into a folder
                    for training; settings per PC in data/settings/<station>/acquisition.yaml, default folder
                    data/datasets; the page can lease the PLC button (captures instead of inspecting, 20 s lease);
                    image_retention.py: deletes nama / kekka images older than N days (Settings → 画像の保存,
                    default 30, 0 = keep; only image files in data/images/<YYYYMMDD>/, never the DB / outbox);
                    sam_models.py: SAM 2 of this PC (Settings → SAM 2, data/settings/sam.yaml): downloads the chosen
                    model (config/models/sam2.yaml sources, in order; error when all fail, nothing linked) and links it
                    to every part's `sam` slot; at the start (auto_download) only slots without a model;
                    local_settings.py: machine-local overrides (data/settings/<station>/: cameras.yaml = camera roles,
                    camera_controls.yaml = exposure / gain / WB / hue … (follow the physical camera when roles are swapped), brightness.yaml = targets for matching the cameras (white R/G B/G, brightness, by gain or exposure), io.yaml = PLC button timing, dio.yaml = PLC protocol, address and functions of the inputs / outputs, layouts/ = 検査レイアウト, metrics.yaml = 稼働時間 stop gap, display.yaml = 検査 result time, storage.yaml = image retention days, parts/<part>.yaml = 日常点検 crop / windows / mm/px / tolerances only (its file comes with the program) (a part's crop, windows, mm/px, tolerances, 拘束 / 梱包 intervals and result time are saved in its part file since 2026-12-10: engine/part_edit.set_values; old per-PC values apply until moved in / discarded);
                    data/settings/mysql.yaml = MySQL connection of this PC; local_ai.yaml = AI assistant of this PC);
                    engineering_lock.py: エンジニアモード (設定 → ロック): password hash in data/settings/engineering.yaml (no file =
                    open; forgotten: bat/reset-password.bat), unlocked browsers in memory, locks after 15 min without mouse /
                    keyboard and at a restart;
                    gpu_priority.py: inspection first: the AI process is frozen from the press to the result;
                    daily_gate.py: 日常点検 before inspecting (設定 → 検査画面, off by default; daily_check.yaml): every gauge
                    position OK within N h (24), else the 検査 button is refused with `daily_check`; when a complete
                    日常点検 runs out the 検査員 number is cleared once (daily_check_state.yaml)
  vision/           boards (ChArUco specs, detect, render), board_pdf (a board to print in its true size), intrinsics, homography, merge (fused remap), synthetic,
                    white_balance (設定 → 画質: balance ratios from a box on the live view, neutral or a set colour, auto off, saved),
                    gain_match (then the gain or the exposure time until the box has a set brightness: matches several cameras)
  calibration/      store (data/calibration/<station>/, history), service (wizard, safeguards, crop_problem = is a crop seen by its
                    cameras), board_options (the boards of config/calibration_boards.yaml), legacy import
  engine/           recipe engine: registry (step types), steps, runner (compile, run, verdict), annotate,
                    library (PartLibrary + Inspector), part_image, regions, parity (legacy replay),
                    part_settings (local crops / tolerances), model_check (class ids / keypoints vs models),
                    model_assign (link a model), class_names (class ids in part files -> names, read with the model that was linked
                    when the ids were written: at the start, before a link, after an import, when an old file comes back;
                    an import whose ids belong to an unknown older model is refused), own_slot (one slot, several part files: a part
                    that needs a class the new model lacks keeps its model on a slot of its own), thumbnails (part pictures), part_edit (line edits of a part
                    file: values, steps, verdict rules; backup + undo), clip_chain (クリップ構成: clip count / types /
                    pitch columns / checks per clip / clip heights / part ends by keypoint or segmentation mask /
                    markings between clips or in windows, a class taken out of the part, edited as operations; WORKFLOW_DESIGN.md §3.6–§3.9),
                    window_checks (ウィンドウ検査: a detector + count or a window classifier on one window; §5.6),
                    new_part (新規: a part file as a 下書き from a copy or a template, checklist, test, 公開; §3.4),
                    part_trash (削除 / 削除した品番: a part file + pictures moved to data/part_history/<file>/deleted/<time>/,
                    元に戻す puts it back; results, models, offsets and server versions stay; built-in parts refused)
  assistant/        commands for agents: core (registry: @command(area, kind); kinds R read / T test / O operate),
                    commands/ (read, operate, engineer), service (switches, confirmation card, log, redaction: the
                    only way to run a command), analyze (facts about NG), manual (search in frontend/src/help),
                    mcp_server (/mcp, loopback only; imports `mcp` only while switched on), mcp_client (`aikensa mcp`);
                    local/ = the local AI assistant: service (on / off, jobs, voice),
                    llama (llama-server child process), chat (instructions, earlier questions, look-ups, operations, what may be
                    shown; a "done" is only said when it was done), tools (commands it may use, what counts as an order),
                    voice + voice_program (Whisper large-v3-turbo / small / base + voices in a child process of their own), loudness (her voice
                    evened out + this PC's volume), hearing (her name, はい / いいえ),
                    numbers (no invented numbers), models / downloads / gguf / catalog / selftest (model page), gpu, winproc
  transfer/         package.py: part packages (.zip: parts, pictures, models, reasons, sounds, PC settings, camera offsets per
                    part (手動補正 品番毎; never the lens / homography calibration), and where models come
                    from = repository + publisher key, never the access key)
  model_updates/    released AI models (docs/MODEL_UPDATE_PLAN.md §0): release (signed list), sources (folder / Hugging Face),
                    settings (data/settings/model_updates.yaml; access + signing key DPAPI-encrypted), service (publish; on a
                    station: check 20 s after the start and every 30 min, download, switch between inspections, go back; `last` = what came last, told on the dashboard). Links models only,
                    never edits a part file (but class ids -> names, class_names.py, and a slot of its own for a part the new model
                    does not fit, own_slot.py); release schema 2 = needs a program that reads class names; state in data/models/updates.yaml. part_releases = part settings on the same
                    repository (アセット管理: signed parts.json + one part package per version with crop + camera offsets;
                    taken only by hand, earlier versions too, crop / offsets by choice; archive / restore / delete on the
                    publishing PC; the 日常点検 gauge: only its values (crop, rotation, windows, mm/px, tolerances: part_settings.GAUGE_FIELDS) + camera
                    offsets, never its file nor its AI values; state in data/part_updates/)
  image_share/      画像の共有 (設定 → 画像の共有, docs/IMAGE_SHARE.md): settings (data/settings/image_share.yaml; on by default:
                    NG / RECHECK + 30 % of the rest, nama + kekka, 14 days), targets (private Hugging Face Storage Bucket
                    <owner>/aikensa-images next to the models, or a folder), service (one background thread: sends a few
                    files at a time only while no inspection runs, cursor in data/image_share/state.yaml; the collecting
                    PC = the publishing PC downloads into data/collected_images/ and deletes days older than 14 there)
  results/          export (画像を書き出す: saved nama / kekka pictures of a part as a .zip made while it is sent; /api/image-export),
                    store (SQLite: inspections, counter events, outbox; counters are derived), images (nama /
                    kekka files), summary (dashboard / 出来高 metrics: 稼働時間 from inspection gaps), mysql_legacy (the legacy 14-column row, docs/RESULTS_SCHEMA.md), mysql_writer (state `offline` = server not reached: tried every 30 s, then sends all waiting rows)
  inference/        backend interface + FakeBackend, ultralytics/SAHI backend, model registry, environment (GPU),
                    sam (SAM 2 architecture from name / weights), sam_download (sources tried in order, file verified)
  desktop.py        full-screen station window (pywebview / WebView2): opens first with a loading page (the start-up
                    steps), loads the UI as soon as the server answers
  imageio.py        unicode-safe imread/imwrite/encode_jpeg
backend/tests/      pytest (uses temp install roots; no hardware needed); fixtures/library = the part files as they
                    left git on 2026-12-11 (reference recipes for tests); fixtures/parts = retired recipes kept as
                    legacy-parity references (KENGEN)
frontend/src/       main.tsx (routes + Mantine theme: font sizes two steps over the default; badges in theme.css),
                    components/PartSelect.tsx (the box to choose a part, with search: use it for every part list),
                    components/aichan/ (あい-ちゃん: 60 outfits, 60 animations, the days with their own outfit; calendar.test.ts
                    runs with `npm test` = node --test, also in check.ps1),
                    cameraLayoutDraft.ts (the camera sets while another number of cameras is chosen; with its test),
                    layouts.ts + layoutGeometry.ts (検査レイアウト: placing in a column / row / grid; layoutGeometry.test.ts),
                    pages/InspectionBuilderPage.tsx (検査ビルダー), components/LayoutInspection.tsx (検査 with a layout),
                    eventText.ts (events of the dashboard in words: a new event type needs its text there),
                    api/ (client + generated schema.d.ts), hooks/, components/, pages/, i18n/ (ja, en, id),
                    help/ = the in-app manual 取扱説明書 (worker / engineer × ja / en / id Markdown, page /help, header
                    button 説明書 opens the section of the open screen: HELP map in AppLayout.tsx; print page /manual-print)
frontend/public/manual/  the manual's pictures (<lang>/<name>.jpg) and PDFs, made by scripts/manual.mjs; the README uses some of them and
                    docs/pictures/<ja|en>/ (the same pages without the red marks: `plain: true` in manual-shots.mjs)
config/station_templates/  kinds of machine a PC's own station is made from: ic4x2-sio (line PC), simulated
config/stations/    development stations: dev.yaml (simulated), devcalib.yaml (simulated calibration boards), dev8.yaml
                    (8 simulated cameras in 2 camera sets, assigned I/O), devrow.yaml (8 simulated cameras in one row); old
                    hand-written lab.yaml / 7go.yaml / 23go.yaml, taken over once by the PC started with that id
config/calibration_boards.yaml  template boards by number of cameras (squares, printed size, canvas): a3, a1, row5, row8
config/part_templates/  templates for 新規 (part files without identity; `__PART__` = the new file id in aliases)
config/builtin_parts/   parts that come with the program (in git, updated with it): the 日常点検 gauge GAUGE_100MM. Never
                    edited at run time (part_edit refuses); a PC's own values (crop, windows, mm/px, AI values such as
                    the SAM border) live in data/settings/<station>/parts/; an old copy in data/parts is moved to
                    data/part_history/<file>/replaced-by-program/ at the start; a package brings only its models
config/reasons.yaml NG / RECHECK reason catalogue: code -> ja / en / id text (the only place reason texts live; id optional)
config/models/      legacy.yaml: registry alias -> checkpoint in a legacy repo (aikensa models import-legacy);
                    sam2.yaml: SAM 2 / 2.1 models the program downloads (Hugging Face → Meta → ultralytics);
                    assistant.yaml: AI program + models + voice pack + Whisper sizes (`voice.ears`) of the assistant (fixed versions, SHA-256), memory limits
config/assistant/   instructions of the local AI per language (rules, small talk, `<about>` = how AIKENSA came to be); the worker manual (frontend/src/help) is added to them, so
                    a manual change changes its answers (keep the worker manual short: it must fit in 16k)
config/sounds/      sound library (wav) + sounds.yaml defaults (OK / NG / 拘束 bundle / 梱包 pack); recipes pick under operator:
scripts/            setup.ps1, run.ps1, check.ps1, update.ps1, install-autostart.ps1, create-shortcuts.ps1, reset-password.ps1 (PowerShell 5.1);
                    manual.mjs + manual-shots.mjs (Node: manual screenshots and PDFs through headless Chrome)
bat/                double-click launchers: setup.bat (install; window stays open), AIKENSA.bat, AIKENSA-browser.bat, create-desktop-shortcut.bat,
                    remove-desktop-shortcut.bat, reset-password.bat (forgotten engineering password) (all call scripts/*.ps1)
assets/             aikensa-logo.svg (the AIKENSA mark, master) + aikensa.ico (shortcuts use a copy data\icons\aikensa-<hash>.ico: Windows caches icons by path); the same mark is
                    frontend/public/favicon.svg / aikensa-logo.svg (browser tab icon, header)
data/               runtime output, gitignored (db, images, models, calibration, samples, logs) and this PC's parts:
                    data/parts/<CUSTOMER>/<VEHICLE>/<PART>.yaml recipes (variants inside one file) + pictures.
                    Parts are NOT installed with the program (except config/builtin_parts: the 日常点検 gauge): a new
                    PC starts empty (banner on every screen) and gets them from a part package (.zip). Files left in
                    config/parts (old layout) are copied once.
```

## 4. Commands (Windows PowerShell, from the repo root)

```powershell
.\scripts\setup.ps1                        # install/update backend venv (uv) + build UI
.\scripts\run.ps1 -Station dev             # simulated hardware, http://127.0.0.1:8000
.\scripts\run.ps1 -App                     # this PC's station + full-screen station window
.\scripts\run.ps1 -Mode dev -Station dev   # hot reload: backend window + Vite on :5173
.\scripts\check.ps1                        # lint, format, tests, configs, API types, UI tests + build  (-Fix to autofix)
.\scripts\install-autostart.ps1            # start at Windows logon (-WhatIf / -Uninstall)
.\scripts\update.ps1 -DryRun               # boot-time git fast-forward (run.ps1 prod + autostart; AIKENSA_AUTO_UPDATE=0 = off;
                                           # GitHub not reached in AIKENSA_UPDATE_WAIT_S = 60 s: starts offline)
backend\.venv\Scripts\python.exe -m aikensa calib synth-scene -s devcalib   # render simulated calibration boards
backend\.venv\Scripts\python.exe -m aikensa calib synth-scene -s dev8 --out samples/calib8   # the same for 8 cameras
.\scripts\run.ps1 -Station dev8            # 8 simulated cameras in 2 camera sets
backend\.venv\Scripts\python.exe -m aikensa reset-password     # forgotten engineering password (= bat\reset-password.bat)
backend\.venv\Scripts\python.exe -m aikensa calib synth-scene -s devrow --out samples/calibrow   # 8 cameras in one row
backend\.venv\Scripts\python.exe -m aikensa calib board out.pdf --key row5 --cameras 4   # board to print (a3 | a1 | row5 | row8)
backend\.venv\Scripts\python.exe -m aikensa calib import-legacy <legacy param\camera dir> -s 7go
backend\.venv\Scripts\python.exe -m aikensa ml check                    # torch build + does the GPU really run?
backend\.venv\Scripts\python.exe -m aikensa models import-legacy ..\AIKENSA23_GO   # checkpoints -> data/models
backend\.venv\Scripts\python.exe -m aikensa models sam-download sam2_t           # SAM 2 -> parts with a sam slot (gauge)
backend\.venv\Scripts\python.exe -m aikensa parts check                 # validate every recipe
backend\.venv\Scripts\python.exe -m aikensa mysql check -s lab          # read-only MySQL test (Settings login)
backend\.venv\Scripts\python.exe -m aikensa mysql add-columns -s lab    # add machineNo (dry run; --apply)
backend\.venv\Scripts\python.exe -m aikensa parts run 828XXW0X0P_CLIPSOUNYUUKI/080P img.png -s 23go --out kekka.png
backend\.venv\Scripts\python.exe -m aikensa parts replay 828XXW0X0P_CLIPSOUNYUUKI/090P <folder> -s 23go --legacy-db <db> --report r.csv
backend\.venv\Scripts\python.exe -m aikensa parts export --out parts.zip -s lab      # parts + models + PC settings
backend\.venv\Scripts\python.exe -m aikensa parts import parts.zip -s lab           # dry run; --apply [--overwrite] [--with-offsets] [--model-repo]
backend\.venv\Scripts\python.exe -m aikensa mcp tools                   # commands for agents of the running AIKENSA
backend\.venv\Scripts\python.exe -m aikensa mcp connect                 # stdio bridge for an agent on this PC
node scripts\manual.mjs --base http://127.0.0.1:8016 --mask "<data folder>=C:\AIKENSA"   # manual pictures + PDFs from a
                                           # running simulated server (--lang ja|en|id, --only a,b, --no-shots, --no-pdf);
                                           # then rebuild the UI so dist/ has them
```

`setup.ps1` installs the `ml` extra with the PyTorch build matching the NVIDIA driver: cu128 (driver ≥ 570.65,
needed by RTX 50xx), cu126, or cu118. Use `-Torch cpu|cu118|cu126|cu128` to force a build; setup asks before falling
back to CPU. Never run a bare `uv sync`: it removes the torch build.
The venv runs on uv's own CPython 3.11 (`setup.ps1 -Python managed`, the default; installed in `backend\.python`,
gitignored), so every station has the same interpreter. Do not build it on an Anaconda / Miniconda base Python:
their old msvcp140.dll stops torch 2.9 – 2.14 from loading. `aikensa ml check` prints a `hint` when that happens.
The cu128 / cu126 builds need the Microsoft Visual C++ runtime 14.40+ (`System32\msvcp140.dll`); an older one gives
`WinError 1114 … c10.dll` (not a GPU problem). Setup shows the installed version and stops before the download when it is
certainly too old: install https://aka.ms/vs/17/release/vc_redist.x64.exe, restart Windows, run setup again.
Install outside Documents / Desktop (e.g. `C:\AIKENSA`): Windows "Controlled folder access" stops uv / python from
creating folders there (uv reports os error 2). `setup.ps1` tests this first (`Assert-CanCreateFolders`).

Direct backend commands use the venv interpreter: `backend\.venv\Scripts\python.exe -m aikensa …`.
**Never use a bare `python`** — on this PC it resolves to Inkscape's interpreter.
`uv` lives in `%APPDATA%\Python\Python311\Scripts\uv.exe` (scripts find it; run with `UV_PYTHON_DOWNLOADS=never`).

After changing any API route or response model: `.\scripts\check.ps1` regenerates
`frontend/src/api/schema.d.ts` from the OpenAPI schema — commit the regenerated file.

## 5. Golden rules

1. **No hardcoding.** Part numbers, widget IDs, paths, IPs, serials, crop boxes, thresholds, specs live in
   `config/` (or the model registry), never in Python/TS code. If you need a constant, add a config field.
2. **Every path comes from `core.paths.AppPaths`.** Never build paths from the working directory.
3. **Station differences go in the PC's station file** (`data/station/station.yaml`, made from
   `config/station_templates/`) **or the Settings page** (`data/settings/<id>/`). The code is identical on every machine.
4. **Images are BGR uint8 inside the backend; every model sees RGB.** The IC4 SDK delivers BGR8; ultralytics
   gets BGR (it converts itself), SAHI gets RGB (the backend converts). Never add your own swap. The legacy apps
   mixed RGB/BGR (7GO debayered GenICam BayerRG8 with OpenCV `BayerRG2BGR` → RGB frames) and it broke classifiers.
5. **Frames are immutable.** `Frame.image` is read-only; `.copy()` before drawing. Each camera driver is used
   only by its own capture thread. Hardware threads talk to the rest via `EventBus` / copied data — never
   by sharing mutable buffers (the legacy app crashed 142× from exactly that).
6. **Never write fake values into results.** No "debug mode" that replaces a measurement with the spec,
   no fake inspection rows for counter changes. Measurements are stored as measured.
7. **Use `aikensa.imageio`** for image files (Japanese folder names break `cv2.imread`/`imwrite`).
8. **Hardware drivers must be replaceable by simulators** (`file`/`synthetic` cameras, `sim` I/O) so every
   feature can be developed and tested on a PC without cameras or a PLC.
9. **Safety:** tests never touch real PLC outputs; nothing writes PLC outputs except the runtime state
   machine through `IoMonitor.set_output` with a configured bit. Never commit `.pt` checkpoints,
   `data/`, `.env` or credentials. Legacy `mysql/id.yaml` credentials must not be copied anywhere.
10. **New behaviour needs a test.** Ported inspection logic needs a parity test against legacy results
    (golden images + legacy verdicts) — see PROPOSAL.md §6.
11. **UI text goes through i18n** (`frontend/src/i18n/ja.ts` first — Japanese is the primary language —
    then `en.ts` and `id.ts` (Indonesian); TypeScript enforces identical keys). Texts that come with data ({ja, en, id?}:
    part names, reasons, templates) go through `localText()` from `@/i18n`: Indonesian falls back to English.
12. **Git: always commit, merge and push to the branch, never to `main`** (user, 2026-12-22). Work for this version goes to
    `universal`; a fix for another version gets a new branch of its own, cut from where it belongs. `main` is changed only
    when the user names `main` for that very change: the line PCs take what is on their GitHub branch at every start
    (`scripts/update.ps1`). Bringing `main` *into* a branch is fine. `agc` is never merged into `main`.

## 6. How-to checklists

**Add a station (machine):** nothing in git. Install AIKENSA on the PC and start it without `-Station`: the first start
makes `data/station/station.yaml` from `config/station_templates/ic4x2-sio.yaml` (id from the computer name; an old
`-Station 7go|23go|lab` takes that file over once). Name it on セットアップ → この PC (also 設定 → この PC), choose
the cameras on 設定 → カメラ (first how many, 1–8, and the camera sets with their boards: locked from then on). A new *kind* of machine (other cameras / I/O) = a new file in `config/station_templates/`
(same sections as a station file + `label: {ja, en}`), checked by `aikensa config check --all`. Details:
docs/WORKFLOW_DESIGN.md §6.3; code `runtime/pc_station.py`.

**Add a camera driver:** subclass `hardware/cameras/base.CameraDriver` (open/read/close, return a fresh BGR
array per `read()`), add a `*CameraConfig` to the discriminated union in `domain/station.py`, wire it in
`hardware/cameras/factory.py`, add tests with a fake SDK where possible.

**Add an API endpoint:** router in `api/routes/`, typed `response_model` in `api/schemas.py`, test in
`backend/tests/test_api.py`. It is locked by the engineering password unless it is on the `WORKER` list of `api/lock_gate.py`
(only for what a worker screen needs; a changing one also in `OPEN_CHANGES` of `tests/test_engineering_lock.py`). Then run
`check.ps1` to regenerate the TS types, use them via `api/client.ts`.

**Add a command for agents (MCP):** a function with `@command(area, kind)` in `assistant/commands/` (the docstring is what the
agent reads, an `Inputs` model its inputs). Call the same service function as the screen. An O command returns a `Plan`
(card text ja / en / id + what はい does) and refuses everything it can before the question. One that does or shows what the
engineering password protects goes into `ENGINEERING` in `assistant/service.py`. Add it to `tests/test_mcp.py`
(a test fails while one is missing). Never: PLC outputs, deleting, logins / addresses (ASSISTANT_PLAN.md §5.4).

**Add a UI page:** `frontend/src/pages/XPage.tsx`, route in `main.tsx` (an engineering page under `EngineeringGate`; engineering
buttons on worker pages only while `useEngineering().unlocked`), nav entry in
`components/AppLayout.tsx`, strings in `i18n/ja.ts` + `en.ts` + `id.ts`, a section in the manual (`frontend/src/help/*.md`,
ja + en + id, `{#id}` + the `HELP` map in AppLayout.tsx) and its pictures (`scripts/manual-shots.mjs`). A changed screen
changes its manual section too.

**Inspection layouts:** what is selected is a recipe id **or** `layout:<id>`: code that reads `prod.selected` must handle both
(`domain/layout.py`: `PREFIX`; frontend `isLayout()`). A layout holds places only, never part values. A part that gets
another recipe id (renamed, split off, moved) goes through `StationRuntime.part_renamed`: layouts, lot number and the PLC's part table
follow. Several cameras are read
with `StationRuntime.frames()` (all at once), never one after another with `frame()`.

**Add a PLC function:** the name in `domain/dio.py` (`InputFunction` / `OutputFunction`), what it does in `runtime/dio.py`
(inputs: in the worker thread, through the same service call as the screen, refusal with a reason), texts `dio.in.*` /
`dio.out.*` / `dio.why.*` (ja, en, id), the list in `components/DioCard.tsx`, the table in the manual, a test in
`tests/test_dio_functions.py`. **Add a PLC protocol:** a driver in `hardware/io/` (subclass `base.IoDriver`), a
`*IoConfig` in `domain/station.py`, `factory.py`, a fake PLC in `tests/test_plc_protocols.py`, the form in `DioCard.tsx`.
A PLC input never changes a saved result (rule 6): OK ± / NG ± and NG → OK are counter events.

**Calibration rules:** two different boards — intrinsic (lens, per camera) and template (homography to the
canvas). Both legacy boards use OpenCV's *new* ChArUco layout (`legacy_pattern: false`, verified). Never warp
with a homography whose lens id / canvas no longer matches — the service recomputes from stored corners or
reports it stale. The template board and canvas belong to the camera set (`config/calibration_boards.yaml`; add a board there, never in
code): never read a homography with another board (`same_layout`) or canvas (`same_place`), never change the canvas of a set that parts
use. A crop that needs a missing or uncalibrated camera is refused (`crop_problem` → `cameras`), never judged. Calibration files are per station and bound to the physical camera (`camera_key`).

**Add a part:** 品番・レシピ管理 → 新規 (copy of a part or a template → 下書き → checklist → 公開; a part inspected the
same way is a variant instead), or a YAML file in `data/parts/<CUSTOMER>/<VEHICLE>/` of a PC (schema `domain/recipe.py`; examples:
`backend/tests/fixtures/library/`), then move it to other PCs with a part package (.zip). Never add part files to
git: parts are per PC (`config/parts/` is gitignored). Variants (RH/LH, 080P/090P) go under `variants:`;
`steps: {<id>: {...}}` patches single steps. Every part is cut from the merged canvas of its camera set
(`image.calibration_profile` = the set's name; `default` = the main one, an old `high` is read as `default`): a part at
another distance to the cameras gets its own offset (手動補正, 品番毎), not its own homography. A set is for other
cameras, not for another distance. Run
`aikensa parts check`, then `parts run` / `parts replay` on stored images. Record legacy deviations in `legacy.notes`.
Verdict rules name a reason **code** from `config/reasons.yaml` (no `msg:` text in recipes).

**Add an NG reason:** first look for an existing code with the same meaning (one kind of failure = one code on every
part). Only then add `CODE: {ja: …, en: …}` to `config/reasons.yaml`; `parts check` rejects unknown / misspelt codes.

**Add a recipe step:** a params model (`StepParams`; mark references with `StepRef` / `ModelName` / `SpecValues`) and a
function registered with `@register` in `engine/steps.py`. Return an `engine/types.py` value, never draw on the input,
add a FakeBackend test. Verdict functions: `missing`, `empty`, `fail`, `count_mismatch`, `ng`, `recheck`, `wrong`
(`and` / `or` / `not`). A step exception makes the part NG (`STEP_ERROR`) — never fail open. Before the part's own rules the
runner asks whether the part is there at all (`PartCheck`: an end or everything not found = `PART_NOT_FOUND`; reason only).

**Add a model:** Models page → 取り込み・割り当て (upload `.pt`, pick the part's model slot, checks task + class ids, links
the slot's alias; history = rollback), or `aikensa models add <file.pt> --alias <part>/<role>@current`. Then モデル管理 → 公開 on the publishing PC sends it to
every PC (only signed releases are taken: never upload a `.pt` on the website). Recipes only
reference aliases, so a model update never edits a recipe (docs/WORKFLOW_DESIGN.md §5.1). Classes that differ need no
training: name them anew or switch them off while linking (`ModelRegistry.with_classes`: a copy of the checkpoint with
other names, own SHA-256, same weights; a class called `unused:…` is left out by the backend). Recipes name classes by
**name** (`class_sequence_check` with `by: name`), never by id. Model input
sees RGB (rule 4); `swap_rb: true` exists only for a checkpoint proven to be trained on BGR — none is.

## 7. Hardware notes

- **Cameras:** The Imaging Source DFK 33UX178 (USB3 Vision), IC4 SDK (`imagingcontrol4`, extra `ic4`),
  3072×2048 BayerRG8 → BGR. The IC4 library is initialised once per process and never torn down while
  objects exist. 7号機 serials 21520069 / 20520997; this lab PC 20520323 / 20520325.
  Every station uses the IC4 driver (`camera_requirements.drivers`); 2号機 / 3号機 (station `23go`) moved from the
  legacy DirectShow setup. Only DFK 33UX178 at 3072×2048 is accepted (`camera_requirements`); the number of
  cameras (1–8), their camera sets, which serial is cam1 … cam8, 180° rotation and fps are set on the Settings page (machine-local).
- **PLC:** protocol, address and functions on 設定 → PLC入力 (`dio.yaml`): SiO, Modbus TCP or SLMP. The PC is the side that
  connects. PROFINET cannot be spoken by a normal network card: it needs an interface card or a gateway to Modbus TCP.
  Outputs are written only when one is assigned; then the whole output range belongs to AIKENSA, is written after every
  connection and switched off at the stop. An input that is on at the connection is no press. A part the PLC asked for
  that cannot be selected blocks inspections (`part_refused`) until a part is selected. Tested with fake PLCs only.
- **SiO unit:** ASCII over TCP 192.168.0.100:40001 (`@R01` read, `@W04…` write). The address
  is set per PC on Settings → PLC入力 (saved in `dio.yaml` with protocol and functions, reconnects at once; 接続テスト reads the inputs once and
  never writes, and never opens a second connection to the address in use).
  Input 0 = inspect button; a press must last poll interval + debounce (default 50 + 40 ms; Settings → PLC入力,
  saved per PC in `data/settings/<station>/io.yaml`). Driver
  `hardware/io/sio.py` (tested against a fake unit; not yet on a real one). Station files without `io.functions` keep the
  old meaning: `trigger.input` = inspect, `io.outputs` = OK / NG / busy / error (legacy drove none).
- **Merge:** the images of a camera set are warped by per-camera homographies onto the set's canvas (2 cameras: the A1 template
  board, 6751×3638 px; 5: 15402×2362; 8: 24012×2362) and each part is cropped from it. Details: `docs/LEGACY_NOTES.md` §3. Every camera needs
  ≥ 20 corners of the board at one board position; a full merge takes about 0.07 s (2 cameras), 0.12 s
  (5 in a row) or 0.2 s (8 in a row) on this PC.
- **One instance per PC:** a second `aikensa serve` exits with code 75 (the supervisor then waits 30 s), a second
  `aikensa app` focuses the open window. `AIKENSA_SINGLE_INSTANCE=0` disables it (development only).
  `run.ps1` (the AIKENSA shortcut) holds `Local\AIKENSA-launcher` while it runs: a second double-click during the
  start only brings the window to the front (never a second update check or server). A start right after 終了
  waits for the previous one to end (launcher lock, server lock = exit 75, window lock), then starts normally.
- **Start-up order (shortcut):** `run.ps1 -App` opens the station window first (visible in ~1.5 s, loading page),
  then runs `update.ps1` and starts the server; each step goes to `data/logs/startup.json` and the loading page
  shows it (update check / install / server, elapsed time, an error panel when a step fails).
- **Auto-start:** Task Scheduler at logon → `scripts\update.ps1` (git fast-forward, always exits 0), then
  `aikensa supervise` (restarts the server if it dies) and
  `aikensa app` (WebView2 full-screen window: loading page with the steps until the server answers).
- **Restart from the UI** (another kind of machine on この PC): the server exits with code 77; the supervisor and
  `run.ps1` start it again at once.
- **Quit (終了 button, header):** `POST /api/system/quit` (`core/lifecycle.py`) stops the server cleanly and it
  exits with code 76: the supervisor stops too (no restart until the next logon / shortcut), `run.ps1` closes its
  console, the station window closes itself (`window.pywebview.api.close()`); the server is gone in ~1 s
  (open requests get at most 5 s: uvicorn `timeout_graceful_shutdown`). Only from the station PC itself
  (loopback; the button is hidden on LAN PCs and with `serve --reload`), refused while an inspection is busy.
