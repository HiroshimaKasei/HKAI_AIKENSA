# Status and next steps (handoff)

Last updated **2026-12-09**. Read this first when you pick the work up again, then `AGENTS.md` (rules, map) and
`docs/DECISIONS.md` (why things are the way they are). Keep this file current: it is the to-do list between sessions.

## Where the project stands

- **Phase 0 / 1a / 1b done:** station config, cameras (IC4 / OpenCV / simulated), SiO + simulated I/O, calibration
  (lens + homography + merge, legacy import), recipe engine with legacy parity, model registry / import / linking,
  Settings page (camera roles, image controls, crop regions).
- **Phase 2 core done, tested on simulated hardware only** (station `devcalib`):
  - 品番選択 and 検査 screens. 検査 opens on the **live merged view** (both cameras in one image), switches to the
    result image after an inspection, and shows the **pitch strip** under the image.
  - Inspection cycle (`runtime/production.py`), counters derived from the results DB, 拘束 / 梱包 prompts.
  - Local results DB (SQLite) + nama / kekka images + MySQL outbox and sender (`results/mysql_writer.py`).
  - **Settings → PLC入力:** poll interval + debounce. These are applied live and saved per PC in
    `data/settings/<station>/io.yaml`.
  - **Settings → MySQL:** host / port / user / password, saved per PC in `data/settings/mysql.yaml`. The password
    is DPAPI-encrypted. Also ON / OFF, a read-only 接続テスト, and the test partName `AIKENSA_TEST` on dev /
    devcalib / lab.
  - **品番・レシピ管理 page** (`/engineering/parts`): 拘束 / 梱包 interval per part per station (0 = none).
  - Dashboard: cam1 / cam2 side by side.
  - `mysql-connector-python` installed; `mysql` is now a default extra of `setup.ps1`.
- `.\scripts\check.ps1`: **all checks passed** on 2026-12-09 (lint, format, pytest, configs, API types, UI build).

## Next steps, in order

1. **After the GPU replacement on this PC** (was an NVIDIA T1000 4 GB, driver 473.81, torch `cu118`):
   1. Install the NVIDIA driver for the new card.
   2. Run `.\scripts\setup.ps1`. It detects the driver and picks `cu126` (driver ≥ 560.76) or `cu118`.
   3. Run `backend\.venv\Scripts\python.exe -m aikensa ml check`: `gpu_ok True` with the new card name.
   4. **Inspection test** (the user asked to wait for the new GPU). Start the `aikensa-devcalib` preview from
      `.claude/launch.json` (port 8011). Select a part, enter 社員番号 / PPMS, and press 検査. Check:
      - the verdict, the kekka image and the pitch strip (values / red NG cells were not yet seen with a real
        result);
      - the cycle time (CPU was 5.9 s per part on the T1000 PC);
      - a PLC trigger from the I/O page.
      Then try the station `lab` with the two real IC4 cameras.
2. **Real MySQL check (waiting for the user).** The user types the server, user ID and password in Settings →
   MySQL, chooses ON and presses 保存. Claude must not type passwords and must not copy anything from the legacy
   `mysql/id.yaml`. Then:
   1. 接続テスト (read-only): server version, table `AIKENSAresults.inspection_results` has the legacy columns, and
      the row count.
   2. On a test station (devcalib, partName forced to `AIKENSA_TEST`), press +1 on the counter once. This writes one
      `MANUAL` row and needs no inference. Check that it arrives: the outbox `pending` count goes to 0 and
      接続テスト shows 1 more `AIKENSA_TEST` row.
   3. **Never delete or update anything on the server**, and never send rows with a real part name from a test
      station.
3. Results history screen (`/results`; the API `/api/results` already exists).
4. Real-hardware run on a production station (7号機 / 2・3号機): real SiO unit, real cameras, PLC button timing.
5. Phase 1c: part / recipe editor (the 品番・レシピ管理 page is its start).

## Not verified yet (say so when reporting)

- A real SiO unit and a real MySQL server.
- The pitch strip with real values. It uses the same fields as the earlier pitch table, which was checked with a
  real result.
- Sound in the WebView2 station window. Browsers may block sound until the page is clicked once.

## Open questions for the user (docs/DECISIONS.md "Open")

- 6: can 2号機 / 3号機 move from DirectShow to IC4?
- 7: MCP permissions.
- 11: MySQL details (RECHECK on the dashboard, deltaTime / total_length, placeholders, English reason texts).

## Local state on this PC (not in git)

- Dev data in `data/`:
  - 2 result rows in `data/db/`, with images in `data/images/`, from the 2026-12-08 devcalib e2e test;
  - `data/settings/devcalib/production.yaml` (part + test values `9999` / `TEST-001`).
  It is safe to delete.
- `.claude/launch.json`: preview configs `aikensa-lab` (8010) and `aikensa-devcalib` (8011).
- The git repository was initialised by the user. Commit only when asked; there is no remote yet. The user creates
  the GitHub repo after confirming the program is finished.
