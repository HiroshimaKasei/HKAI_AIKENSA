# config/sounds

Sounds the operator screen plays: OK / NG results and the count prompts 拘束 (bundle the parts) and
梱包 (put the parts into the box). `sounds.yaml` names the default file per role; a part file can choose
another file from this folder under `operator:` (schema: `backend/src/aikensa/domain/recipe.py`,
`OperatorConfig`). `aikensa parts check` fails when a part file names a file that is not here.
The UI gets the list from `GET /api/sounds` and a file from `GET /api/sounds/{name}`.

Only plain file names (`.wav`, `.mp3`, `.ogg`, no folders) are served. Keep the folder small: add a file only
when a part file or `sounds.yaml` uses it.

| File | Used for | Source |
|---|---|---|
| `positive_interface.wav` | OK (default) | Mixkit free sound effects, copied from legacy `AIKENSA23_GO/aikensa/sound/` |
| `mixkit-classic-short-alarm-993.wav` | NG (default) | Mixkit, legacy (same) |
| `mixkit-bell-notification-933.wav` | 拘束 / bundle (default, legacy `keisoku_sound`) | Mixkit, legacy (same) |
| `mixkit-software-interface-back-2575.wav` | 梱包 / pack (default, legacy `konpou_sound`) | Mixkit, legacy (same) |
| `mixkit-software-interface-remove-2576.wav` | 828387YA6A bundle every 10 (legacy 7GO `ok_count_10_sound`) | Mixkit, legacy (same) |

Licence: the `mixkit-*` files and `positive_interface.wav` come from <https://mixkit.co/free-sound-effects/>
(Mixkit free licence; see `copyright.txt`, copied unchanged from the legacy sound folder).
Other legacy sounds (do–si notes, `tabanete.wav` 束ねて voice, picking chimes) are in
`AIKENSA7GO/aikensa/core/config/sound/` if a part needs them later.
