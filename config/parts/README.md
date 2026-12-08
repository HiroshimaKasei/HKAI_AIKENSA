# config/parts

One YAML file per part (or part family with `variants:`): `config/parts/<CUSTOMER>/<VEHICLE>/<NAME>.yaml`.
Schema: `backend/src/aikensa/domain/recipe.py`; step types: `GET /api/steps` or `backend/src/aikensa/engine/steps.py`.

| File | Recipes | Legacy |
|---|---|---|
| `MMC/M_5A45/828XXW0X0P_KENGEN.yaml` | `/090P` (82833W090PKENGEN), `/080P` (82832W080PKENGEN) | 23GO widgets 11, 12 |
| `MMC/M_5A45/828XXW0X0P_CLIPSOUNYUUKI.yaml` | `/090P`, `/080P`, `/050P`, `/040P` | 23GO widgets 13–16 |
| `NISSAN/M_J42U/828387YA6A.yaml` | `/RH` (828387YA6A), `/LH` (828397YA6A) | 7GO widgets 41, 42 |
| `NISSAN/M_JC2D/808387UA1A.yaml` | `808387UA1A` | 23GO widget 17 |
| `MMC/M_5A45/5902A509.yaml` | `/LH` (5902A509), `/RH` (5902A510) | 23GO branch `origin/v0.1.0` widgets 5, 6 (7GO 45, 44 preview only) — **not runnable yet**: no checkpoints (ends: keypoint model to be trained) |
| `MMC/M_5A45/5819A107.yaml` | `5819A107` | 23GO branch `origin/v0.1.0` widget 8 (7GO 46 preview only) — **not runnable yet**: end-keypoint model to be trained |
| `SUZUKI/M_YT3/8462284S00.yaml` | `8462284S00` | 23GO branch `origin/v0.1.1_gaikan` widget 13 (7GO 47 preview only) — ends from the 7GO keypoint model, unverified |

Validate: `backend\.venv\Scripts\python.exe -m aikensa parts check`. Checkpoints: `config/models/legacy.yaml`.
