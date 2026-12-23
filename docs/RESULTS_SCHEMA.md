# Results schema — legacy MySQL row and the new local DB

A monitoring dashboard on another PC reads MySQL `AIKENSAresults.inspection_results`, so every row the new
program sends there has **exactly** the legacy columns, types and value formats (docs/DECISIONS.md). The row is
built by `backend/src/aikensa/results/mysql_legacy.py` (`build_legacy_row`), tested against real legacy rows in
`backend/tests/test_mysql_legacy.py`. The new local results DB (Phase 2) keeps the full truth and may add
columns. MySQL gets one new column, `machineNo` (user decision 2026-12-09, below); nothing else on the server
is ever ALTERed.

Sources (read-only): 7GO `aikensa/core/thread/inspection_thread.py:250-321, 2320-2370`, 23GO
`aikensa/thread/inspection_thread.py:393-464, 1779-1828`, and both legacy SQLite DBs
(`aikensa/inspection_results/database_results.db`, 7GO 235 251 rows, 23GO 508 255 rows, sampled 2026-12-08).

## Legacy table `inspection_results`

Both apps run the same `CREATE TABLE IF NOT EXISTS` on MySQL (`id INTEGER PRIMARY KEY AUTO_INCREMENT`, every
other column `TEXT` except two `REAL`). Both INSERT the same 14 columns in the same order (the SQLite INSERT
spells the first one `partname`, the MySQL one `partName`; MySQL and SQLite column names are case-insensitive).

| Column | Type | Format (Python that produced it) | Example OK / NG |
|---|---|---|---|
| id | INTEGER AUTO_INCREMENT | server | — |
| partName | TEXT | widget result folder = recipe `legacy.result_dir` | `828387YA6A`, `82833W090PKENGEN` |
| numofPart | TEXT | `str([ok, ng])` today's total for the part | `[520, 0]` |
| currentnumofPart | TEXT | `str([ok, ng])` operator counter | `[50, 0]` |
| timestampHour | TEXT | local `%H:%M:%S` | `13:05:35` |
| timestampDate | TEXT | local `%Y%m%d` | `20261127` |
| deltaTime | REAL | legacy: always `0.0` (never measured). AIKENSA: seconds since the previous inspection on the same machine | `0.0` / `12.437` |
| kensainName | TEXT | inspector number as typed; `None` if never typed (`''` if typed then cleared) | `10819`, `None` |
| detected_pitch | TEXT | `str(list)` of pitches rounded to 0.1 mm, spec order, total last when the spec has one; `None` element = not measured | `[14.1, 131.8, …, 21.2, 741.1]` |
| delta_pitch | TEXT | `None` for most parts; 7GO P658207LE0A: `str(list)` of measured − spec (0.1 mm, `-0.0` occurs); 23GO 808387UA1A / 828447UA0A wrote the clip-id flags here | `None` |
| total_length | REAL | always `0.0` (the total is the last `detected_pitch` element) | `0.0` |
| resultpitch | TEXT | `str(list)` of 0/1 per pitch | `[1, 1, 1, 1, 1, 0, 1, 1, 1, 1]` |
| status | TEXT | `OK`, `NG`, `MANUAL` (counter edited by hand), `COUNTERRESET` | `OK` / `NG` |
| NGreason | TEXT | legacy text (English upper case, some 7GO parts Japanese); OK rows `''` (23GO KENGEN / CLIPSOUNYUUKI: `None`) | `CLIP PITCH NG`, `ピッチ不良` |
| ClipInsertionMachine | TEXT | in the CREATE TABLE, never written by 7GO / 23GO (NULL). **Another program writes it** (server 2026-12-09: 611 180 of 3 015 272 rows; `7`, `23`, `21`, `None`, `MANUAL`, `COUNTERRESET`; lately part 8462284S00 and dailyTenken01-03). Legacy, to be deleted later (user 2026-12-09): AIKENSA never reads or writes it | NULL / `7` |
| PPMS | TEXT | as typed; `None` if never typed; `Null` where the code path did not pass it (23GO KENGEN, daily check) | `00028787`, `None`, `Null` |
| machineNo | INT NULL | **added by AIKENSA** (`aikensa mysql add-columns --apply`, on the real server 2026-12-09): 号機 number set on each PC (Settings → MySQL); NULL for legacy rows and PCs without a number | `7`, `2`, `3` |

`MANUAL` rows: `detected_pitch`, `delta_pitch`, `resultpitch`, `status`, `NGreason` **and PPMS** = `MANUAL`,
counters after the edit. `COUNTERRESET` rows: the same five columns = `COUNTERRESET`, `currentnumofPart` =
`[0, 0]`, PPMS = operator PPMS (`None` if empty; 23GO wrote `COUNTERRESET`).

**7GO vs 23GO.** Same MySQL CREATE TABLE and INSERT. Differences are in the values only: 7GO wrote some reasons
in Japanese (`ピッチ不良`, `型部未検出`, `製品は見つかりません`, …) and `''` for OK reasons; 23GO wrote English
only and `None` for OK reasons of KENGEN / CLIPSOUNYUUKI; 23GO KENGEN / daily check rows have PPMS `Null`. The
23GO *SQLite* table predates `ClipInsertionMachine` (columns added by ALTER), the 7GO SQLite table has it; no
row in either DB has a value in it.

**Real server (read 2026-12-09):** MySQL 8.0.46, InnoDB, 3 015 272 rows (~377 MB), only a primary key on
`id`. Column order on the server differs from the CREATE TABLE above (`resultpitch` is last); harmless, every
INSERT names its columns. `deltaTime` is `0` in every row. The database also holds
`AGC_tapehari_inspection_results` (another program).

## New program

The MySQL row keeps the legacy columns and value formats, but in **one format for every part and station**
(user decision 2026-12-10: the per-part variants above are not reproduced; the server side is adjusted where it
differed):

- Missing inspector / PPMS: `None` (never `Null`). OK rows: `NGreason` `''` (never `None`).
- **NGreason** = the reason code's `mysql` text in `config/reasons.yaml`: English upper case, one text per code,
  the same on every part (e.g. `CLIP PITCH NG`, `PART IS NOT FOUND`, `CLIP TYPE NG`); no Japanese, no per-part
  text. Recipes' `legacy.reasons` only map old legacy texts to codes (replay / parity reports).
- **delta_pitch** = measured − nominal per value (0.1 mm) for **every** part whose pitches were measured against
  the nominal values; `None` otherwise (part not found, table not matching the nominal values).
- **total_length** = the measured total length (the pitch table's `TOTAL` value) when the part measures one,
  else `0.0`.
- **RECHECK** is written with status `RECHECK` (not NG) and its reason; the `[ok, ng]` counters do not include it.

Other deliberate differences, all inside the legacy formats:

- **Measured values as measured** (AGENTS.md rule 6): a part that is not found gives `[]`, not legacy's
  all-zero lists; an unmeasured pitch is `None` inside the list.
- **Inspector / PPMS** are stripped (`" 10821 "` → `10821`); a missing one is written as `None` — the real
  `None` and `input_status` are only in the local DB.
- **Test stations** (`mysql.part_name_override`, set to `AIKENSA_TEST` in dev / devcalib / dev8 / lab and in the
  `simulated` kind of machine) write that partName instead of the part's, so test rows never count as production. The writer only INSERTs: nothing on
  the server is ever updated, deleted or ALTERed.
- **deltaTime** = seconds from the previous inspection on this machine (any part) to this one, as measured
  (breaks and overnight gaps included, so the server can filter them); `0.0` for the first inspection of a new
  local DB and for MANUAL / COUNTERRESET rows. With an inspection layout (検査ビルダー) one press writes one row per part,
  all with the same timestamp and the same deltaTime: take one row per timestamp before adding deltaTime up.
- **machineNo** (added column): the server table gets it with
  `ALTER TABLE inspection_results ADD COLUMN machineNo INT NULL DEFAULT NULL` — nullable, at the end, so the
  legacy apps (they name their 14 columns in the INSERT) and existing rows are unaffected. Run it once with
  `aikensa mysql add-columns` (dry run) then `--apply`. The sender reads the table's columns on each
  connection and adds `machineNo` to its INSERT only when the column exists. Station `23go` serves both
  2号機 and 3号機, so the number is a per-PC setting, not a station-file field.

The local results DB adds (Phase 2): station id, recipe id (+ variant), recipe/config hash, `inspector_id` /
`ppms` as real NULLs, `input_status` (`complete` / `no_inspector` / `no_ppms` / `missing`), verdict status
including `RECHECK`, reason **code**, measured values unrounded (pitches, deltas, total, cycle time), model
alias → SHA256 per model used, image paths (`nama` / `kekka`), MySQL outbox state. Also `trigger`
(what started it) and `decided_by` (the verdict rule that decided); on branch `universal` `layout`, `position` (1 = P1) and `press`
(the same for all parts of one press).
Images are kept N days (設定 → 画像の保存, default 30, 0 = keep); after that the files are deleted but the DB row
keeps its paths, so an image path may point to a deleted file (the API reports `image_raw_exists` /
`image_result_exists`). Rows and the MySQL outbox are never deleted by this cleanup.

| Local DB | → MySQL column |
|---|---|
| recipe `legacy.result_dir` (else part number) | partName |
| daily / session (OK, NG) counters | numofPart / currentnumofPart |
| timestamp (local) | timestampHour / timestampDate |
| seconds since the previous inspection here | deltaTime |
| 号機 number of this PC (`data/settings/mysql.yaml`) | machineNo (added column) |
| inspector_id (NULL → `None`) | kensainName |
| pitches (0.1 mm) | detected_pitch |
| pitch deltas (every part; `None` when not measured) | delta_pitch |
| measured TOTAL (when the part has one) | total_length (else `0.0`) |
| per-pitch OK flags | resultpitch |
| status (OK / NG / RECHECK) / row kind | status |
| reason code → `mysql` text of config/reasons.yaml | NGreason |
| ppms (NULL → `None`) | PPMS |
| input_status, recipe id, model SHAs, image paths, … | — (local only) |
