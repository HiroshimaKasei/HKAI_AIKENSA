# AIKENSA Complete — Rewrite Proposal

> **History: the first plan of 2026-12-08.** The present state is in docs/STATUS.md, the version for any machine (1–8 cameras,
> several PLC protocols, several parts with one press) in docs/UNIVERSAL_PLAN.md.
>
> Status: **Approved 2026-12-08. Phase 0 done** (see docs/DECISIONS.md for decisions made since).
> Date: 2026-12-08
> Scope: merge `AIKENSA7GO` + `AIKENSA23_GO` into one universal, config-driven inspection platform with a separate web front end, a Python backend, and an MCP server for agents. Target OS: Windows 10/11.

---

## 1. Executive summary

The two legacy apps are the same product forked per station (7号機 / 23号機). They share one architecture: a PyQt5 window with about 40 near-identical pages, plus one inspection thread. That thread's `run()` is about 1,800 lines of `if widget in [...]` branches calling hand-written per-part modules. Every part, model, crop and constant is hardcoded in two or three places, and those places disagree.

**What I propose:**

1. **One backend service** (Python, FastAPI) that owns the cameras, the PLC, the GPU, the database, and an **inspection engine driven by recipes**.
   - Each part is a YAML file: metadata, the region of interest (ROI), specs, and a pipeline of reusable steps such as `detect_sahi → filter_sort → keypoint_end → pitch_chain → tolerance_check → verdict`.
   - Adding a part means adding a file (or using the UI editor), not writing Python.
2. **One web front end** (React + TypeScript), served by the backend and opened in Edge kiosk mode on the station PC. It is the same app for operators and for engineers.
   - **Operator side:** part select, live inspection, counters, daily check.
   - **Engineering side:** part and recipe editor, model registry, detection viewer, crop tool, calibration wizard, I/O monitor, results browser.
3. **An MCP server** that exposes the same service layer to agents.
   - Read tools: status, parts, results, detections.
   - Sandboxed test tools: run a recipe or model on stored images.
   - Draft-only write tools: propose a part or recipe, register a checkpoint. A human approves before anything goes live.
4. **One codebase for every station.** Machine differences (cameras, calibration, PLC address, enabled parts, DB identity) live in `config/stations/<station>.yaml`.
5. **Regression-safe migration.** Both stations have saved thousands of raw images (`nama`) with the legacy verdicts stored next to them. We replay those images through the new engine and require the same verdicts and pitches before cutover.

---

## 2. What the analysis found (summary)

### 2.1 Parts actually in production (from both result DBs)

| Station | Parts with recent results (2026) | Legacy module |
|---|---|---|
| **7GO** | 808387YA0A / 828387YA0A (J42U FR/RR door parting) | `P808387YA0A_P828387YA0A_KEYPOINT` |
| | P658207LE0A (P13C rad core) | `P658207LE0A` (with a clip-height measurement) |
| | 731957YA0A (J42U roof) | `SEALROOF` |
| | 658107YA0A (J42U rad core) | `SEALASSYRADCORE` |
| | 828387YA1A / 828397YA1A (lock RH/LH) | `SEALRRDOORPARTINGLOCK` |
| | 828387YA6A / 828397YA6A (+ KATABU_NASHI) | `SEALRRDOORPARTINGRRSTEP` |
| **23GO** | 82833W090P / 82832W080P **KENGEN** (≈400k rows) | `P828XXW0X0P_CTRPLR` (+ katabu marking, flip classifier) |
| | 8283xW0x0P **CLIPSOUNYUUKI** (clip insertion machine, PPMS) | `P828XXW0X0P_CTRPLR` |
| | 808387UA1A / 828447UA0A (JC2D) — until mid-2026 | `M_JC2D/*` |
| | Daily check (日常点検) 01–03 — working | `dailyTenken.py` |

There are about 25 part numbers across about 40 legacy pages. Some pages have **no inspection logic at all**: 5902A509/510, 5819A107 and 8462284S00 are preview-only in 7GO (their inspection code survives only in 23GO git branches; since ported), and the 5-8 picking pages were last used in 2025.

### 2.2 Legacy features to carry over

- **Two-camera capture.** IC4 SDK in 7GO, DirectShow in 23GO; 3072×2048 each. Steps: undistort, homography onto a shared 6751×3638 "template canvas", then a per-part crop by 4 points into a long strip (for example 6528×431).
- **Inference:** SAHI sliced YOLO detection, YOLO pose (strip-end keypoints and clip height), segmentation (legacy end detection), crop classifiers (hanire = half-inserted clip, katabu flip), and a katabu-marking detector.
- **Measurements:** clip pitch chain (end, clips, end) converted to mm, per-index tolerance, total length, clip class sequence, katabu-mark pitch, clip height.
- **Operator UI:** part list by customer and car model, live preview, annotated result, P1–P12 pitch cells, OK/NG counters (today and lot) with ±1/±10, counter reset, inspector number, PPMS number, packing prompt every N OK (梱包してください), sounds for OK/NG/every-10/packing, a daily-check mode checkbox, and a 3-step daily check.
- **Triggering:** the SiO I/O unit (TCP, ASCII `@R01` / `@W04…`) at 192.168.0.100:40001; input bit 0 is the inspect button, debounced at 40 ms.
- **Calibration:** ChArUco intrinsics per camera; a homography per camera to the printed template; "high" mounting-height variants; planarize (now replaced by the crop).
- **Persistence:** SQLite (`inspection_results`) plus a mirror in a central MySQL `AIKENSAresults`; images under `inspection_results/<part>/<date>/<OK|NG>/{nama,kekka}`.
- **Tools** (notebooks and scripts): board generator, camera discovery, model class viewer, SiO test, inference test, planarize check.

### 2.3 Legacy defects we must NOT port

These come straight from the code and `crash.log`.

| # | Defect | Effect |
|---|---|---|
| 1 | Frames are wrapped as a `QImage` without copying and passed to the UI thread | **142 access-violation crashes** in `crash.log` |
| 2 | `self.H2_high` is never assigned in 7GO | 7GO daily check and widgets 31–34 crash; **no 7GO daily-check rows since 2026-04-08** |
| 3 | 7GO `P828XXW0X0P_CTRPLR.partcheck` has no `return` on the OK path | MMC parts cannot run on 7GO code (23GO's copy is correct) |
| 4 | `NICHIJOU_TENKEN` with `debug_mode: true` replaces a measured OK value with the spec value | **Falsified daily-check records** |
| 5 | PLC output flags are never set (the signal is never emitted) | No OK/NG is ever sent to the PLC |
| 6 | Image filenames have 1-second resolution | Two inspections in the same second overwrite each other |
| 7 | `calibration_thread.stop()` is permanent | Calibration is dead after you open any part page |
| 8 | Returning to the main menu does not stop inspection | A stale PLC trigger still inspects the last part |
| 9 | Inconsistent RGB/BGR order between capture, SAHI, display and save | Colour-tinted inputs; classifiers see different colours than in training |
| 10 | The loop sleep is outside the `while` loop | A CPU core runs at 100 % |
| 11 | No locks on shared config; mutable lists passed through signals | Race conditions |
| 12 | Registry `module_path` values are wrong (w5–16, w31–34, w38); KENGEN buttons are swapped in 7GO | Config says one thing and the code does another |
| 13 | `MANUAL` and `COUNTERRESET` are stored as fake inspection rows; lists are stored as `str(list)`; no station id | Statistics are hard to trust |
| 14 | MySQL credentials in plain text, an absolute `C:\Users\AIKENSA8GOU\...` path, Linux shebangs | Not portable, not safe |
| 15 | `pixelMultiplier` is hand-tuned per part per station; 7GO cam0 intrinsics look wrong (cy < 0) | Measurement accuracy depends on trial and error |

---

## 3. Target architecture

```mermaid
flowchart LR
  subgraph Station PC (Windows)
    subgraph Backend [aikensa-server  (Python 3.11, FastAPI)]
      API[REST + WebSocket API]
      RT[Station runtime<br/>state machine]
      ENG[Recipe engine<br/>step registry]
      INF[Inference service<br/>model cache, 1 GPU worker]
      CAM[Camera drivers<br/>IC4 / DirectShow / file-sim]
      IO[I/O drivers<br/>SiO / sim]
      GEO[Geometry<br/>undistort, homography, crop]
      STO[Storage<br/>SQLite WAL + image store<br/>MySQL sync outbox]
      MCP[MCP server]
    end
    UI[Web UI (React)<br/>Edge kiosk]
  end
  UI <-- HTTP/WS --> API
  MCP --> API
  Agent[Claude / agents] --> MCP
  RT --> CAM & IO & GEO & ENG
  ENG --> INF
  RT --> STO
  STO -. async .-> MySQL[(Central MySQL)]
  IO <-- TCP --> PLC[SiO I/O unit]
```

### 3.1 Key design decisions

| Topic | Decision | Why |
|---|---|---|
| Front end | **React + TypeScript + Vite** (Mantine or shadcn/ui), i18n with Japanese as the main language and English | The UI is separate from the hardware, can be viewed remotely from the office, and uses one parametrised inspection page instead of 40 `.ui` files |
| Desktop shell | **pywebview full-screen window** (Edge WebView2, built into Windows 11) via `aikensa app`, started at logon | Not affected by browser updates, pop-ups or zoom; waits for the server; office PCs use a normal browser |
| Backend | **FastAPI + Pydantic v2**, uvicorn, one process | Typed schemas; OpenAPI generates the front-end client and gives the MCP server its contract |
| Concurrency | One **camera thread per camera**, one **inference worker** (owns the GPU), and a station runtime **state machine**: `IDLE → ARMED → CAPTURING → INSPECTING → RESULT`. Communication only by copying frames into bounded queues | Fixes defects 1, 7, 8, 10 and 11 by design |
| Live preview | JPEG frames over WebSocket at about 10 fps, downscaled on the server | Low CPU use; works in any browser |
| Parts and recipes | YAML. **Released versions live on the station** (`data/parts/`, versioned, rollback); `config/parts/` in git is the shared library, updated by exporting changes from a station (decided 2026-12-08, see docs/WORKFLOW_DESIGN.md §1.1); each result stores the recipe version + hash | No git or network needed on line PCs; changes can still be reviewed and diffed; you always know which recipe produced a result |
| Results | **SQLite (WAL)** on the station, with a proper schema (JSON columns, `station_id`, `recipe_version`, `model_versions`). MySQL is fed by an **outbox sync worker** with retry | Inspection never blocks on the network; the central DB catches up after an outage |
| Models | A **model registry**: checkpoints stored by content hash; metadata (task, class names, imgsz, sha256, notes) is read automatically from the `.pt`; aliases such as `P828387YA6A/clip@current`; `_old` files become previous versions with one-click rollback | Replaces `models.yaml` plus `_old`/`_old2`/`_old3` files. Checkpoints move out of git (1.6 GB today) |
| Geometry | **Calibration profiles** (intrinsics + per-camera H + canvas), versioned. The "high" mount is simply a second profile. Each part chooses a profile and an ROI on the canvas | Removes the `H2_high` and per-widget H2-offset hacks |
| Scale (mm/px) | Start from the known mm-per-pixel of the template canvas, apply a per-part correction for part height, and check it against the daily-check gauge | Replaces the hand-tuned `pixelMultiplier` |
| Colour | **BGR everywhere inside**, converted only at the model boundary (each model declares its expected input) | Fixes defect 9 |
| Hardware abstraction | `CameraDriver` (IC4, OpenCV/DirectShow, **FileCamera** replaying a folder) and `IoDriver` (SiO, **SimIO**) | Development and CI run on this PC without cameras or a PLC |
| Python environment | **uv** with a lockfile, Python 3.11, CUDA PyTorch pinned to the station GPU | Reproducible; today there is no `requirements.txt` and the `.conda` environment is empty |
| Packaging | `scripts/install.ps1` and `scripts/run.ps1`; backend as a **Windows service** (NSSM) or a scheduled task at logon; logs rotated in `data/logs` | Production-grade on Windows |
| Secrets | `.env` / Windows Credential Manager; never in git | Fixes defect 14 |

### 3.2 Recipe engine (the core of "universal")

A part recipe is an ordered list of **steps**. Each step is a registered Python class with a typed parameter schema, so the UI can generate forms for it and validate them. The analysis found that these primitives cover about 10 of the 13 live modules directly:

| Category | Steps |
|---|---|
| Image | `roi_crop` (strip L/R, rect, full; maps coordinates back to full image), `flip/rotate` |
| Inference | `detect_sahi`, `detect_yolo`, `keypoint_point` (with fallback: bbox edge / NG, plus sanity check), `segment`, `crop_classify` (selector: all / first / last / by class / katabu-side outermost), `per_object_keypoint` (clip height) |
| Logic | `filter_sort` (keep classes, sort axis, drop first/last), `count_check`, `variant_from_class` (RH/LH from marker class), `class_sequence_check` (positional / exact / uniform / forbidden) |
| Measure | `pitch_chain` (points, euclid / abs_dx, mm_per_px, append total, replace segment), `marker_pitch` (katabu), `tolerance_check`, part ends from an end-keypoint model (`keypoint_point`; replaces the legacy mask / Canny edge scans, decided 2026-12-08) |
| Result | `verdict` (ordered NG-priority rules → status, reason code, Japanese/English message), `annotate` (bboxes, pitch lines, NG circles, mm labels, side panels) |
| Escape hatch | `script` step: a Python plugin in `plugins/` with the same interface, for truly bespoke logic (CTRPLR trimming rules and similar) |

Every step's output is stored in a **trace** object. That gives you the "see what is being detected" feature for free: the UI and MCP can show each intermediate result (detections, chosen points, crops sent to classifiers, raw scores) for any inspection, live or replayed.

Example recipe for a typical clip-pitch part:

```yaml
part_number: 731957YA0A
name: { ja: シール ルーフ, en: Seal Roof }
customer: NISSAN
vehicle: J42U
calibration_profile: default
roi: { canvas_rect: [118, 1784, 6528, 431] }
operator: { require_inspector_id: true, packing_every: 120 }
spec:
  pitch:     [16, 71, 86, 56, 71, 71, 71, 71, 71, 71, 16, 671]
  tolerance: [3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 3, 10]
  clip_ids:  [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
models:
  clip:      P731957YA0A/clip@current
  end_kp:    P731957YA0A/end_keypoint@current
pipeline:
  - { id: clips, step: detect_sahi, model: clip, slice: [497, 1960], overlap: [0, 0.2], conf: 0.4 }
  - { id: chain, step: filter_sort, input: clips, keep_classes: [0], sort: x }
  - { id: l_end, step: keypoint_point, model: end_kp, roi: { strip: left, px: 840 }, imgsz: 960, fallback: bbox_edge }
  - { id: r_end, step: keypoint_point, model: end_kp, roi: { strip: right, px: 840 }, imgsz: 960, fallback: bbox_edge }
  - { id: pitch, step: pitch_chain, points: [l_end, chain.centers, r_end], mm_per_px: auto, append_total: true }
  - { id: pitch_ok, step: tolerance_check, input: pitch, spec: spec.pitch, tol: spec.tolerance }
  - { id: ids_ok, step: class_sequence_check, input: chain, expect: spec.clip_ids }
verdict:
  - { when: count_mismatch,  reason: CLIP_COUNT, msg: { ja: クリップ数不良 } }
  - { when: fail(ids_ok),    reason: CLIP_TYPE,  msg: { ja: クリップ類不良 } }
  - { when: fail(pitch_ok),  reason: PITCH,      msg: { ja: クリップピッチ不良 } }
display: { pitch_cells: auto }   # P1..Pn generated from spec
```

**Variants** (RH/LH, KENGEN, CLIPSOUNYUUKI, KATABU_NASHI, daily-check mode) are declared inside the part file as `variants:` overrides. The legacy pages are not copied.

---

## 4. Feature set of the new program

### 4.1 Operator (production) screens

1. **Part select.** Parts are grouped by customer and vehicle, with search and pinned favourites. Only parts enabled for this station are shown.
2. **Inspection screen.** One page for every part:
   - live preview and the last annotated result, with zoom and pan on the full-resolution crop
   - a large OK/NG banner with the reason
   - a pitch table generated from the spec (measured value, spec ± tolerance, colour)
   - today and lot counters, ±1/±10 adjustments (logged as counter events, not as fake inspections)
   - inspector ID and PPMS/lot fields (mandatory per part if configured)
   - packing prompt, sounds (per-part configurable), PLC/camera/GPU health indicators
3. **Daily check (日常点検) wizard.** Multi-step, using a gauge recipe. It records real measured values; optionally it can **block production until it passes** (to be decided).
4. **Re-inspect** the last capture. This existed as a button in the legacy app but was never wired.

### 4.2 Engineering / admin screens

5. **Parts manager.** Add a part, **clone from an existing part**, edit metadata, specs, variants and sounds, enable it per station. The form editor and a YAML view stay in sync, with validation and version history and diff.
6. **Recipe editor.** Add, reorder and configure steps from the step catalogue. **"Test on images"** runs the recipe on stored or uploaded images and shows the per-step trace and the verdict, alongside the result the currently released recipe gives on the same images.
7. **Model registry.** Upload a `.pt` file; the task and class names are detected automatically. Assign it to a part and alias; compare the new version with the current one on a sample set (detections, verdict changes); promote or roll back.
8. **Detection viewer ("what is being detected").** Pick any model, run it on the live frame, a stored inspection or an uploaded image. Adjust confidence, IoU and imgsz, filter classes, toggle SAHI slicing, and overlay boxes, keypoints, masks and classifier scores.
9. **Crop tool.**
   - Draw or adjust the part ROI on the full merged canvas (replaces `widget_crop_points`).
   - Define strip and katabu ROIs visually.
   - **Generate crops from a whole image or a batch of stored images**: full ROI strip, per-detection crops (for example 84/128 px around each clip), end strips. Export them to class folders or in YOLO format for retraining.
10. **Calibration wizard.**
    - Camera intrinsics with ChArUco: the capture list shows board coverage and reprojection error.
    - Homography per camera against the template; merged-canvas preview.
    - Save as a versioned profile; set the scale (mm/px) and verify it with the gauge.
    - Uses the board/template generator tools from the legacy notebooks.
11. **Cameras.** Discover devices (IC4 by serial), map them to logical cameras, set exposure, gain and white balance, and view them live.
12. **I/O.** SiO connection state, live input and output bits, test outputs (with confirmation), signal mapping (trigger input; **optional OK/NG/busy outputs**).
13. **Results and analytics.** Filter by part, date, status, reason or inspector; open the raw and annotated images and the full trace. Daily yield, NG Pareto, pitch trend charts (drift detection). CSV export.
14. **System.** Station config, logs, version, disk usage, image retention policy (for example keep NG forever and OK for N days), backup.

### 4.3 MCP server (for agents)

It is built on the official Python `mcp` SDK and reuses the backend service layer, so there is no duplicate logic. It runs over stdio for a local Claude Code / Desktop, with optional streamable HTTP.

| Group | Tools | Safety |
|---|---|---|
| Status | `station_status`, `list_cameras`, `io_state` | read-only |
| Catalogue | `list_parts`, `get_part`, `list_steps` (with param schemas), `list_models`, `get_model_info` | read-only |
| Results | `query_results`, `get_result` (incl. trace), `yield_summary`, `ng_pareto`, `get_image` (thumb/crop) | read-only |
| Analysis | `run_model(image, model, params)`, `run_recipe(image, part, recipe?)`, `replay(part, date_range)` → verdict diff, `generate_crops(...)` | sandbox: never touches PLC/counters/DB results |
| Authoring | `draft_part`, `draft_recipe_change`, `register_model_draft` | creates **drafts only**; a human approves in the UI before release |
| Never exposed | PLC writes, counter edits, deleting results, calibration overwrite | — |

---

## 5. Proposed repository layout

```
AIKENSA_COMPLETE/
├─ AGENTS.md                 # canonical agent/dev guide (architecture, rules, commands)
├─ CLAUDE.md                 # one line: @AGENTS.md  (+ Claude-specific notes)
├─ README.md
├─ PROPOSAL.md               # this document → later docs/adr/
├─ backend/
│  ├─ pyproject.toml  uv.lock
│  ├─ src/aikensa/
│  │  ├─ api/                # FastAPI routers: parts, recipes, models, inspect, results,
│  │  │                      #   calibration, cameras, io, system, ws (preview/events)
│  │  ├─ core/               # settings (pydantic-settings), paths, logging, event bus
│  │  ├─ domain/             # Pydantic schemas: Station, Part, Variant, Recipe, Step, Result, Trace
│  │  ├─ engine/             # pipeline runner, step registry, steps/*.py, verdict, annotate
│  │  ├─ inference/          # model registry, loaders (yolo, sahi), GPU worker, warmup
│  │  ├─ vision/             # undistort, homography, canvas merge, crop, charuco calibration
│  │  ├─ hardware/           # cameras/{ic4,opencv,file}.py  io/{sio,sim}.py  sound.py
│  │  ├─ runtime/            # station state machine, trigger handling, counters
│  │  ├─ storage/            # SQLAlchemy models, repos, image store, mysql outbox, legacy import
│  │  └─ mcp/                # MCP server (tools above)
│  └─ tests/                 # unit tests + golden recipe tests (legacy image replay)
├─ frontend/
│  ├─ package.json  vite.config.ts
│  └─ src/{pages,components,features,api(generated),i18n/{ja,en}}
├─ config/
│  ├─ stations/{7go.yaml,23go.yaml,dev.yaml}
│  ├─ parts/<CUSTOMER>/<VEHICLE>/<PART>.yaml
│  └─ steps/ (optional shared recipe fragments)
├─ plugins/                  # custom `script` steps (escape hatch)
├─ tools/                    # legacy importer, board generator, parity checker
├─ scripts/                  # install.ps1, run.ps1, service.ps1, build.ps1
└─ data/  (gitignored)       # db/, images/, models/, calibration/, logs/
```

---

## 6. Migration and verification strategy

1. **Golden dataset.** Collect `nama` (raw) images with their legacy verdicts and pitch values for every live part from both stations (from `inspection_results/…` and the sample folder `新しいフォルダー (2)`, about 440 images).
2. **Parity tests.** For each ported part, `pytest` replays the golden set and asserts that the verdict matches and the pitches agree within 0.1 mm. Mismatches are reviewed one by one; some will be legacy bugs, and we document each of those.
3. **Legacy data import.** Import about 235k rows from 7GO and about 500k from 23GO into the new schema: parse `str(list)`, split counter events out, set `station_id`. Expose a **MySQL compatibility view or writer** so downstream consumers keep working.
4. **Shadow run.** The new backend runs on a station in `observe` mode: it gets the same trigger, uses a FileCamera or a second capture, writes no PLC output and does not count production. Compare for one to two weeks, then cut over one station at a time.

---

## 7. Phased roadmap

| Phase | Deliverable | Exit criteria |
|---|---|---|
| **0. Foundation** | Repo skeleton, `AGENTS.md`/`CLAUDE.md`, uv + Vite setup, station config, settings/paths, logging, FileCamera + SimIO, CI lint/test scripts | `run.ps1` starts the backend and UI on this PC with simulated hardware |
| **1a. Calibration & merge** (first) | ChArUco intrinsics per camera, homography to the template canvas, versioned calibration profiles, live merged-canvas preview, per-part ROI crop, legacy calibration import; calibration wizard UI | Live merged image of both lab cameras in the browser; crop matches the legacy pipeline on the same inputs |
| **1b. Engine core** | Domain schemas, step registry, about 12 core steps, model registry, trace | Golden parity for 3 representative parts: **808387UA1A** (simple), **828387YA6A** (complex katabu), **82833W090PKENGEN** (MMC CTRPLR) |
| **2. Production runtime + operator UI** | State machine, IC4 and DirectShow drivers, SiO driver, counters, sounds, SQLite + image store, part select / inspection / daily-check screens | Runs end to end with real cameras and the PLC trigger on a station (shadow mode) |
| **3. Engineering tools** | Detection viewer, crop tool, model registry UI, parts/recipe editor with "Test on images", calibration wizard, results and analytics | An engineer adds a new part and model without writing code |
| **4. Full port** | All live parts from both stations, daily check, legacy DB import, MySQL outbox / compatibility | Parity on all golden sets; 7GO and 23GO station configs complete |
| **5. MCP** | MCP server with read, sandbox and draft tools; docs and examples | An agent can answer "why did part X go NG today" and propose a recipe tweak with a replay diff |
| **6. Deployment** | Windows service, kiosk setup, backup / retention, operator and engineer manuals (Japanese) | Shadow-run sign-off, cutover of station 1, then station 2 |

I suggest building **phases 0–1 first** and reviewing them with you before the UI work, because the engine design decides everything else.

---

## 8. AGENTS.md / CLAUDE.md — planned contents

- Project purpose and glossary: 検査 inspection, 日常点検 daily check, 型部 / katabu side marking, 半入れ / hanire half-inserted clip, 完成 / 不良 OK / NG, 梱包 packing, KENGEN, クリップ挿入機 clip insertion machine, PPMS, nama / kekka raw / result image.
- The architecture map (section 3) and module boundaries: the engine never imports hardware; the API never touches the GPU directly.
- Golden rules:
  - No hardcoded part numbers, paths, IPs or widget IDs.
  - Every part is a YAML recipe.
  - BGR inside the pipeline.
  - Copy frames across threads.
  - Never write fake values into results.
  - New behaviour needs a parity or unit test.
- Commands: `uv run pytest`, `uv run aikensa serve --station dev`, `npm run dev`, `scripts/*.ps1`, how to run against FileCamera / SimIO.
- "How to add a part / a step / a model / a station" checklists.
- Windows notes: `python` on PATH may be Inkscape's interpreter, so always use `uv run`; paths go through `core.paths`; Japanese filenames need UTF-8 I/O.
- Safety: never trigger PLC outputs from tests; never commit `.pt` files or credentials.

---

## 9. Open questions — please decide before Phase 0

1. **Front end:** a web UI (React, Edge kiosk) as proposed, or keep a native desktop UI (PySide6)?
2. **PLC outputs:** the legacy app never sends OK/NG to the PLC. Should the new system drive output bits (OK, NG, busy, error)? Which bits?
3. **Central MySQL:** do other systems read `AIKENSAresults.inspection_results`? If yes, we keep writing that table as-is (plus `station_id`) alongside the new schema.
4. **Daily-check gating:** should production be blocked until today's 日常点検 passes?
5. **Scope of parts:** port only parts with results in 2026 (list in §2.1), or also the preview-only and retired ones (5902A509/510, 5819A107, 8462284S00, MMC picking pages 5–8 with the hand classifier)?
6. **KENGEN button mapping:** 7GO's 82832W080PKENGEN button opens the 040P page and vice versa. Is that a bug (23GO is correct)?
7. **Station hardware:** GPU model and driver / CUDA version on each station PC, and whether both stations can move to IC4 cameras.
8. **Git:** may I `git init` `AIKENSA_COMPLETE` (and later push it to a new GitHub repo)? Model checkpoints would live in `data/models` (not in git), or in Git LFS if you prefer.
9. **MCP permissions:** are read, sandbox and draft tools (as in §4.3) the right boundary, or should agents be able to release recipes directly?
10. **UI language:** Japanese primary with an English toggle?
