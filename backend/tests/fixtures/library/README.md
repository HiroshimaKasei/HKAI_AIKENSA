# Part library fixtures (the part files as they left git on 2026-12-11)

Part files are per PC since 2026-12-11: `data/parts/<CUSTOMER>/<VEHICLE>/<NAME>.yaml` (not in git; a new PC gets them
from a part package .zip). These copies are reference recipes for the tests (legacy parity, MySQL texts, editors);
the app never reads this folder. One YAML file per part (or part family with `variants:`).
Schema: `backend/src/aikensa/domain/recipe.py`; step types: `GET /api/steps` or `backend/src/aikensa/engine/steps.py`.

| File | Recipes | Legacy |
|---|---|---|
| `MMC/M_5A45/828XXW0X0P.yaml` | W/STRIP-RR DOOR after manual insertion: `/090P` LH, `/080P` RH, `/050P` LH, `/040P` RH (all clips incl. holes, katabu) | 23GO branch `v0.1.0_2go3go` widgets 5–8 — the legacy hand picking-order interlock is dropped (user 2026-12-09) |
| `MMC/M_5A45/828XXW0X0P_CLIPSOUNYUUKI.yaml` | W/STRIP-RR DOOR: `/090P` LH, `/080P` RH, `/050P` LH, `/040P` RH (clip→clip pitches only, no strip ends) | 23GO widgets 13–16 |
| `NISSAN/M_J42U/828387YA6A.yaml` | `/RH` (828387YA6A), `/LH` (828397YA6A) | 7GO widgets 41, 42 |
| `NISSAN/M_J42U/808387YA0A.yaml` | `/FR` (808387YA0A), `/RR` (828387YA0A) — both RH parts | 7GO widgets 37, 38 |
| `NISSAN/M_J42U/828387YA1A.yaml` | `/RH` (828387YA1A), `/LH` (828397YA1A) — lock, marking colour checked strictly | 7GO widgets 39, 40 |
| `NISSAN/M_J42U/731957YA0A.yaml` | `731957YA0A` roof | 7GO widget 36 |
| `NISSAN/M_J42U/658107YA0A.yaml` | `658107YA0A` rad core | 7GO widget 43 |
| `NISSAN/M_J42U/828387YA6A_KATABU_NASHI.yaml` | `/RH` (828387YA6A), `/LH` (828397YA6A) without katabu: 8 clips, both ends | 7GO widgets 48, 49 — never ran in production, **check on real parts** |
| `NISSAN/M_P13C/658207LE0A.yaml` | `658207LE0A` hood seal: 4 pitches (dx) + 4 clip heights + total | 7GO widget 35 |
| `NISSAN/M_JC2D/808387UA1A.yaml` | `808387UA1A` | 23GO widget 17 |
| `NISSAN/M_JC2D/828447UA0A.yaml` | `828447UA0A` | 23GO widget 18 (7GO 18 copy unused) |
| `NISSAN/M_JC2D/6582X7UX0A.yaml` | hood seals `/UA0A_LH` (658217UA0A), `/UA0A_RH` (658207UA0A), `/UJ0A_LH` (658217UJ0A), `/UJ0A_RH` (658207UJ0A) | 23GO branch `origin/v0.1.0` widgets 9–12 (7GO pages 30–34 never ran) — part ends from the unused keypoint checkpoints, **check on real images** |
| `MMC/M_5A45/5902A509.yaml` | `/LH` (5902A509), `/RH` (5902A510) | 23GO branch `origin/v0.1.0` widgets 5, 6 (7GO 45, 44 preview only) — **not runnable yet**: no checkpoints (ends: keypoint model to be trained) |
| `MMC/M_5A45/5819A107.yaml` | `5819A107` | 23GO branch `origin/v0.1.0` widget 8 (7GO 46 preview only) — **not runnable yet**: end-keypoint model to be trained |
| `SUZUKI/M_YT3/8462284S00.yaml` | `8462284S00` | 23GO branch `origin/v0.1.1_gaikan` widget 13 (7GO 47 preview only) — ends from the 7GO keypoint model, unverified |

Validate: `backend\.venv\Scripts\python.exe -m aikensa parts check`. Checkpoints: `config/models/legacy.yaml`.

KENGEN (23GO widgets 11, 12, with strip-end keypoints) was retired on 2026-12-09. Its recipe is kept as a
legacy-parity test fixture in `backend/tests/fixtures/parts/`.

Fields worth knowing (full schema in `domain/recipe.py`):

- `side: LH | RH`: colour, and LH / RH side by side on 品番選択. Variants override it.
- `thumbnail: <file>.jpg`: picture next to the part file. Without it, `<file>.<variant>.jpg` or `<file>.jpg`
  is used. That is where the 品番・レシピ管理 page saves an uploaded picture. **On a station PC, uploads and
  imported packages write into this folder.** Commit them from an office PC if they should be in the library.
- `tolerance_check.display_tol`: the tolerance shown to the operator (screen and kekka image). `tol` decides OK / NG.
  Both can be overridden per PC on 品番・レシピ管理 (`data/settings/<station>/parts/<file>.yaml`, `pitch:`).
