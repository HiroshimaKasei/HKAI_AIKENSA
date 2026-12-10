# Engineering workflow & settings — design

Status: **reviewed 2026-12-08** — decisions in §9. Extends PROPOSAL.md §3.2 (recipe engine), §4.2 (UI) and §5 (roadmap).
Requirement (user, 2026-12-08): from the UI, without code, an engineer can **add a part**, **add / edit its
pitch specs**, **add detections** (new model checkpoints), and **crop each detected clip into a second
classifier** (e.g. inserted properly / half-inserted). Plus a **Settings page** for all configurable values.

---

## 1. Concepts

| Concept | What it is | Stored |
|---|---|---|
| **Part** (品番) | One inspected product: identity, which canvas region, its recipe, specs, output behaviour | released + draft versions on the station: `data/parts/<PART>/`; shared library in git: `config/parts/<CUSTOMER>/<VEHICLE>/<PART>.yaml` (§1.1) |
| **Recipe** | Ordered pipeline of steps inside the part file (`detect → classify → measure → verdict`) | part file |
| **Spec** | Numbers the steps check: pitch table (nominal ± tolerance), expected clip classes, counts | part file (`specs:`) |
| **Model** | A checkpoint (`.pt`): detector, keypoint/pose, classifier. Immutable, identified by SHA-256 | `data/models/<sha>.pt` + registry DB |
| **Model alias** | Named pointer a recipe uses, e.g. `828387YA6A/clip-detector@current` → sha | registry DB, history kept |
| **Calibration profile** | Intrinsics + homographies + canvas (`default`, `high`, …) | `data/calibration/` |
| **Golden set** | Images with the expected verdict (and optionally expected measurements) for a part | `data/golden/<part>/` |
| **Settings** | Station / machine options edited in the Settings page | station file + local overrides (§6) |

### Part lifecycle

```mermaid
stateDiagram-v2
    [*] --> Draft: new / clone / import legacy
    Draft --> Draft: edit (autosaved)
    Draft --> Tested: "Test on images" + golden set run
    Tested --> Draft: edit invalidates test
    Tested --> Released: Release (golden set passes, or override with reason)
    Released --> Draft: "Edit" creates a new draft version
    Released --> Released: Rollback to an earlier version
    Released --> Disabled: hide from operators
```

* Operators only ever run **Released** versions. A draft never touches production.
* Every release gets a version number and content hash; every inspection result stores the part version
  and the SHA of every model used, so any result can be reproduced.
* Release writes a new immutable version on the station (`data/parts/<PART>/v<N>.yaml`, previous versions kept
  for rollback). Nothing on the line PC needs git or network access.

### 1.1 Station parts vs. the shared library (decided 2026-12-08)

| | Station (`data/parts/`) | Library (`config/parts/`, git) |
|---|---|---|
| Role | What this machine runs — authoritative for production | Baseline shipped with the program (ported legacy parts, templates) and reviewed releases |
| Written by | Part editor (draft → release), on the station | Developer / engineer on an office PC, via a normal git commit |
| Flow in | **Import from library** (new part, or "update to library version" — shown as a diff, then released like any edit) | **Export changes** on the station → a folder / zip of changed part YAMLs with version info → committed from an office PC |

The UI shows per part whether the station version equals, is newer than, or is older than the library version.

---

## 2. Roles and access

| Mode | Who | Can |
|---|---|---|
| **Operator** (default, station start-up) | line operator | inspect, choose part, enter 検査員 / PPMS, daily check, see results |
| **Engineer** | process / quality engineer | everything in Engineering: parts, models, calibration, tests, release |
| **Admin** | system owner | Settings that change hardware / DB / access, restart, backup |

Switching to Engineer / Admin asks for a **PIN** (hash stored in local settings), times out after N minutes
of inactivity and is shown as a coloured header badge. Every change in Engineer / Admin mode is written to an
**audit log** (who, when, what, old → new). No passwords leave the machine.

---

## 3. Workflow A — add a new part (wizard)

`Engineering → Parts → New part` (or **Clone** an existing part — the fastest way for a sister part such
as RH/LH). Each wizard step is also a tab of the part editor afterwards.

| # | Step | What the engineer does | Result in the part file |
|---|---|---|---|
| 1 | **Identity** | 品番, name, customer / vehicle, station(s), variants (RH/LH), packing interval, sounds | `part:` block |
| 2 | **Geometry** | Pick calibration profile; capture a live merged image (or upload one); **drag a box / 4 points** on the canvas for the part ROI; optional rotate / flip; preview the crop at full resolution | `roi:` (canvas px), `profile:` |
| 3 | **Detection** | Pick a detector model (registry) or upload one; map model classes → part meanings (e.g. `0 → clip_white`, `1 → clip_black`); slicing (SAHI) on/off and slice size; confidence; **live result on the crop** with boxes; slider changes are shown instantly | `detect` step |
| 4 | **Second-stage classifier(s)** | §5 — choose which detections are cropped, crop size, classifier model, class → OK/NG meaning, threshold | `crop_classify` step(s) |
| 5 | **End points** | How the strip ends are found: keypoint model / bbox edge / none; sanity limits | `keypoint_point` step |
| 6 | **Pitch** | §4 — pitch table, tolerances, "teach from good parts" | `pitch_chain`, `tolerance_check`, `specs.pitch` |
| 7 | **Checks & verdict** | Expected clip count and class sequence; katabu marker; NG priority order; what NG reason text the operator sees | `verdict` step |
| 8 | **Test** | Run on golden / stored / uploaded images: per-step trace, verdict, measurements; compare with released version | test report |
| 9 | **Release** | Golden set must pass (or override + reason); choose stations; release | version N |

Nothing has to be filled in order: the editor validates continuously and shows which steps are incomplete.
Templates ("clip pitch strip", "clip pitch + katabu", "MMC CTRPLR") pre-fill steps 3–7 with the legacy logic.

---

## 4. Workflow B — pitch specs

The pitch of a part is a chain of points: `[left end, clip 1, clip 2, …, clip n, right end]`
→ segments `[end→c1, c1→c2, …, cn→end]` + optional **total**. Each segment has nominal and tolerance (mm).

**Editor (table + picture):**

| Segment | From → to | Nominal mm | − tol | + tol | Last measured | Status |
|---|---|---|---|---|---|---|
| P1 | left end → clip 1 | 85.0 | 1.5 | 1.5 | 85.3 | OK |
| P2 | clip 1 → clip 2 | 120.0 | 1.5 | 1.5 | 121.7 | NG |
| … | | | | | | |
| Total | left end → right end | 1062.0 | 3.0 | 3.0 | 1063.1 | OK |

* Clicking a row highlights that segment on the crop image (and vice versa).
* **Add / remove clip** inserts or removes a segment; the expected clip count follows automatically.
* **Distance mode** per part: Euclidean or horizontal only (legacy used both).
* **Scale (mm/px):** `auto` from calibration (template square size ÷ px, corrected for part height) or a fixed
  override; a **gauge check** button measures the 日常点検 gauge and shows the error.
* **Teach from good parts:** inspect K known-good parts (or select K stored OK results) → the table proposes
  nominal = mean and shows min / max / σ per segment; the engineer accepts per row. Drawings remain the
  source of truth — teaching only proposes.
* Changing a spec never rewrites old results; results keep the spec version they were judged with.

---

## 5. Workflow C — detections and second-stage classifiers

### 5.1 Add a model (Model registry)

**Design (decided 2026-12-08).** A recipe declares *model slots* by name, each with a task and an alias
(`models: {hanire: {alias: 828387YA6A/hanire@current, task: classify}}`); its steps use the slot name. Linking a
new or updated model therefore **moves the alias**. It never edits the recipe. The checkpoint store is
immutable and content-addressed (SHA-256); the alias keeps its history (since / until / note). A rollback
points the alias back. Every inspection trace records the SHA of each model it used. Alternatives that were
rejected:

- Writing file paths into recipes would turn every model update into a recipe change, a `git` conflict and a
  re-release of the part.
- Separate "model settings" pages per model type: the slot's task already tells the recipe steps what to do.

The flow, all built (Models page, tab 取り込み・割り当て; API `POST /api/models/import`, `POST /api/models/assign`,
`GET /api/models/alias`, `GET /api/models/all`):

1. **Import `.pt`.** The upload is checked before it is stored: it must be an ultralytics checkpoint that
   loads, and missing training-only modules get the compat copy. The task (detect / segment / classify / pose),
   class id → name, keypoint shape and training size are read from it. Importing the same file twice is
   recognised by its SHA-256. An imported model is not used by anything yet.
2. **Pick the slot.** Choose the part and one of its model slots. A slot whose alias does not exist yet is a new
   slot, e.g. `5902A509/end_kp@current` before the keypoint model is trained.
3. **Check (dry run).** These checks run automatically:
   - The **task** must match the slot; a mismatch blocks linking, even with force.
   - The model must load; missing modules block linking.
   - Every **class id / name the recipe uses with that slot** must exist in the model (`keep_classes`,
     `clip_class`, `select.classes`, the crop classifier's `classes`, `class_sequence_check`). A missing class
     is a warning: the engineer must confirm (`force`), e.g. because the recipe will be changed to the new
     classes next.
4. **Link** with a note, such as "retrained 2026-12, fewer false detections". The next inspection uses the
   new model, because the Inspector resolves aliases on every run.
5. **History / rollback.** The slot shows its earlier checkpoints with their period and note. 「この版に戻す」
   links an earlier one again; it goes through the same checks.

New part types and new slots are added in the part editor (Phase 1c / 3): a slot is a `models:` entry plus the
steps that use it. The Models page then fills the slot.

**Still to build (Phase 3):**

- **Compare on samples:** before linking, run the current and the new model on stored images and show the
  detection / class / verdict changes per image. The engineering screens are where `@candidate` aliases come in.
- **Re-run golden sets** of every part that uses the alias before a link is confirmed.
- **Distribution:** `data/models` is local to each PC and not in git (checkpoints are large). Plan: a shared
  network folder or `aikensa models import <folder>` that imports the files and the same aliases on each
  station.

**Updating the old models.** The legacy checkpoints were imported with `models import-legacy`. They stay
reproducible by SHA. A retrained model replaces one through this same flow, slot by slot, and the history
keeps the legacy model as the rollback target.

### 5.2 `crop_classify` step (detect → crop → classify)

```yaml
- id: hanire
  step: crop_classify
  source: clips                 # output of a detection step
  select: { classes: [clip_white, clip_black] }   # or: all / first / last / outermost_katabu_side
  crop:
    mode: bbox_expand           # bbox_expand | fixed_around_center
    expand: 0.25                # +25 % of the box on each side   (fixed: size_mm: [12, 12])
    square: true
    resize: 128                 # classifier input size
  model: 828387YA6A/hanire@current
  classes:                      # classifier class -> meaning
    inserted: OK
    half_inserted: NG
  min_confidence: 0.80
  below_confidence: hanire_2nd  # NG | OK | recheck | <id of another step> (configurable per step)
  ng_reason: 半入れ
  save_crops: ng_and_uncertain  # none | ng_and_uncertain | all  -> dataset collection

- id: hanire_2nd                # second opinion: only gets the clips the first step was unsure about
  step: crop_classify
  source: hanire.uncertain
  crop: { mode: fixed_around_center, size_mm: [14, 14], resize: 224 }   # e.g. larger context, bigger model
  model: 828387YA6A/hanire-large@current
  classes: { inserted: OK, half_inserted: NG }
  min_confidence: 0.70
  below_confidence: recheck     # last stage: operator confirms on screen (logged with 検査員 ID)
  ng_reason: 半入れ
```

**Uncertain results are configurable per step and can be multi-stage** (decided 2026-12-08):

* `below_confidence` of each `crop_classify` step is `NG` (default — safe), `OK`, `recheck`, or the id of another
  classifier step that gets only the uncertain crops (a cascade of any length, validated to end in
  NG / OK / recheck and to contain no loops).
* `recheck` shows the operator the clip crop(s) with the model's guess; the operator's OK/NG is stored with the
  inspector ID and the crop, and also goes to the dataset folder as a labelled example.
* The trace and detection viewer show the whole path of each clip (step 1 uncertain 0.62 → step 2 NG 0.91).
* Different classifiers can also run on the same detections independently (e.g. hanire and katabu flip), each
  its own step; the verdict step combines them with the NG priority order.
* The **detection viewer** shows every crop with the classifier's label and confidence; clicking a crop opens
  the source image at that clip.
* **Dataset collection:** saved crops land in `data/datasets/<part>/<step>/<predicted_class>/` with metadata;
  an engineer can relabel them in the UI (move to the right class). Training itself stays outside the app at
  first (Ultralytics); the trained `.pt` comes back through §5.1. In-app training is a later option.

---

### 5.3 Windows (sub-crops) of the part image — 切り出しツール

**Legacy (7GO, 828387YA6A 型部 / katabu).** The part registry gives each katabu part a `katabu_crop:
[x, y, w, h, w_out, h_out]` (widget 41: `[5350, 70, 480, 240, 480, 240]`, 42: `[560, 70, 480, 240, …]`;
parts without one fall back to the hard-coded `[4800, 360, 320, 160, 320, 160]` / `[620, …]`). The
inspection thread cuts that window from the planarised part image (`frameCrop`: slice, then resize to
`w_out × h_out`), runs the katabu YOLO model (`conf 0.3, iou 0.5`) on the window only, and the part check
measures clip → marking inside it (`marker_pitch`). The end keypoint model likewise sees only a left / right
strip of `keypoint_crop_px` (1260 / 1360 px). Small windows make small objects large for the model and keep
look-alikes elsewhere on the part out of it.

**Here.** Any step can look at a window of the part image with `roi:` (engine `regions.Region`):

```yaml
pipeline:
  - { id: katabu_det, step: detect_yolo, model: katabu, roi: { rect: [5350, 70, 480, 240] }, conf: 0.3, iou: 0.5 }
  - { id: end, step: keypoint_point, model: end_kp, roi: { strip: left, px: 1260 } }
variants:
  LH:
    steps:
      katabu_det: { roi: { rect: [560, 70, 480, 240] } }   # another window for one variant
```

* `rect: [x, y, w, h]` in **part-image px** (after the canvas crop / warp); `strip: left|right` + `px`;
  optional `pad` (constant border). Results come back in part-image coordinates (the step shifts them), so
  later steps and the annotation never see window coordinates. Legacy's resize (`w_out × h_out`) was always
  1:1 for these parts and is not ported; the model's own `imgsz` does the scaling.
* `crop_classify` is the other kind of sub-crop: a small square around **each detection** of another step
  (`crop: { size: 128 }`), see §5.2.
* **Per PC:** the part file holds the value; a machine whose camera / template sits a little differently
  stores its own rectangle in `data/settings/<station>/parts/<file>.yaml` (`regions:`), which wins.

**日常点検 uses the same mechanism:** the gauge file cuts ONE crop of the canvas and ① ② ③ are windows of the
gauge step (left / centre / right). The crop, its rotation and the scale are one per-PC value for every position
(saved under the key `*`), each window its own; a crop too small for a window is refused.

**On the 検査 screen** the live view is the selected part's crop only (as legacy), streamed by
`/ws/production/live`, which merges the cameras straight onto the part image; each rectangle window (型部 …) has
a small live view under it at its own resolution, and the frames of all windows can be drawn on the crop (switch
検査範囲の枠を表示). After an inspection the result stays for the part's result time, then the live view returns.

**切り出しツール (`/engineering/crop`)** is where windows are designed:
pick the part and the image (live canvas or a saved merged canvas), see every step's window on the part
image (rect, strips, "around each detection"), click / type to move or resize a rectangle, and **Test**:
the recipe runs up to that step on the window being tried (`POST /api/parts/{id}/regions/{step}/test`,
`runner.run(until=…)`, nothing stored) and the window comes back with the model's boxes / points and
confidences. Then **Save on this PC**, or copy the `roi:` line shown for the part file (all variants or one
variant). Adding a window to a step that has none, and editing strips, is done in the part file (Phase 1c
part editor will do it on screen).

## 6. Settings page

### 6.1 Where settings live

| Layer | File | Edited by | Holds |
|---|---|---|---|
| Built-in defaults | Pydantic models in code | developers | safe defaults |
| **Station file** | `config/stations/<id>.yaml` (git) | developer / admin via PR | hardware topology: cameras + serials, I/O driver + address, which parts |
| **Local overrides** | `data/settings/local.yaml` (machine) | **Settings page** | tunable values: exposure, gain, WB, debounce, retention, sounds, language, thresholds |
| Access | `data/settings/access.yaml` (machine, never exported) | Settings → Access | salted PIN hashes per role, timeout |
| Secrets | `.env` / environment | admin, manually | MySQL host/user/password |

Loaded as defaults ← station file ← local overrides, validated by the same schema. The page shows, per value,
**where it comes from** (default / station / local), a **reset to station value** button, and an
**export overrides as YAML** button so a tuned machine can be committed back to its station file.

Each setting declares how it applies: **live** (exposure, gain, sounds, thresholds), **reconnect** (camera /
I/O parameters — the driver reopens), or **restart** (camera list, driver type, port). The page groups changes
and asks once: "apply now (restart the station runtime ~5 s)?". Every change goes to the audit log.

### 6.2 Sections

| Section | Settings | Apply |
|---|---|---|
| **General** | station name, UI language, theme, operator screen layout, idle timeout of Engineer mode | live |
| **Cameras** (per camera, with live preview) | exposure, gain, white balance (+ "auto once"), frame rate, rotate 180°, test snapshot; serial and driver shown read-only (station file) | reconnect |
| **I/O / PLC** | trigger input bit, debounce, poll interval, output bits OK/NG/busy/error (+ pulse length), live bit monitor, test outputs (Admin only, explicit confirm) | reconnect |
| **Calibration** | intrinsic board, template board (dictionary, squares, printed size), canvas, profiles list, thresholds; links to the calibration wizard | live (re-validates profiles) |
| **Inspection** | default calibration profile, image saving (raw / annotated, OK / NG), retention days (OK / NG), packing prompt, sounds (OK / NG / packing), recheck behaviour | live |
| **Inference** | device (GPU / CPU), half precision, warm-up at start, max batch | restart |
| **Database** | local DB path (read-only), MySQL mirror on/off, outbox status, retry now; credentials shown as "set / not set" only | live |
| **Access** | change Engineer / Admin PIN, timeout, audit log viewer | live |
| **System** | version, disk usage, logs (download), backup / restore of `config` + `data/settings` + calibration, auto-start status | — |

---

## 7. Screen map

```
Operator:     Inspect (part select, counters, last result, live view) · Results · Daily check (日常点検)
Engineering:  Setup (セットアップ: onboarding checklist of this PC, see below)
              Parts (list, new/clone, editor tabs = wizard steps 1–9, history/diff)
              Models (状態 per part, registry, compare, promote/rollback) · Datasets (crops, relabel)
              Detection viewer (one image: live / saved canvas / file → trace per step, nothing stored;
              AIモデルの設定: image size + confidence per AI step, try unsaved → save into the part file;
              later also any stored result) · Calibration (wizard, merged preview, ROI)
Settings:     sections of §6.2 (カメラ tab: roles, live view, fps, rotation, full-resolution snapshot,
              driver details — the separate Cameras page was merged into it on 2026-12-10)
System:       status, I/O, logs
```

**Onboarding a new station PC (セットアップ page, `/engineering/setup`, `GET /api/setup`)** — in this order,
each step's state read from the PC, each with a link to where it is done:

1. **Install** — `scripts\setup.ps1`; the GPU must run (`aikensa ml check`; without it inspection is slow).
2. **Cameras** — 設定 → カメラ: which serial is camera 1 / camera 2, 180° rotation, fps; both running.
3. **Lens calibration** — per camera (キャリブレーション → 1).
4. **Homography** — both cameras onto the canvas, for every profile the station's parts use (→ 2).
5. **Parts** — import parts + models (品番・レシピ管理 → エクスポート / インポート); every part's AI models
   must be ready (`GET /api/part-status`: registered, loads, right task, every class id / name the recipe uses;
   モデル管理 → 品番ごとの状態; 品番選択 cards say AIモデル未準備); adjust each part's crop (設定 → 検査領域; only
   advised — the part file's crop may already fit); check detections on the 検出ビューア
   (`POST /api/parts/{id}/test`, a sandbox: no results, counters, PLC or MySQL).

---

## 8. Build order (fits the roadmap)

1. **Phase 1a (now):** calibration + merge + merged-canvas preview; ROI crop API (needed by Geometry step).
2. **Phase 1b:** recipe schema (`detect`, `crop_classify`, `keypoint_point`, `pitch_chain`, `tolerance_check`,
   `verdict`), model registry (backend), trace; 3 legacy parts ported with golden parity.
3. **Phase 1c (pulled forward from Phase 3):** Settings page with layered settings + audit log; Parts list and
   part editor (Identity, Geometry, Detection, Classifier, Pitch, Test, Release); model upload / alias.
4. Phase 2: operator inspection flow + PLC; then remaining editor features (teach-from-good-parts, datasets,
   model compare, PIN roles).

## 9. Review decisions (2026-12-08)

| # | Question | Decision |
|---|---|---|
| 1 | Where do released parts live? | **Machine-local** (`data/parts/`, versioned, rollback) + **export changes** for git from an office PC; `config/parts/` is the shared library (§1.1) |
| 2 | Access control | **PIN per role** (Engineer, Admin), idle timeout, audit log |
| 3 | Uncertain classifier result | **Configurable per step, can be multi-stage** (cascade to another classifier, ending in NG / OK / recheck) (§5.2) |
| 4 | Training in the app | **Later; outside first** — app collects and relabels crops, training runs in Ultralytics, the `.pt` comes back via the model registry |
