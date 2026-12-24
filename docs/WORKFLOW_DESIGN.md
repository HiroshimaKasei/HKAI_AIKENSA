# Engineering workflow & settings — design

Status: **reviewed 2026-12-08** — decisions in §9. **2026-12-10:** §1.2 (part values in the part file: **built**);
§3.2 クリップ構成 editor and §5.4 checks per clip, compounded: **built** (build order §3.5 steps 2–3; deviations in
§3.6). Not built yet: the rest of §3 (replay test, 判定 tab, 履歴).
**Changed since (2026-12-22, branch `universal`):** parts are per PC and not in git (§1.1 is history); one password instead of a
PIN per role (§2); 1–8 cameras in camera sets; PLC protocols and functions on 設定 → PLC入力; several parts with one press in the
検査ビルダー (UNIVERSAL_PLAN.md §8). Extends PROPOSAL.md §3.2 (recipe engine), §4.2 (UI) and §5 (roadmap).
Requirement (user, 2026-12-08): from the UI, without code, an engineer can **add a part**, **add / edit its
pitch specs**, **add detections** (new model checkpoints), and **crop each detected clip into a second
classifier** (e.g. inserted properly / half-inserted). Plus a **Settings page** for all configurable values.

---

## 1. Concepts

| Concept | What it is | Stored |
|---|---|---|
| **Part** (品番) | One inspected product: identity, which canvas region, its recipe, specs, output behaviour | on this PC: `data/parts/<CUSTOMER>/<VEHICLE>/<PART>.yaml` (not in git) |
| **Recipe** | Ordered pipeline of steps inside the part file (`detect → classify → measure → verdict`) | part file |
| **Spec** | Numbers the steps check: pitch table (nominal ± tolerance), expected clip classes, counts | part file (`specs:`) |
| **Model** | A checkpoint (`.pt`): detector, keypoint/pose, classifier. Immutable, identified by SHA-256 | `data/models/<sha>.pt` + registry DB |
| **Model alias** | Named pointer a recipe uses, e.g. `828387YA6A/clip-detector@current` → sha | registry DB, history kept |
| **Calibration profile** | Lens calibration per camera; canvas + homographies per **camera set** (カメラ構成) of the same name. `default` = the main set; an old `high` is read as `default` | `data/calibration/<station>/` |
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

### 1.1 Station parts vs. the shared library (decided 2026-12-08, replaced 2026-12-11)

> **Replaced:** there is no part library in git any more. Parts are only on the PC (`data/parts/`) and move with part packages
> (.zip) or アセット管理. In git: `config/builtin_parts/` (the 日常点検 gauge) and `config/part_templates/`. The table shows the
> first plan.

| | Station (`data/parts/`) | Library (`config/parts/`, git) |
|---|---|---|
| Role | What this machine runs — authoritative for production | Baseline shipped with the program (ported legacy parts, templates) and reviewed releases |
| Written by | Part editor (draft → release), on the station | Developer / engineer on an office PC, via a normal git commit |
| Flow in | **Import from library** (new part, or "update to library version" — shown as a diff, then released like any edit) | **Export changes** on the station → a folder / zip of changed part YAMLs with version info → committed from an office PC |

The UI shows per part whether the station version equals, is newer than, or is older than the library version.

### 1.2 Where a part's values live (2026-12-10; built)

User (2026-12-10): "the katabu crop and the part crop should live in the parts and recipe so the adjustment is
more simple. The setting could be made only for the daily inspection."

| Value | Until now | Proposed |
|---|---|---|
| Part crop on the canvas (rectangle / 4 corners / rotation) | part file + per-PC override | **part file** `image:` (built; `image.rotation`) |
| Windows of the part image (型部 rect, end strips) | part file + per-PC override | **part file** step `roi:` (built: rect) |
| mm / px | part file + per-PC override | **part file** `mm_per_px` (built) |
| 備考 (note) of an AI step | — | **part file** step `note:` (built; AIモデルの設定 table) |
| Judging / displayed tolerance (−/+) | part file + per-PC override | **part file** `spec` / step `tol_minus`, `display_tol` (built) |
| 拘束 / 梱包 interval, result time | part file + per-PC override | **part file** `operator:` (built; `every: 0` = off) |
| 検査タイマー (on / off, seconds) | — | **part file** `operator.timer` (built 2026-12-15, off by default; §3.10) |
| Nominal pitch, AI image size / confidence | part file | part file (unchanged) |
| **日常点検**: crop, windows ① ② ③, scale | per PC | **per PC (unchanged)**: the gauge lies where each machine's jig leaves room |
| Cameras, lens / homography, PLC timing, MySQL | per PC | per PC (unchanged) |

* **Why this holds:** after calibration the canvas *is* the printed template board (fixed mm per px), the same on
  every machine with the same board (UNIVERSAL_PLAN.md §3.1: 2 cameras = A1, a row of 3–8 = the long boards). A crop is a place on the jig, not a property of the PC. One value, one place to look, one
  undo history, and a part package / git carries everything.
* **Cost:** 2号機 and 3号機 run the same part files, so one crop must fit both machines: draw it with a margin
  and check on each PC with the 検出ビューア. If a machine needs a different crop, its calibration is off: fix
  the calibration, not the crop.
* **How a save works** (same mechanism as nominal / AI settings today): the part file's lines are edited in place
  (comments kept), the old file goes to `data/part_history/<file>/`, 元に戻す restores it. **Variant-aware:** a value
  is written into `variants.<V>` when that variant already has its own value, otherwise into the base. The screen
  says which: 「全バリエーション」 / 「LH のみ」; a switch makes a value variant-only.
* **Migration:** per-PC values that still exist for a production part are listed on its page with
  「品番ファイルへ移す」 / 「破棄」. Until then they keep applying, so nothing changes without the engineer
  seeing it. On this lab PC there are none (only `GAUGE_100MM`).
  The 日常点検 crop / windows stay per PC (日常点検 → 位置の調整).
* **Git:** since 2026-12-11 part files are not in git: they live in `data/parts/` of each PC, so a part-file
  edit never blocks `update.ps1`. Parts move between PCs only as part packages (.zip); a new PC starts empty.
  (Before, an edit left `config/parts` changed and `update.ps1` refused to fast-forward.)

---

## 2. Roles and access

> **As built 2026-12-22:** one password for all engineering pages (設定 → ロック, エンジニアモード), no roles, no audit log. Its hash
> is in `data/settings/engineering.yaml`; unlocked per browser; locks after 15 min without mouse / keyboard (0–480, set there) and
> at every restart; no password = open. The server decides (`api/lock_gate.py`: a list of what a worker needs, everything else is
> refused). The table shows the first plan.

| Mode | Who | Can |
|---|---|---|
| **Operator** (default, station start-up) | line operator | inspect, choose part, enter 検査員 / PPMS, daily check, see results |
| **Engineer** | process / quality engineer | everything in Engineering: parts, models, calibration, tests, release |
| **Admin** | system owner | Settings that change hardware / DB / access, restart, backup |

Switching to Engineer / Admin asks for a **PIN** (hash stored in local settings), times out after N minutes
of inactivity and is shown as a coloured header badge. Every change in Engineer / Admin mode is written to an
**audit log** (who, when, what, old → new). No passwords leave the machine.

---

## 3. Workflow A — adjust a part, add a new part (proposed 2026-12-10)

### 3.1 The part page (品番・レシピ管理 → part)

One page per part file. Its tabs follow the order an adjustment is usually made. Every tab has the same bar:

**試す** (run on an image with the unsaved changes) · **差分** (the part-file lines that will change) ·
**保存** (into the part file, with a backup) · **元に戻す** (the last saved change) · **破棄**.

| Tab | What is edited | Today |
|---|---|---|
| 概要 | identity, picture, variants, status (models ready, 下書き / 公開), 拘束 / 梱包, sounds, result time | partly (picture, prompts) |
| 切り出し | the part crop on the canvas, then the windows on the part image (型部 rect, end strips), each with 試す (the model's boxes inside the window) | **built** (§5.6: section 領域・ウィンドウ, with window checks) |
| **クリップ構成** | the clip chain: count, type (clip id) per position, pitches + tolerances, checks per clip (§5.4) | pitch table only |
| AIモデル | model slots, status, image size / confidence | done (InferenceSettingsCard) |
| 判定 | verdict rules in priority order, reason code per rule (from `reasons.yaml`), step on / off. First line, fixed: 「部品が見つからない → 製品認識不良」 (below) | file only |
| テスト | replay on stored images (§3.3) | CLI `parts replay` only |
| 履歴 | every saved version with its diff; restore any | undo of the last change only |

**The first check of every part (built 2026-12-15, `engine/runner.py`, not in the part file):** when an end of the main
pitch chain is not found, or no detection / keypoint / segmentation step finds anything, the reason is `PART_NOT_FOUND`,
whatever the part's own rules say first. It changes the reason of a result that is not OK, never the status. Order:
`STEP_ERROR` → this check → the part's rules. Not for the 日常点検 gauge. Switched-off steps do not count. There is no
判定 tab yet; until then `get_part_settings` (summary, `verdict_first`) and `decided_by` of each result show it.

### 3.2 クリップ構成 — the clip chain editor

The part image with the chain drawn on it (end — C1 — C2 … Cn — 型部), and under it one column per clip:

```
            End   C1         C2         C3         C4    …   型部
 種類 (id)        CLIPWHITE  CLIPWHITE  CLIPBROWN  CLIPWHITE        ← dropdown: the detector's class names
 ピッチ       14 ─┴── 132 ───┴── 133 ───┴── 133 ───┴ …        20     ← nominal, − / + tol, displayed tol
 検査  半入れ       ☑          ☑          ☐          ☑              ← one row per check (§5.4)
       反転         ☐          ☐          ☐          ☐   …   ☑
 測定 (試す)        131.8 ✓    133.4 ✓    …                         ← last 試す, per clip / segment
```

Operations (each updates every array of the part file together, so they can never disagree):

* **クリップを追加** after Cx (or before C1): splits the segment after Cx in two. With a 試す image loaded the new
  nominals are the measured values; otherwise the segment is split in half. Tolerances are copied from the split
  segment. `clip_ids`, `pitch`, `tolerance`, `tol_minus`, `display_tol` each get the new entry at the right index;
  check rows get a new column (unticked).
* **クリップを削除**: merges its two segments (nominal = sum, tolerance = the larger, flagged for review).
* **種類を変更**: sets `clip_ids[i]` (class names since 2026-12-22, `by: name`; ids only in drafts from a template). If that class is not in the chain's `keep_classes`, it is added; otherwise the
  clip would be filtered out before the check.
* **測定しない区間** (legacy `exclude_inner`): a toggle per segment.
* **画像から教える** (teach): run the recipe on a good part (live / saved / file). The table proposes count, types
  and measured pitches; the engineer accepts per column, then types the drawing values. The drawing stays the
  source of truth; teaching only proposes.
* **Variants:** LH is RH mirrored. The editor shows each variant's own chain (positions from the left, as
  sorted) and writes the variant's values under `variants.<V>`.
* Save is refused if `parts check` fails on the result (same as the nominal save today).

### 3.3 Test before saving

* **One image:** the 検出ビューア trace with the unsaved changes. Today this works for AI settings
  (`POST /api/parts/{id}/test?values=`); it is extended to a whole patch of the part file.
* **Replay:** the last N stored inspections of this part (their nama images) run with the saved recipe and the
  changed one, side by side: 「50 件中 3 件の判定が変わる: OK→NG 2, NG→OK 1」, with the images. An NG→OK
  change needs a look before saving. Nothing is stored, no counters, PLC or MySQL.

### 3.4 Workflow A2 — a new part (新規品番)

品番・レシピ管理 → 新規. A new part starts as a **下書き (draft)**: it is not on 品番選択 and writes no results until
**公開**. In the part file: `status: draft | released`. The default is released, so existing files are unchanged.

| # | Step | Where | Done when |
|---|---|---|---|
| 1 | Start from: **copy** of an existing part (sister part, RH↔LH, same family; recommended) or a **template**: クリップピッチ / クリップピッチ + 型部 / クリップ挿入機 (clip→clip). Templates are part files in `config/part_templates/` (in git; parts themselves are per PC since 2026-12-11) with the legacy logic (steps, verdict, reasons) and an empty spec | 新規 dialog | file created |
| 2 | 品番, name ja / en, customer, vehicle (= folder), **variants** (§3.4.1), stations | 概要 / バリエーション | required fields set |
| 3 | Images of the new part on this machine: OK samples, NG samples if any | データ収集 → `data/datasets/<品番>/` | ≥ 1 image |
| 4 | Part crop on the canvas | 切り出し | crop set |
| 5 | Models: the template's slots (clip detector, end keypoint, 型部, classifiers) → link or import a `.pt` (class ids checked). An unneeded slot turns its step off | AIモデル / モデル管理 | every used slot ready |
| 6 | Clip chain: 画像から教える → drawing values + tolerances | クリップ構成 | count + pitches set |
| 7 | Windows (型部, end strips) with 試す; checks per clip (§5.4) | 切り出し / クリップ構成 | windows inside the crop |
| 8 | Image size / confidence | AIモデル | — |
| 9 | Verdict order (preset by the template), 拘束 / 梱包, sounds, result time | 判定 / 概要 | — |
| 10 | Test on the collected images: every OK sample passes, every NG sample fails with the expected reason (the file name prefix `OK_` / `NG_` from データ収集 says which) | テスト | all as expected, or override + reason |
| 11 | **公開**: the part appears on 品番選択 of its stations | 概要 | — |

The 概要 tab shows this list as a checklist (same style as the セットアップ page); steps can be done in any order.
A model can be trained later: the draft just stays unpublished.

**As built (2026-12-14)** — `engine/new_part.py`, `api/routes/new_part.py`, UI `NewPartModal` + `PartDraftCard`:
- 新規 next to the part on 品番・レシピ管理. **Copy** of a part (a variant is merged into the base; not copied:
  `legacy`, `thumbnail`, `status`) or a **template** (`config/part_templates/templates.yaml`: clip_pitch_ends,
  clip_pitch_katabu, clip_to_clip; `__PART__` in an alias becomes the file id). The file gets `status: draft`.
- Models of a copy: **own** (default) = new aliases `<file>/<role>@current` linked to the source's current model, or
  **share** = the source's aliases. A template has its own aliases and no models.
- The checklist is on the 基本 tab: identity, images (データ収集 `OK_` / `NG_` files of this part), crop / scale / clips
  (compared with the copy made at creation, `part_history/<file>/created/`), models, test. Publish is refused while the
  file is invalid or a model is not ready; the other items only warn. Test = up to 40 newest images, RECHECK = NG;
  marked stale when the part file changed after it.
- A draft is refused by 品番選択 / select (409) and by the trigger (reason `draft`), hidden from 品番選択 and from the
  セットアップ parts step. Variants added to a draft are drafts too (status is file level).
- 公開 = `set_values(status: None)` (undo returns to draft). 下書きを削除 moves the file + pictures to
  `part_history/<file>/deleted/`. Not yet: stations per part, the 判定 step (9) as its own item.

#### 3.4.1 Variants (バリエーション)

**What a variant is:** variants are not detected. A part file is one **family** of part numbers that share one
inspection (same steps, same model slots, same verdict rules); each variant is one part number of it and lists only
what differs from the base: part number, name, side (LH / RH), nominal pitches / tolerances, clip types, mm/px, a
model of its own (e.g. 6582X7UX0A: UJ0A has its own end-keypoint model), step settings (confidence, image size,
windows), 拘束 / 梱包. The ported files group the part numbers the legacy apps ran with one code path. A part that
needs other steps or checks is its own part file, not a variant.

**Editing them (新規 and the part page, バリエーション tab):** the engineer decides the grouping.

| Action | What it does |
|---|---|
| 追加 | new variant: id (e.g. `LH`, `090P`, `UA0A_RH`), part number, name ja / en, side; starts as a copy of the base or of another variant (「〇〇 をコピー」) |
| 編集 | id, part number, name, side; a table of the values this variant overrides, each with 「基本に戻す」 (drop the override) |
| 削除 | removes the variant (refused while it is the only one, or while it has results today: confirm) |
| 分ける | moves a variant into a new part file of its own (it then gets its own steps) |
| 並べ替え | order on 品番選択 and in the switch |

Rules: ids and part numbers are unique on the PC; a variant is saved only if it compiles (same checks as every save:
backup, diff, 元に戻す); results and MySQL rows use the variant's part number, so renaming an id keeps history
(the recipe id in old results stays readable).

### 3.5 Build order (proposal)

1. Part values into the part file (§1.2) + migration of per-PC values; 日常点検 stays per PC.
2. Part-file patch engine: list edits (insert / remove an index in every spec array), diff, 試す with a patch.
3. クリップ構成 editor (add / remove / type / teach), positions for checks (§5.4).
4. Replay test against stored inspections.
5. New part: draft status, copy / template, checklist.
6. 判定 tab, 履歴 with diff.

### 3.6 As built (2026-12-10): クリップ構成 + checks per clip

Code: `engine/clip_chain.py` (reads the chain, applies operations to the part-file text in memory, verifies, saves),
`engine/part_edit.py` (line edits: insert / remove a step, a verdict rule, a model slot), API
`GET|PUT /api/parts/{id}/clip-chain`, `POST …/clip-chain/preview` (chain after the edits + diff), `POST
…/clip-chain/test` (試す with the unsaved edits), undo = `POST …/nominal/undo`. UI: `ClipChainCard` on 品番・レシピ管理.

* **Edits are operations** (`add_clip`, `remove_clip`, `set_type`, `exclude`, `nominal`, `teach`, `positions`,
  `add_check`, `remove_check`, `enable_check`, `set_classes`), applied in order to the file text and saved as one
  change (`set_classes` = a check's class → OK / NG, written for every variant: the model slot is shared). A
  switch flipped back (測定しない, on / off) cancels out in the draft; nothing left out = no `exclude_inner` key.
* **Layout (2026-12-10, after the first try):** one grid that scrolls sideways as a whole: the chain row (ends,
  clips, segments), then one row per check with its tick box straight under each clip. Above it 検査の流れ
  (クリップ → hanire → 「hanire OK なら」 → flip …). A check row says in words which clips it looks at, its NG
  reason (text, not code) and 無効 when `enabled: false`. Clicking it opens the check's panel: on / off, what it
  does (crop, model, class → OK / NG), which clips (quick buttons), when unsure, NG reason, the checks after it and
  「OK だったクリップをさらに別の検査で見る」 / 「NG だったクリップを別のモデルで判定し直す」 (the add dialog opens
  with the parent and outcome filled in). A refused edit names the change in words (「3 番目の変更 (測定しない区間)」). Every list of the pitch
  table (nominal, − / + tolerances, displayed tolerances), `clip_ids`, `exclude_inner`, a numeric `count_check`
  expect and the check positions move together. A save is refused unless every variant still compiles and the
  variants outside the change are unchanged.
* **A class out of the part (2026-12-22):** `drop_class {type}` removes every clip of the class (as `remove_clip`: the
  pitches around it become one, flagged), then takes it out of the filters and the checks limited to it. A filter that kept only
  this class and whose rule is "nothing found = NG" (`empty(holes)`) is switched off with its rule. While the detector still
  finds the class it is left out (`drop_classes`). What is switched off is shown with its reasons (`switched_off`). Refused: a part
  where anything else is a wrong clip, as long as the detector finds the class; markings, the only class, variants with it at different clips.
* **Detected item (2026-12-15):** `set_class {type}` makes every clip one class of the detector: expected types,
  the chain's `keep_classes`, the "anything else is a wrong clip" filter, and it takes classes the model does not
  have out of the other filters on the detections. `set_class` without a type only takes those out. `set_type` (one
  clip) removes them too; before, it only added the new class, so a copied part kept the source's class and could
  not be published. `stale_classes` in the API lists them (red notice with the repair button).
* **Where it is written:** the lists are edited where they live. The change applies to every variant that shares
  this variant's nominal list (else this variant only); the 「<V> だけに保存」 switch makes it this variant's own copy.
* **Derived values are flagged:** a split segment gets half the nominal (tolerances copied), a joined one the sum
  (the larger tolerance), TOTAL follows the change of the measured sum. The editor marks them yellow until edited.
* **Teach** puts the clip count, the detected types and the measured values of one 試す into the draft (after a
  confirm); nothing is saved until 保存.
* **Deviation — reason per check:** not a `reason:` field on the step. 「検査を追加」 writes the step **and** a verdict
  rule `ng(<check>) → reason` (plus `recheck(<check>)` when unsure = 再確認) after the parent's / the other checks'
  rules, so the 判定 order stays in one list. 「削除」 removes the step and its own rules (refused if a rule also uses
  other steps, or another check runs after it).
* **Deviation — quick buttons:** 全部 / なし / 先頭 / 最後 / 両端以外 instead of 型部側 / 型部側以外: which end is the
  型部 side cannot be derived from the file (828XXW0X0P/090P: the 型部 window is at the right, its yellow 型部 clip
  first).
* **Positions after an edit** are explicit clip numbers (no −1). A check on every clip (no `positions`) keeps covering
  clips added later; a check with positions leaves a new clip unticked.
* **New checks go into the base pipeline** (every variant); refused when a variant has its own verdict list.
* **Wrong clip count:** a check with `positions` is skipped when a `class_sequence_check` / `count_check` on the
  same chain expects another count (trace: `skipped: count`); a check on every clip still runs (legacy).
* **Compound:** `source: <check>.ok | .ng` (only the clips that check found OK / NG, after its second opinions);
  `parts check` refuses one before its parent or before the parent's `.uncertain` stages.
* **Per-PC leftovers:** an old per-PC tolerance list that no longer has the file's length (a clip was added) is
  ignored and logged.
* **Markings:** shown and edited in the マーキング row (§3.9).

### 3.7 Clip heights (built 2026-12-14)

Some parts (NISSAN 658207LE0A, legacy 7GO) also judge each clip's **height**: a keypoint (pose) model on a crop
around each detected clip finds one point, and its distance (mm, vertical) from a reference is a value per clip.

* **Engine** (`clip_keypoint_offset`, `engine/steps.py`): crop = clip box ± `pad` px (cut at the image edge), the
  pose model on the crop, keypoint `keypoint` of instance `instance`. `reference` = where it is measured from:
  `crop_centre` (middle of the padded crop, legacy; it moves when the crop is cut off — kept for 658207LE0A
  parity), `box_centre` (middle of the clip box; the default for new parts), `keypoint` (a second keypoint
  `ref_keypoint`, e.g. the seal surface). No keypoint = no value = that column NG. The output carries, per clip, the
  crop, the clip box, the keypoint and the reference point (試す pictures).
* **In the pitch table:** the step is a per-clip table of the pitch step (`append_tables`), so each clip gets a
  column `height@C<k>` (shown "高さ C1") with nominal / tolerance / displayed tolerance like a pitch, judged by
  the same tolerance check (NG reason: クリップピッチ不良). `total_of: no_tables` keeps the heights out of TOTAL
  (`chain` = the legacy 658207LE0A rule: only the end / clip segments).
* **クリップ構成:** 「クリップの高さを測る」 (op `height {on, nominal, tol, pad, reference, keypoint, ref_keypoint,
  conf, imgsz}`) adds the step (before the pitch step), a pose model slot `clip_height`
  (`<file>/clip_height@current`), the columns in every list of every variant (before TOTAL) and `total_of:
  no_tables`; the grid has a row 「クリップ高さ (mm)」 with a nominal under each clip; its name opens the settings
  (reference, keypoints, margin, confidence, the model slot's state, 高さを測らない = everything removed again, the
  file byte for byte as before). Add / remove clip and 教える handle the height columns like the others.
* **試す** shows each clip's crop with the yellow reference line, the keypoint and the measured line (green / red by
  the tolerance check). A slot without a model only fails the height step in 試す (the rest still runs); in
  production the part is refused (STEP_ERROR) until a model is linked — the dialog says so.
* **Model check** (新規 checklist, セットアップ): a pose model with fewer keypoints (`kpt_shape`) than a step reads is an
  error.
* **新規:** template 「クリップピッチ + クリップ高さ」 (`config/part_templates/clip_pitch_height.yaml`: both ends, 3
  clips, heights from the box centre).
* **Not built (yet):** 測定しない per clip for heights (every clip is measured), a reason of its own for a height NG.
  Never run on real images (no 658207LE0A images exist).

### 3.8 Part ends: keypoint or segmentation (built 2026-12-14)

A pitch table that measures both part ends (`pitch_chain` with `start` / `end`) can find them two ways, chosen in
クリップ構成 → 「端の検出」:

* **キーポイント** — `keypoint_point` steps (a pose model on each end window, e.g. `l_end` / `r_end`).
* **セグメンテーション** — `mask_edge_point` steps (`l_edge` / `r_edge`): the masks of the part's
  `segment_presence` steps (left + right joined) are rasterised on the part image (polygon corners `int()` on the
  padded window, padding cut off: legacy `create_masks` + `combined_mask`); from the outermost clip centre the scan
  steps 1 px outward on row `int(cy + y_offset)` until the mask is 0 there; that x is the end, y = the clip
  centre's; a mask that never ends gives the image border. This is legacy 658217UA0A / UJ0A
  `find_edge_point_mask` (UA0A `y_offset` 0, UJ0A -80); a parity test copies the legacy function
  (`tests/test_part_ends.py`).
* **Op `ends {method, y_offset}`:** the method applies to every variant (the pitch step is shared): the pitch's
  start / end point at the chosen steps, the other method's steps stay in the file switched off (so switching back
  keeps their settings; switched-off steps need no model and their verdict terms never fire). The first switch to
  segmentation adds the two `mask_edge_point` steps before the pitch step. `y_offset` (走査する行) is written for the
  edit's variants only (those sharing the pitch list, or この品番だけ), like a nominal value.
* **Padding (領域・ウィンドウ):** every window step shows 「余白 (パディング)」 = `roi.pad` px of constant border
  (`roi.pad_value`: white 255 / black 0) added around the window before the model sees it (legacy segmentation
  strips: 512 px white). テスト tries a changed value without saving; 品番ファイルに保存 writes the part file
  (`PUT …/regions/{step}/padding`; 0 / white = the keys removed).
* **Window test for keypoint / segmentation windows:** besides the step's own result, the model runs once more on
  the (padded) window down to confidence 0.05 and lists every instance; those under the step's confidence are grey
  「信頼度の下限未満: 使われません」, segmentation outlines are drawn, a keypoint shows its point. So a test that
  finds "nothing" shows whether the model sees the end at all.
* **Not verified on real images** (no 658217UA0A / UJ0A image with linked models on this PC).

### 3.9 Markings (built 2026-12-15)

A marking (paint mark, 型部 side mark) is checked for being there, for its colour, and if wanted for its distance.
Everything is in クリップ構成 → マーキング row; every change is an operation of the clip-chain draft (preview, 試す,
差分, save with backup + undo).

* **Engine** (`gap_marking`, `engine/steps.py`; output `MarkingFound`): from a detection step (`source`) keep the
  `classes` (right colour) and `wrong_classes`.
  * **Gap mode** (`chain` = the pitch chain's clip step, `gap` k = between clip k and k+1; 0 = before C1, n = after
    Cn): the detections whose centre x lies in [left clip cx, right clip cx); at the extremes the pitch's start / end
    point (or the image border) bounds the gap.
  * **Window mode** (`chain` empty): the step's own detector runs on a window (`detect_yolo` with `roi.rect`).
  * `measure`: `none` = presence only (value None); `left` / `right` = distance (mm, `distance` euclid / dx) from the
    neighbour clip centre / end point on that side (window: the nearest `ref_classes` detection on that side).
  * Not found = `missing(id)`; found only in a wrong class = `wrong(id)` (new verdict function: true when a wrong
    class was there). Rules: `wrong()` → MARKING_COLOR_MISMATCH, then `missing()` → MARKING_NOT_FOUND (new reason).
* **Pitch column:** a measured marking is a scalar `append` of the pitch step (column = step id, after the clip
  segments / earlier appends, before tables / TOTAL) with nominal / tol / displayed tol like a pitch, and is listed in
  the new `pitch_chain.total_skip` so TOTAL keeps its value. A column switched off removes it from every list; if an
  existing column was in TOTAL (the 型部 of 828387YA6A), TOTAL's nominal is reduced and flagged (yellow).
* **Ops** (`engine/clip_chain.py`): `add_marking {id, kind gap|window, classes, wrong_classes, gap | model + rect +
  ref_classes, measure, nominal, tol, reason, wrong_reason, conf, mirror}` (every variant of the file; `mirror`, the
  default: the other variants get gap = clips − gap, side flipped, rect x = W − x − w; window kind adds `<id>_det` and a
  detect model slot `<file>/<model>@current`); `edit_marking {marking, gap, classes, wrong_classes, ref_classes, pick,
  measure, nominal, tol, reason, wrong_reason}` (scope = the edit's variants, like a nominal; measure on / off adds /
  removes the column in every variant); `remove_marking` (its rules — refused when a rule also uses other steps —,
  column, step, and for a window its detect step and slot when unused); `order_mark {mark, gap, type, remove}` for the
  clips + markings order of `class_sequence_check` parts (828387YA1A: moves an entry in the order list, a colour
  change swaps the colour filters' keep classes; the last marking cannot be removed).
* **Existing parts:** the 型部 (`marker_pitch`, 828387YA6A) is shown as a window marking: classes, ref class, which
  型部 (`pick`), measured or not, tolerance, reason; its results are unchanged. Add / remove clip now works on order
  parts too (the order list's clip entries move with the clips) and gap markings shift with them.
* **UI:** gap markings are chips in their gap (class, `nominal ± tol` or presence, and after 試す 見つかった値 / なし /
  違う色); window markings under the row's label; purple chips = the order's markings; 「マーキングを追加」 under the
  checks. A window marking's window is moved on 領域・ウィンドウ (link in its dialog).
* **Result image (kekka: 検査 screen, 検査結果, 試す; `engine/annotate.py`):** a found marking = a purple (`mark`)
  box with its class name; a wrong colour = a red box tagged class + reason; a missing one = a red dashed box over
  the gap it was looked in (between the neighbour clip centres, clip height) with the reason. The markings of a
  clip / marking order (828387YA1A) are drawn as purple boxes too (before 2026-12-15 only the clips were boxed).
* **Tested** with a fake backend (tests/test_markings.py, test_clip_chain.py) and in a browser on scratch copies of
  828387YA1A / YA6A (order mark moved, gap marking added with 5 ± 2 then ± 1.5, 試す on a synthetic canvas). **Not run
  on real images** with linked models.

### 3.10 検査タイマー (built 2026-12-15)

`operator: { timer: { enabled: true, seconds: 30 } }` in the part file (every variant unless it has its own; off by
default, the seconds stay when off; none on a 日常点検 gauge). 基本 → 拘束 / 梱包 のお知らせ has the switch and the
seconds (`PUT /api/parts/{id}/timer`).

* **検査 screen** (`PartTimerBar`): a thin bar over the picture that empties to the left, the seconds left beside it.
  Below 0 the whole track turns red at once, the number goes on (−3.2) and the bar grows with the time over (full =
  twice the time). Off = no element at all.
* **The time is on the server** (`runtime/part_timer.py`, `timer` in `GET /api/production`): the same after a reload, on
  another page and in a second window. The screen counts on between two answers.

| Moment | Timer |
|---|---|
| Part selected; timer switched on or its seconds changed | full, running |
| Inspection running (検査中) | paused |
| Result OK / NG / RECHECK | full, running: the next part |
| … with a 拘束 / 梱包 prompt | full, paused until 確認 (`POST /api/production/prompt-done`) or the next press |
| No result (capture failed) | goes on where it was |
| Program start with the remembered part | full, waits for the first result |

A prompt that holds the timer is shown again when 検査 is opened anew (reload, back from another page).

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
   - Classes go by **name**, so a retrained model may have its ids in another order. Part files that list ids are
     changed to names with the model that was linked when they were written, before the link (`engine/class_names.py`). Where that is not
     possible, an id that means another class in the new model is a warning; a released model is not taken.
   - The dialog puts the classes of the model linked now and the new one side by side (`model_assign.compare`,
     `ModelCompare.tsx`): id and name in both; same / other id / written differently (`ClipWhite`) / only in one, and
     which of them are used. Every recipe whose slot has the same alias counts (LH / RH): the check warns for them too.
   - Another part on the same slot needs a class the new model lacks (`apart` in the answer): with `keep_others` (ticked by
     default) it gets a slot of its own with the model linked until now (`engine/own_slot.py`; no 元に戻す step) and
     its warnings are gone. Already linked for all: `POST /api/models/own-slot`, the button on モデル管理 → 公開.
     An older file of the part (元に戻す, 削除した品番, a version from the server, a package) names the shared slot again: it is
     put on its own slot at once (`own_slot.repair`). A class a part only leaves out (`drop_classes`) is not one it needs.
   - A class of the model linked now that the new one does not find, but that is an extra clip on some part today (a filter
     without `keep_classes`): told on the page (`unseen`), not refused.
   - Classes that differ (`ModelClasses.tsx`; `classes: {id: name | null}` of the same API): another name, or not used. The
     check runs as if the model had these names; linking makes a copy with them (`ModelRegistry.with_classes`,
     `checkpoint.class_copy`: weights compared after writing, the trained names stay inside, source = the original's SHA-256).
     A class that is not used is called `unused:<name>` in the copy; the backend leaves it out before overlapping boxes
     are merged (YOLO `classes`, SAHI `exclude_classes_by_name`). Detectors and classifiers (names only).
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

### 5.3 Windows (sub-crops) of the part image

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
  **Since 2026-12-10 (§1.2): windows of production parts are saved in the part file; the per-PC value stays
  for 日常点検 (an old per-PC value of a part applies until moved in / discarded).**

**日常点検 uses the same mechanism:** the gauge file cuts ONE crop of the canvas and ① ② ③ are windows of the
gauge step (left / centre / right). The crop, its rotation and the scale are one per-PC value for every position
(saved under the key `*`), each window its own; a crop too small for a window is refused.

**On the 検査 screen** the live view is the selected part's crop only (as legacy), streamed by
`/ws/production/live`, which merges the cameras straight onto the part image; each rectangle window (型部 …) has
a small live view under it at its own resolution, and the frames of all windows can be drawn on the crop (switch
検査範囲の枠を表示). After an inspection the result stays for the part's result time, then the live view returns.

**品番・レシピ管理 → 領域・ウィンドウ** (was the 切り出しツール page, §5.6) is where windows are designed:
pick the part and the image (live canvas or a saved merged canvas), see every step's window on the part
image (rect, strips, "around each detection"), click / type to move or resize a rectangle, and **Test**:
the recipe runs up to that step on the window being tried (`POST /api/parts/{id}/regions/{step}/test`,
`runner.run(until=…)`, nothing stored) and the window comes back with the model's boxes / points and
confidences. Then **品番ファイルに保存**, or copy the `roi:` line shown for the part file (all variants or one
variant). A new window with its own detection or classification is added as a window check (§5.6).

**Every window can be changed there (2026-12-15)** — a new part needs no hand edits of `roi:`:

* **窓の形** (steps with an `roi`): 画像全体 (no `roi`; only for steps whose `roi` is optional, not
  `region_classify`) / 左の帯 / 右の帯 (`strip` + 帯の幅 px, 1 .. image width) / 矩形 (`rect`, x / y / w / h or
  click). Switching keeps the step's padding (`pad` / `pad_value`): a padded whole image is `roi: { pad: 512 }`.
  A rectangle starts from the strip's area, a strip from the rectangle's far edge. The draft (yellow) can be
  tested before saving (`POST …/regions/{step}/test` with `shape`; the model gets the draft window + padding,
  nothing stored); 品番ファイルに保存 writes the whole `roi` (`PUT /api/parts/{id}/regions/{step}/shape`,
  backup + undo; variants: SaveTargetBadge = where it is written). 日常点検 windows stay rectangles (per PC).
* **余白 (パディング)** also on whole-image steps (e.g. a segmentation model trained on padded images).
* **検出の周りの切り出し** (steps that look around each detection of another step): `crop_classify` → `crop.size`
  (8 .. 2048 px square) or `crop.expand` (bbox × factor, 0 .. 3); `clip_keypoint_offset` → `pad` (px around
  each clip box). Code: `engine/part_settings.window_shapes / window_shape_values`, tests
  `tests/test_part_windows.py`.

### 5.4 Checks per clip, at chosen positions, compounded (proposed 2026-12-10)

User (2026-12-10): "we can add a compound detection (for example the hanire detection) for each clip. But maybe
not all clip but only for a certain position. It should be able to be compounded."

**A check** = one `crop_classify` step: a crop around a clip of the chain, a classifier, class → OK / NG, a reason
code. A part has any number of checks. Each check picks **which clips** it looks at, and can be **chained** after
another check.

```yaml
- { id: clips, step: filter_sort, source: clips_raw, keep_classes: [CLIPWHITE], sort: x }   # the chain C1..Cn
- id: hanire
  step: crop_classify
  source: clips
  select: { positions: [1, 2, 3, 5, 6, 7, 8] }   # NEW: clip numbers of the chain (1 = C1, -1 = last)
  model: hanire
  classes: { OK: OK, NG: NG }
  min_confidence: 0.8
  below_confidence: hanire_big                   # exists: unsure clips go to a second opinion
  reason: CLIP_HALF_INSERTED                     # NEW: reason per check (the verdict rule is generated)
- id: hanire_big
  step: crop_classify
  source: hanire.uncertain                       # exists: only the clips the first model was unsure about
  model: hanire_large
  crop: { mode: fixed, size: 224 }
  classes: { OK: OK, NG: NG }
  below_confidence: recheck
  reason: CLIP_HALF_INSERTED
- id: flip
  step: crop_classify
  source: hanire.ok                              # NEW: only the clips hanire found OK (compound: A, then B)
  select: { positions: [-1] }                    # …and of those, only the last clip
  model: katabu_flip
  classes: { OK: OK, NG: NG }
  reason: KATABU_CLIP_FLIPPED
```

* **Positions** (`select.positions`): clip numbers of the sorted chain, as shown in the クリップ構成 columns.
  They combine with `classes` (only that type at those positions) and replace the fixed
  `first / last / all_but_last` list (kept for old files). Variants patch their own positions (LH = mirrored).
* **Compound = a check that runs on another check's outcome:** `source: <check>.ok | .ng | .uncertain`
  (`.uncertain` exists). Examples: hanire OK → flip check; colour NG → a second colour model; any length, no
  loops (checked when the file is loaded).
* **Independent checks** on the same clip (hanire *and* 異物 *and* flip) are just several rows. **A clip is OK only if
  every check that looked at it is OK.** The verdict takes the first failing check in the 判定 order and shows its
  reason.
* **Wrong clip count:** a check by position only makes sense when the chain has the expected count. If
  `class_sequence_check` fails, position checks are **skipped** (shown as 「スキップ: クリップ数」). The part is
  already NG for the count, and checks on shifted clips would only add confusing reasons.
* **Per-clip result:** the trace keeps, per clip, every check it went through (hanire 0.62 unsure → hanire_big NG
  0.91). The kekka image and the 検査 screen mark the failing clip with its check's short name. The detection
  viewer shows the crops per clip column.

**In the UI (クリップ構成 → 検査 rows):**

* One row per check, one tick box per clip column (= `positions`). Quick buttons: 全部 / なし / 型部側 / 型部側以外.
* **+ 検査を追加:** pick a classifier slot (or import a model: モデル管理 checks it is a classifier and its class
  names), map each class to OK / NG, crop size, confidence, what to do when unsure (NG / OK / 再確認 / another
  check), reason code (from `reasons.yaml`, or add one).
* **「この検査の後で」:** makes the row compound: run only on the clips another check found OK / NG / unsure. The row
  is drawn indented under its parent, with the outcome it waits for.
* 試す shows each clip's result in its column (✓ / ✗ / ? with confidence); clicking opens the crop.

### 5.5 Linking clip detection and the checks per clip to AI models (proposed 2026-12-10)

User (2026-12-10): "design how to link the clip detection and the clip OK / NG or clip flip with the AI model."

**The chain of links (already built, this only names it).** Each arrow is one setting in the part file:

```
検出モデル (slot clip, detect) ──> C1 … Cn, each with a type   (filter_sort: keep_classes, sort x)
   └─ check hanire: cut S×S px around each chosen clip ──> 分類モデル (slot hanire, classify)
        └─ model class ──> OK / NG (classes:) ──> NG reason (verdict rule)
        └─ check flip (source hanire.ok): only the clips hanire found OK ──> 分類モデル (slot flip) ──> OK / NG
```

* The **detector** decides *where* the clips are and *which type* each is. It never decides OK / NG of one clip.
* A **check** decides the state of *one clip* (半入れ, 反転, 異物 …) from a small crop around its centre. The crop
  is in part-image px (`crop.size`), so it is the same for every PC of the part.
* The **slot** is the only link between a check and a model (§5.1): the part file names `model: hanire`, the slot
  names the alias `808387UA1A/hanire@current`, the alias names one checkpoint (SHA). Retraining moves the alias.
* The **class mapping** (`classes: {inserted: OK, half: NG}`) is the only link between the model's class names and
  OK / NG. A class missing from the mapping counts as NG.

**What is missing, and the proposal:**

1. **The model, shown where the check is.** The check panel (§3.6) gets a モデル section: slot name, alias, the
   linked checkpoint (file, date linked, classes, input size), and its state:
   - **未割り当て** (no checkpoint for the alias): the check **is saved switched off** and cannot be switched on.
     Today a check whose model is missing makes every inspection NG (`STEP_ERROR`).
   - **クラス不一致**: the model's classes are not the ones the mapping names. Linking such a model asks for the
     mapping of each new class first (OK / NG), in the same dialog.
   - **OK**: the switch is free.

   Buttons: 「モデルを割り当て」 (upload a `.pt` here; the same import → check → link flow as モデル管理, with the
   slot already chosen) and 「履歴」 (モデル管理 at this slot: earlier versions, rollback). The chain row does the
   same for the detector: slot `clip`, its classes = the clip types offered in each clip's type menu.

   **As built (2026-12-10), checks only (the detector row is not done):**
   - `GET …/clip-chain`: each check has `model_state` (`ok | missing | error | classes`) and `unmapped` (model
     classes without OK / NG); each classifier slot its checkpoint (`sha256`, `file`, `since`, `note`, `imgsz`).
   - The draft knows the models of this PC (`start_draft(…, models)`): `add_check` writes `enabled: false` when the
     slot has no usable model; `enable_check` on is refused while the model is missing or a class is unmapped
     (the panel's switch is greyed with the reason).
   - `POST /api/parts/{id}/clip-chain/link-model {check, sha256, classes?, note, force, dry_run}`: the same checks
     as モデル管理 (task, loadable, other steps' class references; the check's own mapping is replaced, so it is not
     a warning), then **the mapping is saved into the part file first** (`set_classes`, backup / undo as every
     clip-chain save), **then the alias moves** (this PC). A failure in between leaves classes without OK / NG,
     which count as NG, never OK. Refused while a class has no OK / NG. The card refuses linking while its draft
     has unsaved edits.
   - UI: モデル section in the check panel (state, file, date linked, note, classes, training size; 「モデルを割り当て」
     = upload a `.pt` or pick an imported classifier → OK / NG per class → note → link; 「履歴 (モデル管理)」 opens
     the Models page on this part), a badge on the check row (モデルなし / クラス不一致 / モデルエラー), and the add
     dialog says when a new check will be saved switched off.

2. **Training images cut by the check itself (クリップ画像).** A classifier only works on crops like the ones it
   will see, so the crops come from the check's own cutting (same centre, size, border, variant), never cut by hand:
   - **From stored inspections:** 検査結果 keeps every part image (nama). 「クリップ画像を作る」 on a check: pick
     dates (and NG only / all), and the check's crops are cut from those images. No new photos are needed to start.
   - **データ収集 page:** a new kind 「クリップ画像 (検査ごと)」 next to cameras / merged / part: the button press
     saves the chosen check's crops instead of the whole image.
   - **During production (optional, per PC):** `save_crops: none | ng_and_unsure | all` per check, with a daily cap,
     so the doubtful clips of real production are collected.

   Folder (the data収集 base folder, default `data/datasets`):
   `<part>/<check>/未分類/<date>_<time>_<variant>_C3.png` + `crops.csv` (source image, clip number, type, the
   current model's answer and confidence). Sorted crops move to `<check>/<class>/`: that is the Ultralytics
   classify layout, so training needs no conversion.

3. **Sorting the crops (ラベル付け).** A grid of crops with the current model's answer and confidence, doubtful
   first; one click / key per class (OK, NG or the model's own class names), and "skip". Counts per class are
   shown on the check row (「OK 412 / NG 37 / 未分類 120」).

4. **Training stays outside the app at first** (Ultralytics, as now). The check panel shows the exact command
   (`yolo classify train data=<folder> imgsz=<crop size> …`) and 「学習用に書き出す」 makes a zip with a train / val
   split. In-app training is a later option (GPU PC only).

5. **Before switching a new model on: 評価.** The candidate runs on the sorted crops and on 試す images, and shows:
   - the table *true class × model's answer*: **NG judged OK = 見逃し** (must be 0) and **OK judged NG = 過検出**;
   - a suggested `min_confidence`: the lowest one with no 見逃し, and how many clips would then be 不確実 (→ 再確認
     or a second model). Only then 「割り当て」, 試す, switch on, save.

6. **Flip (反転) — two ways, the panel explains both:**
   - **By the detector:** a flipped clip is its own detector class (CLIP / CLIP_FLIPPED). The chain's type check
     catches it (C4 expects CLIP, found CLIP_FLIPPED), no extra model. Good when the flip is plain at the detector's
     scale.
   - **By a check** (as 828387YA6A `katabu_flip` today): a crop classifier with classes OK / FLIPPED. Better when the
     difference is a small detail; usually **after 半入れ OK** (`source: hanire.ok`): a half-inserted clip is NG
     already, and its tilt would confuse the flip model.
   - **Recommended:** a check, after 半入れ OK, on the clips that can be flipped. The detector stays one model for
     all parts of the line.

7. **Two smaller options:**
   - **One model for LH and RH:** `crop.mirror: true` on one variant mirrors its crops, so the model always sees the
     clip one way round (half the images to collect).
   - **A model per clip type:** two checks with `select.classes` (white clips → model A, black → model B), or one
     model trained on all types (simpler; first choice).

**On the check row (クリップ構成)** the model's state is one badge: モデルなし → 画像 n 枚 → 評価済み → 有効. Clicking
the badge opens the panel at the step that is next.

**Build order:** ① モデル section + "no model = saved off" + class mapping on link (**built 2026-12-10**, checks
only); ② クリップ画像 from stored
inspections and from データ収集; ③ ラベル付け; ④ 評価 (table + suggested confidence); ⑤ production `save_crops`;
⑥ `crop.mirror`. In-app training later.

**To decide (user):** the flip way (recommended: a check after 半入れ OK); the dataset folder (local `data/datasets`
or a network folder shared by the stations); production `save_crops` on or off by default (proposed: off, switched
on per check while collecting).

### 5.6 Everything of a part on its page; window checks (built 2026-12-11)

User (2026-12-11): "The inspection region is per part so combine them. The crop tool is also not necessary. Make
everything in the part and recipes. It should be able to add extra detection or extra cropping there."

**The part page (品番・レシピ管理 → 品番の設定)** has four sections, in the order a part is set up
(`?ptab=basic|area|clips|detect`):

| Section | Cards |
|---|---|
| 1. 基本 | バリエーション, picture on 品番選択, 拘束 / 梱包 prompts, result time and 検査タイマー (§3.10) |
| 2. 領域・ウィンドウ | picture source (live / saved merged canvas) → **部品の切り出し範囲** (the part on the canvas: rectangle, or 4 corners) → **ウィンドウ** (every step's window on the part image, move / resize, テスト) → **ウィンドウ検査** (add a detection or classification on a window) |
| 3. クリップ・ピッチ | スケール (mm/px), クリップ構成, ピッチ規格と公差 |
| 4. 検出設定 | AI model image size / confidence per step |

Removed: 設定 → 検査領域 and the 切り出しツール page (`/engineering/crop` now opens 領域・ウィンドウ). The 日常点検
gauge crop / windows are adjusted on 日常点検 → 位置の調整.

**4 corners (warp parts).** 「まとめて移動」 moves the 4 corners together (size and mm/px stay, as before);
「角ごと」 drags one corner (or types it). The **part image size follows the frame at the same scale**: width × the
mean of the top / bottom edge lengths ÷ the old mean, height likewise (`engine/part_settings.quad_size`; a change
of ≤ 1 px keeps the old size). The page shows the new size before saving; the server writes `image.size` and
`image.warp` together and refuses when a window of the part would fall outside the new size
(`windows_outside`). mm/px does not change, so pitch values stay valid.
Both modes show x / y (top-left corner), w / h (frame size on the canvas; changing them resizes the part
image the same way) and the rotation in one row. **他の品番にコピー** also gives a part of another image size the frame
together with its size, at that part's own mm/px (a rectangle part 1:1); a part whose windows would fall outside is
reported and left unchanged. 日常点検 positions still only take the same size.

**Window checks** (`engine/window_checks.py`, `GET/POST /api/parts/{id}/window-checks`,
`PUT …/{check}/enabled`, `DELETE …/{check}`). Two kinds, both written into the part file for every variant (a
variant with its own `verdict:` is refused), with a backup (undo = 元に戻す):

* **検出して数える** — a detector looks inside the window only, the number of objects (all classes or chosen ones) is
  checked: `expect` with `mode: at_least | exact | at_most` (new `count_check` field). Writes
  `<id>_find` (`detect_yolo` + `roi.rect`), `<id>_keep` (`filter_sort`, only when classes are chosen) and `<id>`
  (`count_check`), and the rule `fail(<id>)` → reason.
* **切り出して分類** — the window is cut out and classified (new step `region_classify`: `roi`, `model`,
  `classes: {name: OK|NG}`, optional `min_confidence` + `below: NG|OK|recheck`). The result is drawn as a box
  on the window; rules `ng(<id>)` → reason (+ `recheck(<id>)` → RECHECK).

The model is a **slot** of the part (§5.1): an existing slot of the right task, or a new one
(`alias: <file>/<slot>@current`). While the slot has no usable model on this PC the steps are saved
`enabled: false` (switching on is refused); the list links to モデル管理 → 取り込み with the part and slot chosen.
A window check is found again by its shape in the part file, so a hand-written one of the same shape is listed
too; removing refuses when another step or a mixed verdict rule uses its steps. After adding, the window
appears in the ウィンドウ card, where it is moved and tested like any other.

---

## 6. Settings page

### 6.1 Where settings live

| Layer | File | Edited by | Holds |
|---|---|---|---|
| Built-in defaults | Pydantic models in code | developers | safe defaults |
| **Station file** | `data/station/station.yaml` per PC, made from `config/station_templates/` (§6.3); development: `config/stations/<id>.yaml` | developer / admin via PR | hardware topology: cameras + serials, I/O driver + address, which parts |
| **Local overrides** | `data/settings/<station>/*.yaml`, one file per topic (machine; `runtime/local_settings.py`) | **Settings page** | tunable values: exposure, gain, WB, debounce, retention, sounds, language, thresholds |
| Access | `data/settings/engineering.yaml` (machine, never exported) | Settings → Lock | salted password hash, minutes until it locks |
| Secrets | `data/settings/mysql.yaml` and others, encrypted by Windows (DPAPI, `core/secrets.py`) | Settings page | MySQL login, access keys |

Loaded as defaults ← station file ← local overrides, validated by the same schema. The page shows, per value,
**where it comes from** (default / station / local), a **reset to station value** button, and an
**export overrides as YAML** button so a tuned machine can be committed back to its station file.

Each setting declares how it applies: **live** (exposure, gain, sounds, thresholds), **reconnect** (camera /
I/O parameters — the driver reopens), or **restart** (camera list, driver type, port). The page groups changes
and asks once: "apply now (restart the station runtime ~5 s)?". Every change goes to the audit log.

### 6.2 Sections

The first plan with what was built: cameras, image, PLC and access are as below; audit log, output tests and the "General",
"Inference" and "Calibration" sections were not built as sections of their own.

| Section | Settings | Apply |
|---|---|---|
| **General** | station name, UI language, theme, operator screen layout, idle timeout of Engineer mode | live |
| **Cameras** | number of cameras (1–8), camera sets (カメラ構成) and their template boards, locked once chosen (UNIVERSAL_PLAN.md §3.2); which serial is cam1 … cam8, frame rate, rotate 180°, test snapshot | reconnect; number and sets: restart |
| **Image** (画質) | exposure, gain, white balance … per camera with live view, up to 4 cameras side by side; matching white and brightness on one white area | live |
| **I/O / PLC** | protocol (SiO / Modbus TCP / SLMP), address, a function for every input and output, connection test (reads only), button timing. No output test | reconnect |
| **Calibration** | intrinsic board, template board (dictionary, squares, printed size), canvas, profiles list, thresholds; links to the calibration wizard | live (re-validates profiles) |
| **Inspection** | default calibration profile, image saving (raw / annotated, OK / NG), retention days (OK / NG), packing prompt, sounds (OK / NG / packing), recheck behaviour | live |
| **Inference** | device (GPU / CPU), half precision, warm-up at start, max batch | restart |
| **Database** | local DB path (read-only), MySQL mirror on/off, outbox status, retry now; credentials shown as "set / not set" only | live |
| **Access** (ロック) | password of the engineering pages, minutes until it locks | live |
| **System** | version, disk usage, logs (download), backup / restore of `config` + `data/settings` + calibration, auto-start status | — |

### 6.3 This PC's station: made on the PC, named by the user (built 2026-12-11)

**As built** (differences from the proposal below): the 号機 number stays in `data/settings/mysql.yaml`, where the
MySQL sender already reads it (この PC edits that value). Another kind of machine restarts AIKENSA by itself (exit
code 77; the supervisor and `run.ps1` start it again), or applies at the next start where a restart is not possible
(`serve --reload`). Command-line tools and the schema export never make a station file (only a running server does);
before the first start they say so. The id comes from the computer name (open point 1); results store the id only
(open point 2, unchanged). Code: `runtime/pc_station.py`, `api/routes/this_pc.py`, `components/ThisPcCard.tsx`.


**Today.** Station files are written by hand in git (`config/stations/7go.yaml`, `23go.yaml`, `lab.yaml`, …) and a
PC must be started with the matching id (`-Station`, `.env` `AIKENSA_STATION`, shortcut argument, autostart task).
A new machine needs a commit; a typo stops the server with a traceback (a client PC started with `2GO`, 2026-12-11:
`station config …\config\stations\2GO.yaml not found`); 2号機 and 3号機 share `23go` so their results cannot be told
apart locally. The station files hardly differ: every line PC is 2 × DFK 33UX178 (IC4) + the SiO unit at
192.168.0.100:40001 + MySQL, and the per-PC parts (camera serials, rotation, PLC timing, 号機 number) are already
set on the Settings page.

**Proposal: one station per PC, created on the PC, like the parts (§1.1, 2026-12-11).**

| | Where | In git? | Who |
|---|---|---|---|
| Station templates (hardware kinds) | `config/station_templates/<kind>.yaml` | yes | developer (a new kind of machine = a new file, no code) |
| **This PC's station** | `data/station/station.yaml` | no (per PC) | created automatically; named on セットアップ, edited on 設定 |
| Development stations | `config/stations/dev.yaml`, `devcalib.yaml`, `dev8.yaml` (8 cameras, 2 camera sets), `devrow.yaml` (8 cameras in one row) | yes | only with `--station` (simulators, tests) |

1. **Templates.** `ic4x2-sio` (today's lines: 2 × IC4 3072×2048, SiO, MySQL on, cuda) and `simulated` (synthetic
   camera + sim I/O). A template has a display name (ja / en) and the hardware sections of the station schema;
   no id, no name, no serials.
2. **This PC's station file** = template + `id` + `name` + `machine_no` (+ `template:` it came from).
   - `id` is generated once and never changes: from the Windows computer name (`AIKENSA-02` → `aikensa-02`),
     else `pc-<6 hex>`. It names the folders (`data/settings/<id>`, `data/calibration/<id>`) and the results'
     `station` column, so renaming the machine never moves data. Shown read-only.
   - `name` is free text, Japanese allowed ("2号機", "3号機 JC2D"); shown in the header, the station window title,
     the export file name and the part package's "exported from".
   - `machine_no` (MySQL `machineNo`) moves here from `data/settings/mysql.yaml`; suggested from the digits of the
     name, editable.
3. **Start-up** (`aikensa serve` / `supervise` / `app` without `--station`):
   1. `data/station/station.yaml` exists → use it.
   2. Else an old id was given (`.env` `AIKENSA_STATION`, the autostart / shortcut argument) and
      `config/stations/<id>.yaml` exists → **adopt** it once: copy it, keep its id (calibration, settings and
      results of that PC continue), its name becomes the starting name. (lab, 7go, 23go PCs move this way.)
   3. Else → **create** it from `ic4x2-sio` with an empty name. The server starts normally (cameras show
      "no camera chosen" until Settings → カメラ, as today); every screen shows a banner
      "この PC の名前を付けてください" with a button to セットアップ.
   An unknown `--station` is never a traceback any more: the log / console says which ids exist and that
   starting without `--station` uses this PC's own station.
4. **セットアップ, new step 0 「この PC」**: 名前 (required), 号機番号 (optional, for MySQL), 機器構成 (template:
   radio list from `config/station_templates`; changing it after cameras are set asks first). Save writes
   `station.yaml`; the name applies at once, a template change restarts the station runtime (~5 s, refused while
   an inspection runs). The step is "done" when the name is set.
5. **設定 → 一般 「この PC」**: the same fields (name, 号機番号, 機器構成) plus the id read-only and the file path.
   Name / number apply live; every change goes to the log.
6. **Scripts**: `-Station` becomes optional everywhere and is only for development (`-Station dev`). `setup.ps1`
   stops asking for `AIKENSA_STATION`; `install-autostart.ps1` no longer requires `-Station`; shortcuts are
   "AIKENSA" (the window title shows the name). `run.ps1` prints this PC's station (id + name) before starting.
7. **Moved out of git** once every PC has adopted its file: `config/stations/7go.yaml`, `23go.yaml`, `lab.yaml`
   (to `backend/tests/fixtures/stations/` as references). Their legacy placement guides (`reference_views`) stay
   in the adopted files of those PCs; new PCs have none (only a guide).

**Not changed:** the station schema (`domain/station.py`), the machine-local overrides in `data/settings/<id>/`,
part packages (they already carry "PC settings" by station; import onto a PC uses that PC's id).

**Tests:** create on an empty install (id from a computer name, name empty, banner state), adopt from
`config/stations/<id>.yaml` once, never twice, keep id on rename, unknown `--station` message, template change
refused while busy, `machine_no` moved from `mysql.yaml`.

**Open points:** id from the computer name vs. always random; whether the results history stores the name at
inspection time (today it stores the id only).

---

## 7. Screen map

```
Operator:     Select part (品番選択: parts and inspection layouts) · Inspect (counters, last result, live view) ·
              Results · Daily check (日常点検)
Engineering:  (behind the password of 設定 → ロック, when one is set)
              Setup (セットアップ: onboarding checklist of this PC, see below)
              Parts (list, new/clone, part page sections of §5.6: 基本 / 領域・ウィンドウ / クリップ・ピッチ /
              検出設定; new part checklist on 基本, §3.4; エクスポート / インポート; アセット管理)
              Inspection builder (検査ビルダー: several parts with one press, UNIVERSAL_PLAN.md §8)
              Data acquisition (データ収集: images for training)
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

1. **この PC** — name of the station, kind of machine.
2. **Install** — `scripts\setup.ps1`; the GPU must run (`aikensa ml check`; without it inspection is slow).
3. **Cameras** — 設定 → カメラ: how many (1–8; locked from then on), which serial is cam1 … cam8, 180° rotation, fps, camera sets; all running.
4. **Lens calibration** — per camera (キャリブレーション → 1).
5. **Homography** — the cameras of every camera set onto its canvas (→ 2).
6. **Parts** — import parts + models (品番・レシピ管理 → エクスポート / インポート); every part's AI models
   must be ready (`GET /api/part-status`: registered, loads, right task, every class id / name the recipe uses;
   モデル管理 → 品番ごとの状態; 品番選択 cards say AIモデル未準備); adjust each part's crop (品番・レシピ管理 → 領域・ウィンドウ; only
   advised — the part file's crop may already fit); check detections on the 検出ビューア
   (`POST /api/parts/{id}/test`, a sandbox: no results, counters, PLC or MySQL).
7. **Lock** — a password for the engineering pages (設定 → ロック; only advised).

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
