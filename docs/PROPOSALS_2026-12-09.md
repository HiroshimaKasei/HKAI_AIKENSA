# Proposals — 2026-12-09

Three proposals for review. Each section ends with the questions to decide.

**State 2026-12-23:** §1 (redo) is not built. §2 (MCP) is built without edit commands (ASSISTANT_PLAN.md §5). Of §3 the pitch /
clip editor and new parts are built (WORKFLOW_DESIGN.md §3).

1. [Redo the last inspection with a long button press](#1-redo-the-last-inspection-long-press)
2. [MCP server: what agents may do](#2-mcp-server-what-agents-may-do)
3. [Recipe editor (Phase 1c)](#3-recipe-editor-phase-1c)

---

## 1. Redo the last inspection (long press)

**Goal.** An operator who sees a wrong result (part placed badly, hand in the picture …) puts the part back and
**holds the inspect button**. The new inspection **replaces** the previous one: the counters count the part once,
and the previous result is kept as "取り消し" (superseded), never deleted.

### 1.1 What the operator sees

| Action | Result |
|---|---|
| Short press (as today) | Normal inspection, +1 OK or NG |
| **Hold ≥ 1.5 s** (setting) | The press starts a normal inspection at once (no extra delay). When the hold reaches 1.5 s, the screen shows 「前回の結果 (#1234 NG 14:02:11) を取り消し、今回の結果に置き換えました」 with its own sound; the previous result's counter is taken back. |
| Hold, but no previous result can be redone | 「やり直しできる結果がありません」 (too old, other part, already superseded, …); the new inspection counts normally |
| Button 「やり直し」 on the inspection screen | Same as the long press, for a mouse / touch screen |

The redo replaces **only the result just before** the new one, within a time limit (default 120 s), for the same
part, and only after the operator has had the chance to see it. A redo can itself be redone (R1 → R2 → R3: only R3
counts).

**Why the inspection still starts at the rising edge:** if it waited for the release, every normal inspection would
be late by the press duration. Starting at once and deciding "redo" while the button is still held keeps
normal presses exactly as fast as today.

### 1.2 Local database (SQLite) — nothing is deleted

Two new columns on `inspections`:

| Column | Meaning |
|---|---|
| `superseded_by INTEGER NULL` | id of the inspection that replaced this one (NULL = counts) |
| `redo_of INTEGER NULL` | on the new row: the id it replaced |

* Counters (today / lot) count only rows with `superseded_by IS NULL`. Counters are already derived from rows, so
  no separate counter edit is needed and the numbers can never drift.
* The results screen shows superseded rows struck through with a link to their replacement; the images are kept.
* 拘束 / 梱包 prompts: the lot count after the redo decides. A redo never plays a prompt twice for the same count.

### 1.3 MySQL (`AIKENSAresults.inspection_results`) — insert only

The legacy table cannot be changed, and the program never UPDATEs or DELETEs there. The dashboard reads the
cumulative counter columns (`numofPart`, `currentnumofPart` = `[ok, ng]`). So a redo writes **rows only**, in
this order, through the same outbox (sent in order, retried until they arrive):

| # | Row | status | numofPart / currentnumofPart |
|---|---|---|---|
| 1 | the new inspection R2 (sent at once, like today) | `OK` / `NG` | counters **including** R1 and R2 |
| 2 | correction for R1 (when the hold time is reached) | `MANUAL` (legacy meaning: counter changed by hand) | counters **after** removing R1 |

After row 2 the latest row on the server has the correct counters. `MANUAL` is the legacy value for "counter
changed by hand", so the dashboard already accepts it. The other MANUAL columns (pitch, reason, PPMS) are
written as legacy did.

**Option B** writes the correction row first and then R2 with the corrected counters (fewer intermediate states).
It needs R2 to wait until the button is released. Option A is the recommendation.

**Answered (2026-12-09):** the dashboard reads the counter columns, so option A shows the right counts, and the
server may be changed. **Optional server change** (only if reports must drop taken-back rows exactly): add two
nullable columns, `aikensa_id VARCHAR(36)` (our inspection id) and `replaces VARCHAR(36)` (on the correction row:
the id of the result taken back). Old rows keep NULL and the dashboard ignores the new columns. Check first that
no other program INSERTs into the table without a column list: adding columns would break such an INSERT.

### 1.4 Settings (Settings → PLC入力, per PC, `data/settings/<station>/io.yaml`)

| Setting | Default |
|---|---|
| やり直し (long press) enabled | on |
| Hold time | 1500 ms (500–5000) |
| Redo allowed up to | 120 s after the previous result |
| Show the 「やり直し」 button on the inspection screen | on |
| Sound | `redo` from the sound library |

### 1.5 Implementation outline

* `IoMonitor`: besides the rising edge, report `held(bit, ms)` once when the stable input has stayed on for the
  hold time. Tests cover a short press, a long press, and bouncing contacts.
* `production.py`: `redo_last(new_id)` in one SQLite transaction: check the conditions, set `superseded_by` /
  `redo_of`, recompute the counters, queue the MANUAL row, publish `production.redo`.
* API `POST /api/production/redo` (the screen button), Settings fields, i18n, sound, results screen markers,
  `docs/RESULTS_SCHEMA.md` row description.

**Questions**

1. Does the dashboard read the counter columns of the latest row (option A works), or count rows by status?
2. Hold time 1.5 s and limit 120 s — OK?
3. Should a redo need a confirmation on the screen (slower, but no accidental redo)? Proposed: no, but the
   message stays visible until the next press.

---

## 2. MCP server: what agents may do

**Answer to the open question** (DECISIONS.md #7, "read / sandbox / draft only, or release?"): agents get **the same
abilities as an engineer**. They can create and release recipes, change OK / NG tolerances, ask for inspections
and read results. Every change is versioned, shown on screen, and can be rolled back with one click. Each station
decides in Settings which permission levels are switched on.

### 2.1 Permission levels (per station, Settings → エージェント (MCP))

| Level | Tools (examples) | Default on lab | Default on a production station |
|---|---|---|---|
| **read** | `station_status`, `list_parts`, `get_part` (recipe + specs + tolerances), `list_models`, `query_results`, `get_result` (with trace and images), `yield_summary`, `ng_pareto`, `calibration_status` | on | on |
| **test** | `capture_test` (live images → run a recipe, **not** counted or sent to MySQL), `run_recipe(image, part, draft?)`, `run_model`, `replay(part, dates)` (verdict diff against stored results) | on | on |
| **edit** | `create_part` (from template / clone), `edit_recipe` (steps, models, specs), `set_pitch(nominal, judge_tol, display_tol, total)`, `assign_model`, `upload_model` — all as **drafts** | on | on |
| **release** | `release_part(draft)`, `rollback_part(version)`, `set_station_tolerance` (the per-PC judging / display tolerance) | on | **off** (switch on when wanted) |
| **operate** | `select_part`, `inspect_now` (a real inspection, as if the button was pressed: counted and sent to MySQL), `redo_last` | on | **off** |
| never | PLC outputs, deleting results, editing counters directly, deleting anything on MySQL, overwriting calibration | — | — |

### 2.2 Safety rails (the same for people and agents)

* **Versions:** every release writes a new part version (`data/parts/<PART>/v<N>.yaml`, docs/WORKFLOW_DESIGN.md §1.1).
  Every result stores the version and the model SHA-256s, so any result can be explained later.
* **Release gate:** a release needs the golden set (stored good / NG images) to pass, or an explicit reason.
  An agent's release must include its replay diff ("on the last 500 parts: 3 verdicts change: #…").
* **Visible:** a change by an agent shows a banner on the inspection screen until someone acknowledges it, for
  example 「AIエージェントが P3 の判定公差を ±2.0 → ±2.5 に変更しました (14:05)」. It also writes an audit entry
  (who: agent name, what: old → new) and has a 「元に戻す」 button.
* **Never during a cycle:** releases apply between inspections, never in the middle of one.
* **Access:** stdio for a local Claude Code / Desktop. HTTP on the LAN only with a token created on the Settings page
  (stored DPAPI-encrypted like the MySQL password), one token per agent, revocable.

### 2.3 What an agent can then do

* "Why did 828387YA6A go NG this morning?" → `query_results` + `get_result` traces → "P4 was 2.3 mm long on
  17 parts. All were measured with the left keypoint at the clip edge: the keypoint model misses on dark parts."
* "Loosen P4 judging to ±2.5 but keep ±2.0 on the screen" → `set_pitch` draft → `replay` diff → `release_part`
  (if allowed) → banner on the station.
* "Add part 828387YA7A like YA6A with these pitches" → `create_part(clone)` → `edit_recipe` → test on uploaded
  images → release.
* "Inspect the part on the jig now and tell me the pitches" → `capture_test` (test level), or `inspect_now`
  (operate level).

**Questions**

1. Defaults on production stations: release and operate **off** until switched on — OK?
2. Should an agent's release need a person to press 「承認」 on the station (an approval queue)? This is safer,
   but the agent cannot finish alone. Proposed: a setting, off by default on lab and on by default on production.
3. Agent identity in the audit log: a token name such as `claude-office` — OK?

---

## 3. Recipe editor (Phase 1c)

**Goal.** Everything in the part file can be set on the 品番・レシピ管理 page without editing YAML: pitch (nominal,
tolerances, TOTAL), the inspection models (detection → classification), the strip ends (keypoint) and the verdict.
Each change is shown live on a test image.

### 3.1 Page layout (one part, one variant at a time)

```
品番・レシピ管理  [5902A509 ▼]  [LH 左 | RH 右]      version v7 (released) · draft v8 (2 changes)  [テスト] [リリース]
┌ 1 基本 ┬ 2 範囲 ┬ 3 検出 ┬ 4 分類 ┬ 5 端点 ┬ 6 ピッチ ┬ 7 判定 ┬ 8 テスト ┐
│  form of the selected step                         │  test image with the result of THIS step drawn on it │
│                                                    │  (boxes / crops + class / keypoints / pitch lines)    │
└────────────────────────────────────────────────────┴──────────────────────────────────────────────────────┘
```

| Tab | What is set | Shown on the image |
|---|---|---|
| 1 基本 | 品番, name, variants (LH / RH, 080P …), picture, sounds, 拘束 / 梱包 | — |
| 2 範囲 | crop of the part on the merged canvas (drag), rotation | the crop rectangle on the live canvas |
| 3 検出 (detection) | detector model slot (registry alias), class id → meaning (clip white / black / katabu …), confidence, SAHI slices on/off + size | boxes with class + score |
| 4 分類 (classification) | which detections are cropped, crop size / padding, classifier model, class → OK / NG / 半入れ, threshold | each crop with its class and score |
| 5 端点 (strip ends) | **mode: none / keypoint / bbox edge** (§3.3); keypoint model, which keypoint is the left / right end, limits | the two end points (or "none") |
| 6 ピッチ | the pitch table (below) | pitch lines with P1…Pn and the measured mm |
| 7 判定 (verdict) | expected clip count / class sequence, katabu, NG reason per rule, priority | the verdict as the operator would see it |
| 8 テスト | run the draft on stored results / golden set / uploaded images; diff vs the released version | per image: released vs draft verdict |

### 3.2 Pitch table (what was asked for)

| | P1 | P2 | … | P6 | TOTAL |
|---|---|---|---|---|---|
| From → to | left end → clip 1 | clip 1 → clip 2 | … | clip 5 → right end | left end → right end |
| **Nominal (mm)** | 15.0 | 41.0 | … | 20.0 | 317.0 (= sum, or set by hand) |
| **Judging ± (OK / NG)** | 3 | 2 | … | 3 | 10 |
| **Displayed ±** | 3 | 2 | … | 3 | 10 |

* **Nominal values are edited here**, in the part file. This is the drawing value and must be the same on every
  station. The per-PC override stays for tolerances only (the 「ピッチ規格と公差」 card).
* **TOTAL on / off** per part (`pitch_chain.total`). Switching it adds or removes the TOTAL column, its nominal
  and its tolerances. The MySQL `detected_pitch` list follows: total last when on, as legacy did.
* Add / remove a clip inserts or removes a column; the expected clip count follows.
* 「良品から学習」: K good parts → proposed nominal = mean, with min / max / σ; accepted per column.
* Asymmetric tolerance (−0.5 / +1.5): **done 2026-12-09** (`tol` = + side, `tol_minus` = − side; per PC on the
  pitch card). The editor adds the same switch for the part file values.

### 3.3 Strip ends: with or without (KENGEN vs クリップ挿入機)

The two 5A45 inspections differed only in this: KENGEN found the strip ends with a keypoint model (pitches
end → clip 1 … clip n → end, plus TOTAL); the clip-insertion machine (CLIPSOUNYUUKI) judges only clip → clip.
On the 端点 tab this is one choice per part / variant:

| Mode | Pitch chain | Pitch table columns |
|---|---|---|
| **none** (CLIPSOUNYUUKI) | clip 1 → clip 2 → … → clip n | n − 1 columns; TOTAL (if on) = clip 1 → clip n |
| **keypoint** (KENGEN, 828387YA6A) | left end → clips → right end | n + 1 columns; TOTAL = end → end |
| **bbox edge** | the outer edges of the first / last detection | as keypoint |

**Decided 2026-12-09:** no jig-position check; "none" judges clip→clip only.

Switching the mode re-labels the columns (P1 = "clip 1 → clip 2" instead of "end → clip 1") and asks for the
nominal values of the new / removed columns. A part can be cloned and only the mode changed, which is exactly
how KENGEN and CLIPSOUNYUUKI relate. Engine side: `pitch_chain` already takes the chain from the detections
alone; the editor only adds or removes the end-point step and its references.

### 3.4 Where it is saved

**Changed 2026-12-09 (user: no duplicate data):** one copy of each part. The editor keeps a **draft** while
editing; **release** (Engineer mode) writes the part file in `config/parts/` itself and keeps the previous file as
a read-only backup in `data/parts/<file>/history/<time>.yaml` (「戻す」 = rollback; backups are never inspected).
Per-PC values stay overrides in `data/settings/`. The export package (done) carries the edited files to another
PC or back to git; `update.ps1` leaves a station with local part changes alone.

### 3.5 Build order

1. Versioned station part store (`data/parts/`, draft / release / rollback) + audit log.
2. Pitch + 端点 tabs (nominal, TOTAL, tolerances, add / remove clip, strip-end mode) — the most requested. Tabs 3–5 reuse the existing
   step parameter schemas (`StepParams` JSON schema → forms), so new step types get a form for free.
3. Detection / classification / end-point tabs with the live per-step drawing.
4. Test tab (replay + diff) and the release gate.
5. MCP tools on top of the same services (§2).

**Questions**

1. Is releasing on the station (versions in `data/parts/`) right, or should released parts also be written back
   into `config/parts/` on that PC?
2. Asymmetric tolerances (−/+ different): needed now?
3. Who may release: everyone in Engineer mode (PIN), or a separate approver?
