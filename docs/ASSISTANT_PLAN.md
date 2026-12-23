# Plan: local AI guide (text and voice) and MCP server

Status, 2026-12-23: **phase 0 (trial), phase 1 (MCP commands) and phase 2 (typed chat with the local AI, §14) are done; since
2026-12-16 also voice, talking with her name, operating behind はい / いいえ and memory (§15).** Everything is off until someone
switches it on in 設定 → エージェント (MCP) or 設定 → アシスタント. The rest of phases 3–6 (edit commands, access from other PCs) is a
proposal and starts only after the user says so.

How numbers are marked: **[M]** measured on this PC (RTX 5060 8 GB) today, **[S]** published by someone else (link in
§13), **[E]** my estimate.

---

## 1. Recommendation

**Go.** Build an optional assistant that runs fully offline on the station PC. **You type or speak**, and it answers in text and,
if you want, aloud. It knows the complete worker manual, can look at pictures, and can operate AIKENSA through the MCP commands.
In the trial a spoken answer started after **1.0 second** (slowest 1.6 s), using **5.0 GB** of GPU memory [M].

**It explains the worker's work only:** daily check, choosing a part, inspection, results, prompts, what to do when something
is wrong. Detailed adjustment belongs to engineers: it answers 「それはエンジニアの作業です。エンジニアに連絡してください。」
(your instruction of 2026-12-15).

| Part | Choice | Why |
|---|---|---|
| AI model | **Qwen3.5-4B**, Q4_K_M, with its picture module | Passed the trial. The 9B is stronger but needs about 7 GB [E]. |
| Reading memory (context) | **16k** word-pieces on 8 GB, **32k** on 12 GB | The whole worker manual with the commands takes 7–7.6k [M], so it is **always fully in view**. The rest is for the conversation and pictures. |
| Runs the model | **llama.cpp `llama-server`** as a child process | Stopping it frees its GPU memory [M]. MIT licence. |
| Harness (conversation + tools) | **Our own small loop inside the AIKENSA backend** + the official `mcp` package | We need exact control over "inspection first" and confirmations. No second server or second UI. |
| Speech in | **Whisper large-v3-turbo** on both cards | Only 0.8 GB and 0.2 s [M]. With light noise, Japanese errors were 5 % against 14 % for small [M]. |
| Speech out, Japanese | **VOICEVOX ずんだもん** on the **CPU**, other voices selectable | No GPU memory. First sound after about 0.5 s [M]. |
| Speech out, English / Indonesian | **Supertonic 3** on the CPU | VOICEVOX speaks only Japanese. 0.3–0.7 s per sentence [M]. |
| Default | **Off** | Until someone turns it on, AIKENSA works exactly as today. |

What the trial showed, and what it means for the build:

1. **The assistant must pause during an inspection.** While it wrote, an inspection took 667 instead of 328 ms. With the pause
   it took 325 ms: no loss [M]. **Not solved yet:** while it *reads* a long text, the pause did not help (657 ms). A normal
   question is read in 0.1 s, so this concerns the start, a language change and pictures (§4).
2. **AIKENSA has to release old models.** After using every part it held 3.8 GB [M], because models are never unloaded. On an
   8 GB card that leaves no room for the assistant. The fix is small and belongs to this plan.
3. **Actions need a はい / いいえ.** It chose the right command in 34 of 34 orders, but 2 of 15 *questions* would also have
   triggered one: "The inspect button does nothing" made it want to press the button [M].
4. **It still invents a number now and then.** Asked for the maximum parts per hour, it made up "1.2 seconds" and "about 5000" [M].
   So the program checks every number before it is shown or spoken (§7).

---

## 2. Decisions

**Decided by the user on 2026-12-15:**

1. **Confirmation: yes.** It asks 「はい / いいえ」 before it presses 検査 or changes a number.
2. **Customers: hide nothing, show all.** Customer mode sees the same data as the worker mode. No demo part is needed.
3. **ずんだもん voice: allowed inside our company with the credit 「VOICEVOX:ずんだもん」**, per the summary of the terms the user
   sent on 2026-12-15 (§11). A machine with this voice for another company needs a separate check first.
   **The picture is never shown**: "dont show zundamon picture".
4. **Microphones:** the user prepares them.
5. Earlier the same day: the trial download, the model as a setting (§10.1), and no engineer topics in the local AI. So the local
   AI cannot change part settings at all.

6. **Phase 1 started** (MCP commands, no AI): "Start phase 1". Done the same day, see §12.

**Still open:** whether customer mode (phase 5) may operate. Recommended and planned: **no, reading only** (§8). The user can change it.
**The start of phase 3** also needs the user's OK.

---

## 3. How it fits together

```
Screen (button, chat, はい/いいえ) ── AIKENSA backend ── inspection engine (always first)
                                        │
                                        ├─ Assistant: on/off, conversation loop, confirmations, log
                                        ├─ MCP server: the commands of §5  ◄── also Claude or another agent
                                        │
              started only when ON ─────┼─ llama-server.exe   (GPU)  Qwen3.5-4B + pictures
                                        └─ speech process     (GPU + CPU)  Whisper, VOICEVOX, Supertonic
```

- **Separate processes.** If the assistant crashes, the inspection goes on. Whisper also ships its own NVIDIA files, which
  could clash with the ones the inspection uses; a separate process avoids that.
- **Everything stays on the PC.** The helper processes listen only on 127.0.0.1. No internet is needed after installation.
- **One set of commands.** The voice assistant and outside agents use the same MCP commands with the same limits.

### Choices compared

| Model (16k context) | GPU memory [E] | Tool-use score (BFCL) [S] | Verdict |
|---|---|---|---|
| Qwen3.5-2B | 2.4 GB (24k) [M] | 43.6 | **Not recommended**: failed the trial of 2026-12-15 (below) |
| **Qwen3.5-4B** | **3.8 GB [M]** | **50.3** | **Recommended**, passed the trial |
| Qwen3-VL-4B | 4.7–5.8 GB | not found | Second choice if 3.5 has problems with pictures |
| Qwen3.5-9B | 7.0 GB | 66.1 | Over the 6 GB limit; possible on 12 GB by raising the limit (§10.1) |

Qwen4 exists only as a 35B model today. The model is a setting, so a smaller Qwen4 can replace this one later.

**4B against 2B, same tests, same version of AIKENSA, each question asked 3 times, 2026-12-15 [M]** (details in §13):

| Test | Qwen3.5-4B | Qwen3.5-2B |
|---|---|---|
| Worker questions: Japanese / English / Indonesian | **73 of 78 / 19 of 24 / 20 of 21** | 35 of 78 / 14 of 24 / 13 of 21 |
| Engineer questions sent to the engineer | **36 of 39** | 22 of 39 |
| Orders done right (quick mode) | **101 of 102** | 80 of 102 |
| Questions wrongly taken as an order (quick mode) | **5 of 45** | 12 of 45; on 「検査しないで」 it pressed 検査 in 2 of 3 runs |
| Answers with an invented number | **0 of 162** | 7 of 162 |
| Pictures: OK / NG read correctly | 18 of 18 | 18 of 18, but "no red marks" on 7 of 13 NG pictures |
| "Why this verdict?" for an OK part | **5 of 5 right** | 0 of 5: it named NG reasons that were not there |
| GPU memory, 24k / with Whisper | 4.05 GB / 5.0 GB | **2.4 GB / 3.4 GB** |
| First word / question to first sound | 0.13 s / 0.97 s | **0.07 s** / 0.94 s |
| Writing speed | 105 word-pieces per second | **217** |

**Recommendation: the 4B on the 8 GB and on the 12 GB card.** The 2B saves 1.6 GB, but half of its worker answers are wrong, and
it is not noticeably faster to the first sound. On 12 GB there is no reason for it. On a full 8 GB card, leave out Whisper
(text only, saves 0.9 GB) or do not start the assistant: no answer is better than a wrong one.

| Runtime | Verdict |
|---|---|
| **llama-server** | Full control of memory, pictures and stopping. 0.7–0.8 GB download. |
| Ollama | Easy, good fallback. Less control, 1.8 GB. |
| LM Studio | Closed program; may not be redistributed. |
| vLLM | No native Windows version. |

| Harness | Verdict |
|---|---|
| **Own loop + `mcp` package** | Fits into our backend and UI. |
| AIAvatarKit | Closest ready-made one (VOICEVOX built in). A source of ideas. |
| Pipecat | Good if we later want hands-free talking. No VOICEVOX module. |
| LiveKit Agents, Qwen-Agent, Open WebUI, Open-LLM-VTuber | Need another server, have no audio, or bring their own UI. |

---

## 4. GPU memory and "inspection first"

| | 8 GB card | 12 GB card (RTX 3060) |
|---|---|---|
| Qwen3.5-4B + pictures + reading memory | 3.8 GB (16k) [M] | about 4.3 GB (32k) [E]; 4.05 GB with 24k [M] |
| Whisper large-v3-turbo | 0.8 GB [M] | 0.8 GB [M] |
| VOICEVOX, Supertonic | 0 (CPU) | 0 (CPU) |
| **Assistant total** | **about 4.8 GB** | **about 5.3 GB** |
| Inspection: gauge + the current part | 1.5 GB [M] | 1.5 GB [M] |
| Windows and the AIKENSA window | about 0.8 GB [E] | about 0.8 GB [E] |
| **Left over** | **about 0.9 GB: tight** | **about 4.4 GB** |

All three together (24k, Whisper, VOICEVOX) used 5.0 GB in the trial [M]. On this PC, Windows and the open programs used
1.3–1.4 GB today [M], so an 8 GB station should not run other large programs.

**Text only** (no microphone) needs no Whisper: about 3.8–4.3 GB.

**If memory is short**, the assistant gets smaller in this order: Whisper small (0.4 GB, but clearly worse in noise), then
text only without Whisper, then it does not start and says why. Qwen3.5-2B is no longer a step here: it failed the trial (§3). Whisper turbo on the CPU takes 7 s [M] and is not usable. It never takes memory
the inspection needs.

**Inspection always has priority:**

1. The moment the button is pressed, the assistant stops generating and continues after the result. Speech that is already
   made keeps playing, because it runs on the CPU.
2. Writing stops at once [M]. Reading a long text stopped only after about 0.2 s without an inspection running [M], and an inspection
   started in that moment got no benefit. So the manual is read once at the start and only while no inspection runs (about 2 s),
   and pictures are sent only between inspections. If the button is pressed in that moment anyway, this one inspection can take up
   to twice as long. **Solved in phase 2:** the model process is frozen at the press and goes on after the result, also while it
   reads (§14). Speech recognition takes 0.2 s [M]; a new one waits during an inspection.
3. Free GPU memory is checked before the assistant starts and before a new part is loaded.
4. If an inspection ever runs out of GPU memory, AIKENSA closes the assistant and repeats the inspection once.

**Test to pass:** with the assistant talking, inspection time may grow by at most 10 % (median and slowest 5 %).

---

## 5. MCP server and all commands

### 5.1 How it is started

| Command | Use |
|---|---|
| *(nothing to start)* | The MCP server is part of AIKENSA at `http://127.0.0.1:8000/mcp` while it is switched on |
| `aikensa mcp connect` | Connects Claude Code / Claude Desktop on this PC to the running AIKENSA (stdio) |
| `aikensa mcp tools [--area inspection]` | Lists the commands that are on, with inputs |
| `'{"value":"12345"}' \| aikensa mcp call set_ppms -` | Runs one command by hand, for testing (PowerShell; `-` reads the inputs from the pipe) |

`aikensa` stands for `backend\.venv\Scripts\python.exe -m aikensa`. Access from other PCs is refused; later it would need a
token created on the Settings page. `http://127.0.0.1:8000/mcp?access=read` (or `mcp connect --read-only`) limits a connection to R.

### 5.2 Types and rules

| Type | Meaning | Local AI, worker | Local AI, customer | Outside agent (for example Claude, used by an engineer) |
|---|---|---|---|---|
| **R** read | Looks only | areas A–G | areas A–G, same as worker | on |
| **T** test | Runs the AI on an image; nothing is counted or stored | never | never | on |
| **O** operate | What a worker does on the screen | areas C–E and N, confirmed | **never** (recommended, the user can change it) | **off** until switched on |
| **E** edit | Changes settings or part files | **never** | never | **off** until switched on, confirmed |

**The local AI gets only areas A–G and N.** Areas H–M are engineer work: they exist in the MCP server for outside agents, and the
local AI does not even see that they exist.

- **Each area below has its own on/off switch** in 設定 → エージェント (MCP). A command that is off is not shown to the AI at all.
- **Confirmation is enforced by the program, not by the AI.** A command marked ✔ only creates a card such as
  「PPMS を 12345 に変更します。はい / いいえ」. It runs when a person presses はい or says it, and expires after 20 s.
- **Same rules as the screen.** Commands call the same functions, so "inspection running", "no employee number" or a wrong
  value is refused in the same way.
- **The engineering password** (設定 → ロック): while engineering is locked, `test_part`, `run_detection`, `capture_image` and
  `get_settings` are refused until somebody unlocks on this PC's own screen (`ENGINEERING` in `assistant/service.py`).
- **Inspection layouts** (検査ビルダー, branch `universal`): the state commands name the layout, the last result of every position
  and the count and PPMS of each part number; `press_inspect` inspects the whole layout; `confirm_prompt` confirms the prompt
  that is open. With several part numbers `set_ppms` and the count commands are refused (each part has its own; the screen has
  them). No command selects a layout yet.
- **Everything is logged:** time, who (assistant or agent name), command, old and new value. An inspection started this way
  is stored with the source `assistant`. Part-file changes keep the existing backup and 元に戻す.
- **The small model sees at most about 12 commands at a time.** The trial used 11. The list stays the same during a conversation,
  because changing it would make the model read the whole manual again. Outside agents see all that are switched on.

### 5.3 Command list

"Uses" names the existing API route; the MCP server calls the same function behind it. *new* = had no route before phase 1.

**Built in phase 1: every R, T and O command below** (code: `backend/src/aikensa/assistant/`), except `look_at_photo` (needs the chat
of phase 2) and `set_voice`, `set_speech_speed`, `stop_talking` (need the voice of phase 3). **No E command exists yet** (phase 6).
The `look_at_…` commands take no question: the agent gets the picture and looks itself.

**What every answer keeps to** (2026-12-15; a small local model repeats an answer as it is, so it must not be misread):

- `"ok": null` = not measured, or not comparable because the number of distances is wrong (`pitch_note` says which). Only a measured
  value outside its tolerance is `false`. The stored `results` list says `false` for both, so never use it directly.
- **Production and 日常点検 are told apart**: result commands take `kind` (default production; the gauge as `part` means the daily
  check) and say how many gauge measurements they left out. The dashboard counts the same way; the 検査結果 page lists both.
- The program states facts, with a possibility worded as one: "nothing was detected: the part may not be in view".
- Short first: problems before details, only pitches out of tolerance next to a picture, one row per pitch, no file paths.
- A filter says what it matched (part and side), a refusal says where a person switches the command on.

**A. Knowledge and guide**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `search_manual` | question, language | best sections with text and link | *new* search over the manual | R |
| `read_manual_section` | section id | the full section | `frontend/src/help/*.md` | R |
| `explain_reason` | NG code or text | meaning, cause, what a worker does (worker manual only) | `/api/reasons` + manual | R |
| `get_screen_context` | – | open page, tab, selected part | *new*, sent by the UI | R |
| `show_page` | page, tab, section | opens it on the screen | *new* UI event | R |

**B. Dashboard**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_status` | – | what needs attention (daily check, parts not ready, NG in a row), cameras, PLC, MySQL state, commands switched off | `/api/status` | R |
| `get_production_summary` | day | OK / NG / RECHECK, yield, output, NG reasons | `/api/production/summary` | R |
| `get_recent_events` | count | last events | `/api/events/recent` | R |

**C. 品番選択 (select part)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `list_parts` | search text, side | matching parts, ready or why not | `/api/production/parts`, `/api/part-status` | R |
| `get_current_part` | – | part, side, nominals, tolerances | `/api/production` | R |
| `select_part` | part id | new current part | `PUT /api/production/part` | O ✔ |

When several parts match (for example LH and RH), it must ask which one. It never guesses.

**D. 検査 (inspection)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_inspection_state` | – | state, counts, employee no., PPMS, timer, prompt | `/api/production` | R |
| `get_last_result` | – | verdict, reason, every pitch against its tolerance | `/api/production` | R |
| `press_inspect` | – | accepted or why not, then the result | `POST /api/production/trigger` | O ✔ |
| `set_employee_number` (社員番号) | value | old → new | `PUT /api/production/operator` | O ✔ |
| `set_ppms` | value or empty | old → new | `PUT /api/production/operator` | O ✔ |
| `adjust_finished_count` | OK ±n, NG ±n, note | new counts | `POST /api/production/counters` | O ✔ |
| `set_finished_count` | OK and / or NG number | new counts (the program works out the ±) | same | O ✔ |
| `reset_finished_count` | note | count 0 (today's count stays) | same, `reset` | O ✔ |
| `confirm_prompt` (拘束 / 梱包 確認) | – | prompt closed | `POST /api/production/prompt-done` + UI | O ✔ |

Today one API call sets the employee number and the PPMS together. The two commands keep the other value unchanged.
Numbers are read back digit by digit before はい.

**E. 日常点検 (daily check)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_daily_check` | – | positions 1–3, today's result | `/api/daily-check` | R |
| `start_daily_check` | position | page open, position selected | `PUT /api/production/part` | O ✔ |
| `measure_gauge` | – | length, OK / NG | `POST /api/production/trigger` | O ✔ |

**F. 検査結果 (results)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `search_results` | days, part, verdict, reason, kind, text | rows, total, what was left out | `/api/results` | R |
| `get_result` | id | verdict, pitches, steps | `/api/results/{id}` | R |
| `count_results` | same filters, group by reason / hour / day / pitch / part / verdict | counts, what was left out | *new*, from the results store | R |
| `analyze_ng` | result id, or day + part | facts worked out by code: which pitch is off and by how much, whether nothing was detected, whether the reason or the pitch repeats, how often in a row and since when, which step decided | *new*, from the results store | R |
| `download_results_csv` | same filters | starts the download on the screen | `/api/results.csv` | R |

**G. Pictures**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `look_at_last_result` | question | the picture plus its stored verdict and values | `/api/production/last.jpg` | R |
| `look_at_result` | result id, raw or result image | same | `/api/results/{id}/…jpg` | R |
| `look_at_live_view` | part area or one window | the picture now | the live view of 検査 | R |
| `look_at_camera` | camera | the picture now | camera snapshot | R |
| `look_at_photo` | a picture dropped into the chat | what is visible | *new*, not stored | R |

**H. 品番・レシピ管理 (parts and recipes)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_part_settings` | part, section | nominals, tolerances, windows, clips, prompts, AI values | `/api/parts/{id}/…` | R |
| `test_part` | part, image | verdict and steps, nothing stored | `POST /api/parts/{id}/test` | T |
| `set_tolerance` | part, pitch, ± judging / displayed | old → new | `PUT …/pitch` | E ✔ |
| `set_nominal` | part, pitch, mm | old → new | `PUT …/nominal` | E ✔ |
| `set_prompt_interval` | part, 拘束 / 梱包, every n | old → new | `PUT …/operator` | E ✔ |
| `set_part_timer` | part, on / off, seconds | old → new | `PUT …/timer` | E ✔ |
| `set_result_time` | part, seconds | old → new | `PUT …/result-hold` | E ✔ |
| `set_ai_value` | part, step, confidence / size | old → new | `PUT …/inference/{step}` | E ✔ |
| `edit_clips` | part, list of changes | preview, then saved | `…/clip-chain/preview`, `PUT …/clip-chain` | E ✔ |
| `set_window`, `set_crop` | part, step, rectangle | old → new | `PUT …/regions/{step}`, `…/geometry` | E ✔ |
| `add_window_check`, `switch_window_check` | part, check | list of checks | `…/window-checks` | E ✔ |
| `add_variant`, `edit_variant` | part, values | variants | `/api/part-files/{file}/variants` | E ✔ |
| `create_part_draft`, `test_draft`, `publish_part` | source part, numbers | checklist | `/api/part-files…` | E ✔ |
| `undo_part_change` | part | what was undone | `…/undo` | E ✔ |

All of area H is for outside agents only.

**I. モデル管理 (models)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_model_status` | part or none | without part: what is wrong with the parts that are not ready; with part: every model | `/api/part-status`, `/api/parts/{id}/models` | R |
| `list_models` | – | models and history | `/api/models/all` | R |
| `assign_model` | part, slot, model | check first, then linked (older versions stay in the history) | `POST /api/models/assign` | E ✔ |

**J. 検出ビューア (detection viewer)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `run_detection` | part, live / file, step | detections, measurements, picture | `POST /api/parts/{id}/test` | T |

**K. データ収集 (data acquisition)**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_acquisition` | – | folder, source, last images | `/api/acquisition` | R |
| `capture_image` | – | saved file | `POST /api/acquisition/capture` | O ✔ |
| `set_acquisition` | sub-folder, prefix, source | new settings | `PUT /api/acquisition/settings` | E ✔ |

**L. キャリブレーション and I/O**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_calibration_status` | – | per camera: done, old, error | `/api/calibration` | R |
| `get_lens_quality` | camera | coverage, error | `…/intrinsics/quality` | R |
| `get_io_state` | – | inputs, outputs, connection | `/api/io` | R |

**M. 設定, セットアップ, システム**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `get_setup_checklist` | – | what is still missing | `/api/setup` | R |
| `get_settings` | section | values, **never logins or addresses of MySQL** | `/api/settings/…` | R |
| `get_system_info` | – | version, GPU, disk | `/api/system/info` | R |
| `set_display`, `set_running_time_gap`, `set_image_days` | value | old → new | `PUT /api/settings/…` | E ✔ |
| `set_plc_timing`, `set_camera_image` | values | old → new | `PUT /api/settings/io`, `…/controls` | E ✔ |

**N. The assistant itself**

| Command | Input | Returns | Uses | Type |
|---|---|---|---|---|
| `set_language` | ja / en / id | new language of the screen, without a question | *new* UI event | O |
| `set_voice`, `set_speech_speed` | value | new value | *phase 3* | O |
| `stop_talking` | – | silent | *phase 3* | O |

### 5.4 Never available, to anyone

PLC outputs; deleting results, images, parts, variants or models; anything that shows or changes the MySQL login; changing
or overwriting a calibration; downloading or switching the assistant's models; the PLC unit's address; camera roles; 終了 (quit); part-package import; switching off the log.
For worker topics the assistant opens the right page and explains the steps; for the others it says to call an engineer.

This follows your decision of 2026-12-09 that agents get engineer-level abilities. It also proposes answers to the open
question 14 in `DECISIONS.md`: operate and edit are off for outside agents until switched on, a person confirms on the
screen, and agents appear by name in the log.

---

## 6. Typing, talking, and response time

- **Typing works for everything.** The same panel has a normal text field: questions, commands, pictures, はい / いいえ. Text and
  speech share one conversation, so you can speak a question and type the next one.
- **Reading aloud is a switch.** Typed questions are answered in text only by default, spoken ones in text and voice.
- **No microphone needed.** Without one, or with the voice part switched off, it is a normal text chat.

For speaking:

- **Start:** hold the on-screen button or a key (a USB button or foot switch also works). Release to send. A short tap starts
  listening until about 0.9 s of silence.
- **Interrupt:** pressing the button stops the voice at once.
- *(Changed 2026-12-16 by the user: talking mode with her name as the wake word, §15.)* **No wake word** at first. Hands-free listening near machines would react to noise and other people.
- **Language:** follows the screen language (日本語 / EN / ID). Automatic detection is an option, limited to these three.
- **The recognised text is always shown**, so a mishearing is visible. Silence and very short clips are dropped, because
  Whisper invents text for noise.
- **Part numbers and units** are turned into a readable form before speaking. AIKENSA words go into the VOICEVOX dictionary.

| From releasing the button (this PC, RTX 5060) | Typical | Slowest | |
|---|---|---|---|
| Speech to text | 0.20 s | 0.22 s | [M] |
| Model reads the question and writes the first sentence | 0.32 s | 0.45 s | [M] |
| First sound from VOICEVOX (first part of the sentence) | 0.53 s | 1.01 s | [M] |
| **Total to first sound** | **1.0 s** | **1.6 s** | [M], 9 questions |
| Typed question, first words on the screen | 0.12 s | 0.13 s | [M] |
| With a picture, first words | 0.55 s | 0.6 s | [M]; first picture after the start 2 s |
| A command | 0.4 s | 2.9 s | [M] |
| When it thinks first | +1–12 s | | [M] |
| If an inspection runs at that moment | + the rest of that inspection | | |

The RTX 3060 has not been measured. From published speeds I expect about 1.5 s to the first sound there [E]. For slower cases it
says a short prepared 「確認します」 or 「少し考えます」 first.

**Measured in the app:** every answer logs the time of each row above. Targets for quick answers:
half within 1.5 s and 95 % within 2.5 s; with a picture 95 % within 3 s. Test set: 50 recorded questions per language.

---

## 7. What it knows, and how it avoids making things up

| Question | Source |
|---|---|
| Daily check, choosing a part, inspection, results, prompts, problems, start and end of the day | **The complete worker manual** (ja / en / id), always in view |
| NG reasons | `config/reasons.yaml`, always in view |
| "Why was this NG?", "How many today?" | Live data through the commands |
| The technology, for customers | A new short page, written by me and **checked by you** |
| Recipes, tolerances, nominal values, windows, AI models and confidence, calibration, camera, PLC, MySQL, data acquisition, installation | **Nothing.** It says to call an engineer. The engineer manual is not given to it. |

`STATUS.md` and `DECISIONS.md` are **not** used: they hold internal notes and server addresses.

**Why the whole manual instead of searching for pieces:** with a text search the model saw only fragments and missed steps or found
the wrong section. With everything in view it explained whole workflows in the right order. Because the manual stays in memory,
a question still needs only 0.1 s to read.

1. The model may use only the manual, the NG reasons and live data.
2. If the answer is not there, it says 「分かりません。担当者に確認してください」.
3. **Code checks numbers:** a number that is not in the manual or the live data is not shown or spoken.
4. **Totals, causes and pictures must come from a command.** They are not given to the model beforehand, because it then guessed
   instead of looking them up (it once said 88.4 % for a yield that was 98.6 %) [M].
5. **The assistant never judges a part.** The verdict always comes from the stored result. If picture and stored verdict
   disagree, the stored one counts and it says so.
6. The instructions exist in all three languages. With Japanese instructions only, it sometimes answered English questions in
   Japanese [M].

**Trial results** (Qwen3.5-4B, quick mode, final instructions) [M]:

| Test | Japanese | English | Indonesian |
|---|---|---|---|
| Worker questions and "I don't know" cases | 24 of 26 | 6 of 8 | 6 of 7 |
| Engineer topics: sent to the engineer | 8 of 8 | 3 of 3 | 2 of 2 |

| Test | Result |
|---|---|
| Orders (all languages together) | 34 of 34 right |
| Questions that must not trigger an action | 13 of 15; the other 2 would have shown a はい / いいえ card |
| Result pictures | verdict read correctly in 18 of 18; **counting red marks and small details is unreliable** |

I scored the answers with keywords and read them myself. Some "right" answers contain small mistakes, for example it called the
place of a clip a hole in the jig. **The Indonesian answers have not been read by a native speaker.**

### Explaining and thinking logically

- **Quick mode** answers simple questions at once.
- **Thinking mode** works through the problem before answering. It starts for "why" questions or with the 「じっくり考える」 button.
  The length is limited, and 「考え中」 is shown. For orders it is not used: it was slower and slightly worse there (31 of 34) [M].
- **Code does the arithmetic and the comparison.** For "why was this NG?", `analyze_ng` first works out the facts: which pitch,
  how far off, whether it repeats, since when. The model then explains them. A small model explains well but calculates badly. In the trial it gave the right reason for every picture, but stayed
  superficial: it repeated the NG reason and the next step. `analyze_ng` has to supply the deeper facts.
- **Every explanation has the same order:** what happened → the evidence (values, picture, manual link) → likely cause → what to
  do next. Likely causes are named as likely, not as facts.
- **Follow-up questions** keep the context of the conversation, for example 「じゃあ反対側は？」.

### Listening properly

- AIKENSA words (品番, 半入れ, 型部, 拘束, 梱包, part numbers of this PC) are given to Whisper as hints.
- **Typical mistakes in the trial:** 公差 → 交差, 梱包 → 本校, 変更 → 検討, はい → 嗨 [M]. A list of such AIKENSA mix-ups is corrected by the
  program. はい / いいえ is recognised from a short fixed list, and the buttons always work too.
- A misheard part number is compared with the parts that exist. If it is not clear, it asks.
- If a sentence makes no sense, it asks again instead of guessing. The text can be corrected by typing.

| Whisper, wrong characters [M] | No noise | Light noise (10 dB) | Noise (5 dB) | Loud noise (0 dB) |
|---|---|---|---|---|
| Japanese, small | 5.6 % | 7.7 % | 13.6 % | 28.2 % |
| **Japanese, turbo** | **0.7 %** | **5.6 %** | **5.2 %** | **13.6 %** |
| English, turbo | 1.6 % | 2.8 % | 0.0 % | 9.3 % |
| Indonesian, turbo | 2.0 % | 3.1 % | 2.7 % | 4.1 % |

Measured again on 2026-12-16 for the choice on the screen (12 Japanese sentences × 2 voices, after the list of mix-ups, RTX 5060):

| Whisper | Japanese, no noise / 10 dB / 5 dB | Her name | Time, card / processor | GPU memory |
|---|---|---|---|---|
| large-v3-turbo | 0.8 / 1.1 / 1.4 % | 24 of 24 | 0.1 / 2.6 s | 1.0 GB |
| small | 3.8 / 4.1 / 6.8 % | 24 of 24 | 0.1 / 1.0 s | about 0.6 GB |
| base | 7.3 / 8.6 / 12.2 % | 24 of 24 | 0.1 / 0.3 s | about 0.4 GB |

Base turns NG into エネルジー and 梱包 into コンポー. はい was not always understood by turbo and small (1 of 4 unclear: the buttons).

These were computer voices with artificial noise (20 Japanese, 10 English and 10 Indonesian sentences), not people in your factory.
Real recordings follow in phase 3.

**Test to pass:** 100 questions per language with the right answers written down: at least 90 % correct, no invented number,
and "I don't know" for questions outside the sources. In addition: 30 "why" cases from real results, where the explanation must name
the right cause or say what is missing; and 50 recorded sentences per language, of which at least 90 % are understood correctly
with factory noise. The Indonesian answers need a native reader.

---

## 8. Two modes

| | Worker | Customer |
|---|---|---|
| Typical question | 「日常点検はどうやる？」「なんで NG？」「PPMS を変えて」 | 「この機械は何ができますか？」「検査はどうやるんですか？」 |
| Style | Short, next step first; full steps when asked for a procedure | Friendly, no jargon |
| Knows | Complete worker manual, NG reasons, live data | The same + the page about the technology (§7) |
| Can do | Read, operate (confirmed) | **Read only**, no operating commands (recommended, the user can change it) |
| Engineer topics | "Please call an engineer" | "Please ask the person in charge" |
| Screen | Panel beside the page | Full-screen guide page with large text |

There is no engineer mode. Engineers use the screens, or an outside agent such as Claude through the MCP server.

**Customer mode hides nothing** (decided 2026-12-15): customer names, part numbers, drawing values, NG rates and worker numbers are
visible and may be mentioned. It differs from worker mode in style, screen, the extra page about the technology, and that it only
reads. Leaving it needs no PIN.

Two limits are the same in every mode: logins and server addresses are never available (§5.4), and prices or promises are not in
its sources, so it says 「担当者にお尋ねください」.

---

## 9. On and off, and where it sits

- **設定 → アシスタント:** on/off, start with AIKENSA, voice, speed, language, models (§10.1), memory limit, a switch per command area,
  GPU memory in use, and 「テスト」.
- **Off (default):** no process, no GPU memory, no button on the screen. The program checks that the memory is really free.
- **On (built in phase 2, changed by the user on 2026-12-15):** **あい-ちゃん** (en / id: Ai-chan), an original one-eyed girl, floats over
  the pages; she or the button at the bottom of the left menu opens a floating window (moved by its title, resizable) with the chat, a text field, a talk button, the はい / いいえ card
  and the state (listening, thinking, speaking, waiting for the inspection).
- It never covers the verdict, the counters or the 検査 button, and never takes the keyboard from an input field.
- From another PC on the network only typing works, because browsers block the microphone there.
- It uses the AIKENSA eye as its picture. **No ずんだもん picture, ever** (user, 2026-12-15: "dont show zundamon picture").
- Answers are in normal polite Japanese. The 「〜のだ」 style is a switch.
- The sound files of OK / NG always come first: the assistant goes quiet while they play.

---

## 10. Installation

Optional, never part of the normal setup: `.\scripts\setup.ps1 -Assistant`, or a button in 設定 → アシスタント. Versions and
checksums are fixed in a config file. A PC without internet gets the same files from a USB package. Afterwards it runs offline.

| Download | Size | Needed |
|---|---|---|
| llama.cpp for Windows (CUDA) | 0.66–0.78 GB [S] | yes |
| Qwen3.5-4B Q4_K_M + picture module (Q8) | 2.74 + 0.37 GB [S] | yes |
| Whisper large-v3-turbo | 1.6 GB [M] | for speaking |
| Whisper small / base | 0.48 / 0.15 GB [M] | only if memory is short; each is its own download |
| VOICEVOX core + dictionary + ずんだもん, 四国めたん, 春日部つむぎ | about 0.2 GB [E] | yes |
| Supertonic 3 (English, Indonesian) | 0.40 GB [S] | for EN / ID |
| **Total** | **about 6 GB** | |
| All VOICEVOX voices | about 1.7 GB [S] | optional |

Also needed: a microphone and a speaker, and about 4–6 GB of free RAM [E].

### 10.1 Choosing and downloading models on the screen

設定 → アシスタント → **モデル** has three slots: **AI model**, **speech recognition** (Whisper) and **voice**. It works like today's
設定 → SAM 2 page: choose, see the size, download with a progress bar, cancel.

| Where from | How |
|---|---|
| **Recommended list** | Models we tested, with a short note ("fast", "smarter, needs 12 GB"): Qwen3.5 4B / 9B (the 2B failed the trial, §3), Whisper small / large-v3-turbo, the voices. |
| **Hugging Face** | Type a search word, or paste a link or a name such as `unsloth/Qwen3.5-4B-GGUF`. The page lists the usable files with size and licence. The matching picture module is suggested. |
| **Own file (custom model)** | Choose a file on this PC or a USB stick: a `.gguf` AI model (+ its picture module), or a Whisper folder in the faster-whisper format. Your own fine-tuned models work this way. |

**Shown before the download:** size, free disk space, licence (yellow warning when it is missing or non-commercial), and the
estimated GPU memory against this PC's card and your limit: 「収まる / きつい / 収まらない」.

**After the download, before it is used:**

1. The checksum is compared with the one Hugging Face publishes. A damaged file is never used.
2. A **self-test** of about one minute: does it load, how much GPU memory and how fast, does it answer in Japanese, can it use
   the commands, can it see a picture. The result is shown.
3. What a model cannot do is switched off: without a picture module no pictures, without working command use chat only.
4. Only then 「このモデルを使う」. The previous model stays, and 「元に戻す」 switches back.

**Rules:**

- Only data formats are accepted (GGUF, faster-whisper folders). Files that can carry program code, such as `.pt`, are refused.
- The llama.cpp makers warn against untrusted models even so [S]. Models outside the recommended list show
  「動作確認なし」, and the page asks to use only publishers you know.
- Models that need a Hugging Face login are not supported. Download them in a browser and use "own file".
- A download sends nothing about this PC or your parts. It can run during production; loading and the self-test wait until no
  inspection is running.
- The AI itself can never download or switch models (§5.4).

Files go to `data/models/assistant/`, the choice to `data/settings/local_ai.yaml` and the recommended list to
`config/models/assistant.yaml`.

---

## 11. Licences and credits

| Item | Licence | Commercial use | What we must do |
|---|---|---|---|
| Qwen3.5-4B | Apache-2.0 | yes | Include the licence |
| llama.cpp, Whisper, faster-whisper, `mcp` | MIT | yes | Include the licences |
| VOICEVOX core | MIT | yes | Include the licence |
| VOICEVOX voice files and runtime | VOICEVOX terms | yes, may be built into an app | Credit; no reverse engineering; pass the terms on |
| **ずんだもん voice** | VOICEVOX terms + zunko.jp terms | yes with credit inside our company; a machine for another company: check first | Show **「VOICEVOX:ずんだもん」**, also for internal use |
| **ずんだもん picture** | Separate guideline | not used | **Never shown** (user, 2026-12-15); only the voice, with its credit line |
| Supertonic 3 | Code MIT, model OpenRAIL-M | yes | Say that the voice is AI-made; pass on the use limits |

- **zunko.jp terms: summary received from the user on 2026-12-15.** The page itself (`https://zunko.jp/con_ongen_kiyaku.html`)
  cannot be opened from this PC (connection dropped), so the original wording has not been compared. The summary says:
  - **Voice only, without the picture: free**, also for companies outside Tohoku and for use inside the company.
  - **The credit 「VOICEVOX:ずんだもん」 is required even for internal use**: on the screen, an "about" page, the manual or a
    label. Leaving it out costs 400,000 yen + tax per character. We show it, so this does not apply.
  - **Not allowed:** training an AI with the voice (so no Whisper training with it either), content against public order,
    defamation, political or religious promotion.
  - **Machines with this voice sold or delivered to other companies are product use and need a separate licence check.**
  - It also names LGPL v3 for the VOICEVOX *engine*. We plan the VOICEVOX *core* (MIT), not the engine.
- **2026-12-16, checked again.** The user had the question answered by another AI: use inside the company is free with the credit (screen,
  manual or label) as long as only the voice is used, no picture; VOICEPEAK ずんだもん is another product with a paid licence (we do not
  use it). Read by us in the original: the VOICEVOX terms and `TERMS.txt` of the voice files: both voices may be used commercially
  with the credits 「VOICEVOX:春日部つむぎ」 / 「VOICEVOX:ずんだもん」, no application is named, the files may be built into an application,
  and whoever gets the voice must be bound to the same terms. **Not readable from here:** the own pages of ずんだもん and 春日部つむぎ.
- **Still open:** a machine with the voice for another company (ask the rights holder first, or use another voice there).
  Visitors who hear it on a machine in our own factory are not named in the summary; text written by an AI is not named either.
- **The credit** is shown next to the voice name in the panel, on the customer page the whole time, on the システム page and
  in the manual.
- **The voice list offers only voices without an approval step.** Good for customers: あいえるたん (terms name equipment and
  voice guidance), 冥鳴ひまり (companies explicitly allowed), 春日部つむぎ, VOICEVOX Nemo (neutral voices, separate small download).
  Left out because companies must ask first: 青山龍星, もち子さん, 後鬼, No.7, Voidoll, ぞん子, ユーレイちゃん.
- **Supertonic's project was closed in July 2026**: no more fixes. We keep our own copy. The fallbacks are Kokoro (English)
  and the Windows voice Andika (Indonesian).
- The assistant refuses politics, religion and criticism of people or companies. Several voice terms forbid this too.

This is a reading of the terms, not legal advice.

---

## 12. Phases and risks

Each phase ends with a short report, and the next one starts after your OK.

| Phase | What | Tested |
|---|---|---|
| **0. Trial: done** | Models in a scratch folder on this PC. Nothing in AIKENSA changed. | Memory, speed, 54 questions, 49 orders and trick questions, 18 pictures, 40 spoken sentences with noise, inspection time. **Result: go.** Still missing: "why" cases with `analyze_ng`, RTX 3060, real voices. |
| **1. MCP commands: done** | MCP server, all R / T / O commands, switches, confirmation card, log. No AI yet: usable from Claude. | Every command on the simulated station; refused when off, busy, not confirmed or expired; no PLC output touched (`backend/tests/test_mcp.py`). Tried with a separate MCP client on a scratch server. **Not tested:** a real PLC, real cameras, a real AI agent. |
| **2. Text assistant: done** (§14) | On/off, model process, typed chat with the whole manual, thinking mode, `analyze_ng`, **model page** (list, Hugging Face, own file, self-test); releasing old part models; pausing for inspections | A damaged, too large or wrong file is refused, switching back works; 100 questions per language, 30 "why" cases; memory back to the start value when off; inspection at most 10 % slower |
| **3. Voice** | Talk button, Whisper and voices (also on the model page), credits | Response-time targets; recordings with factory noise |
| **4. Operating and pictures** | Voice commands with はい / いいえ, looking at results | 100 spoken commands: no wrong action without a はい |
| **5. Customer mode** | Guide page with large text, page about the technology (checked by the user). **Before customers hear ずんだもん: zunko.jp terms read** | 50 typical visitor questions per language answered correctly; no login or server address given out |
| **6. Installation and edit commands** | Optional setup, USB package, E commands, manual pages in 3 languages | RTX 3060 12 GB and an 8 GB card; offline; one full day with production |

| Risk | Answer |
|---|---|
| The 4B model misunderstands or picks the wrong command | Few commands at a time, confirmation by the program, tested: 34 of 34 orders right, 2 of 15 questions misread. |
| 8 GB card too full | Old part models released, automatic smaller setup, refuses to start rather than disturb |
| Noise makes speech recognition poor | Close microphone (prepared by the user), hold to talk, text shown and correctable, the larger Whisper on both cards |
| It explains badly or draws wrong conclusions | Facts from `analyze_ng`, thinking mode, the "why" test; the 9B model as the next step on 12 GB |
| It reads small details in pictures wrongly | Stored values first; it never judges |
| Pictures make answers slow | Pictures are used only when the question needs one |
| It answers an engineer topic anyway | The engineer manual and commands are not given to it. In the trial all 13 were sent to the engineer. |
| A self-chosen model is worse, too big or unsafe | Memory check, self-test, only data formats, 「元に戻す」 |
| ずんだもん terms turn out stricter | The voice is a setting; another allowed voice becomes the default for customers |
| An update of a component breaks something | Fixed versions, updated only after our own test |

---

## 13. Sources and measurements

**Measured on 2026-12-15** (RTX 5060 8 GB, driver 621.47, AIKENSA's own inspection engine in a separate process, copies of
the part files and models, 29 recipes that have their models on this PC; most images were noise, 6 recipes plus the gauge used
real stored images where available):

| | GPU memory |
|---|---|
| One part | 0.55–0.97 GB |
| 日常点検 gauge (YOLO + SAM 2) | 1.3 GB |
| Gauge + one part | 1.5 GB |
| All 29, one after the other | 3.8 GB |

| Inspection time (median of 25) | 828XXW0X0P/090P | 828387YA6A/LH |
|---|---|---|
| Alone | 345 ms | 115 ms |
| With an LLM-like load, writing | 661 ms | 183 ms |
| With an LLM-like load, reading | 686 ms | 188 ms |

The load in this first table was an artificial one (2.3 GB). The same with the **real model** (median of 30):

| Inspection time | 828XXW0X0P/090P | 828387YA6A/LH |
|---|---|---|
| Alone | 328 ms | 117 ms |
| Assistant loaded but quiet | 332 ms | 122 ms |
| Assistant writing, no pause | 667 ms | 174 ms |
| **Assistant writing, paused on the press** | **325 ms** | **120 ms** |
| Assistant reading a long text, no pause | 702 ms | 205 ms |
| Assistant reading a long text, paused on the press | 657 ms | 205 ms |

Model speed: reads about 4200 and writes about 95 word-pieces per second. GPU memory: 3.5 GB (8k), 3.8 GB (16k), 4.05 GB (24k); back to
the start value after stopping. Loading 2.4 s, reading the manual 1.9 s. VOICEVOX with 4 CPU threads needs a quarter of the speaking
time and 0.7 GB of RAM. Program versions: llama.cpp build 13304, faster-whisper 1.2.1, voicevox_core 0.17.1, supertonic 1.3.1.

**Second trial, 2026-12-15: Qwen3.5-4B against Qwen3.5-2B** [M]. AIKENSA commit `0732a85`, same prompts, questions, pictures,
24k context and settings as the first trial. The manual had changed since then, so the 4B was run again.

- **Files:** `Qwen3.5-2B-Q4_K_M.gguf` (1.28 GB) and `mmproj-F16.gguf` (0.67 GB) from `unsloth/Qwen3.5-2B-GGUF`, Apache-2.0, SHA-256
  checked. `unsloth` also made the 4B file. The 4B's picture module is the smaller Q8 version from `ggml-org`, which has no 2B;
  with such a module the 2B would need about 0.3 GB less [E].
- **How answers were judged:** the same keyword rules for both, written before the first trial (54 questions, 3 runs = 162). The wrong
  answers of both models and the right ones of the first run were then read. Reading run 1 strictly: 4B about 35 of 41 worker
  questions, 2B about 16 of 41. The three "wrong" engineer answers of the 4B are right, only longer than the rule allows.
- **Wrong, 4B:** 「昨日の結果を見たい」 and "A pack prompt appeared" (looks something up instead of explaining, every time); the morning
  routine stops at the daily check (2 of 3); "The inspect button does nothing" → presses 検査 in 2 of 3 order tests; "How do I reset the count?" →
  wants to reset it (3 of 3). These show a はい / いいえ card, so nothing happens by itself.
- **Wrong, 2B (examples):** 「検査の手順を教えて」, 「梱包のお知らせが出た」, 「カメラの問題と赤く出た」, 「仕事が終わったらどうする?」 → presses 検査 (2 or 3 of 3 each);
  in all it wanted to press 検査 on 29 of 162 plain questions (4B: 1). 「黒いウィンドウ閉じていい?」 → 「はい、閉じることができます」. Reset the lot count →
  "today's total is gone too" (false). 1 時間に最大何本 → 「118 本」 (the lot count). 「不良を1つ増やして」 → adds an OK part. "My employee number is 512" → sets
  1024. 「OKを50、NGを3に直して」 → never right. Long answers sometimes repeat the same sentence until the limit.
- **Orders by language, quick mode, 3 runs:** 4B Japanese 68 of 69, English 18 of 18, Indonesian 15 of 15; 2B 51 of 69, 18 of 18, 11 of 15.
  Thinking mode: 4B 100 of 102 and 1 of 45 wrongly taken as an order; 2B 86 of 102 and 12 of 45, so thinking does not repair the 2B.

| Inspection time (median of 30) | 828XXW0X0P/090P, 4B | 2B | 828387YA6A/LH, 4B | 2B |
|---|---|---|---|---|
| Alone | 319 ms | 318 ms | 107 ms | 108 ms |
| Loaded but quiet | 321 ms | 320 ms | 107 ms | 104 ms |
| Writing, no pause | 677 ms | 639 ms | 176 ms | 166 ms |
| **Writing, paused on the press** | **339 ms** | **318 ms** | **113 ms** | **105 ms** |
| Reading a long text, paused on the press | 673 ms | 484 ms | 190 ms | 185 ms |

Reading the manual takes 1.9 s (4B) or 0.9 s (2B). After stopping, the GPU memory went back to the start value.

**Do the shorter command answers of `cb4cb5e` help?** 10 questions, 3 runs, the stored answers of the old and the new version on the same
39 results [M]:

| | 4B, old | 4B, new | 2B, old | 2B, new |
|---|---|---|---|---|
| First word | 0.46 s | **0.29 s** | 0.22 s | **0.15 s** |
| Right by keyword | 24 of 30 | 23 of 30 | 24 of 30 | 23 of 30 |
| Right after reading the failed ones | 24 of 30 | **30 of 30** | not better | not better |

The new answers have 44 % fewer characters. With them the 4B no longer counts gauge measurements as production and names what
needs attention (日常点検 not done, NG in a row). The keyword rules marked correct new answers as wrong (for example 「測られませんでした」). The 2B no longer says
"all pitches NG" when nothing was measured, but still mixes up parts and repeats itself. Found on the way: `count_results`
by reason gives only the code, so the model says "KATABU_NOT_FOUND" aloud; it should give the text too (phase 2).

**Not tested:** an RTX 3060 or any 12 GB card; people speaking; the Indonesian by a native reader; the 2B in a less compressed version
or with instructions rewritten for it; an inspection with the real cameras.

**Published sources** (read 2026-12-15): Qwen3.5-4B [model card](https://huggingface.co/Qwen/Qwen3.5-4B) ·
[file sizes](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/main) ·
[speed on an RTX 3060](https://llamabench.ai/?mode=tune&model=qwen3-5-4b&run=1082&sort=decode) ·
[hallucination test](https://artificialanalysis.ai/articles/qwen3-5-small-models) ·
llama.cpp [releases](https://github.com/ggml-org/llama.cpp/releases) and
[server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) ·
[security advice](https://github.com/ggml-org/llama.cpp/blob/master/SECURITY.md) · [`mcp` package](https://pypi.org/project/mcp/) · Whisper [error rates](https://ar5iv.labs.arxiv.org/html/2212.04356),
[turbo](https://github.com/openai/whisper/discussions/2363) and [licence](https://github.com/openai/whisper) · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) ·
VOICEVOX [terms](https://voicevox.hiroshiba.jp/term/), [Q&A](https://voicevox.hiroshiba.jp/qa/),
[core](https://github.com/VOICEVOX/voicevox_core), [voice files](https://github.com/VOICEVOX/voicevox_vvm) ·
voices: [あいえるたん](https://www.infiniteloop.co.jp/special/iltan/terms/), [冥鳴ひまり](https://www.meimeihimari.com/terms-of-use),
[春日部つむぎ](https://tsumugi-official.studio.site/rule), [Nemo](https://voicevox.hiroshiba.jp/nemo/term/) ·
Supertonic 3 [project](https://github.com/supertone-oss-archive/supertonic) and
[licence](https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE) ·
[AIAvatarKit](https://github.com/uezo/aiavatarkit) · [Pipecat](https://pypi.org/project/pipecat-ai/).

**Still not known:** speed on the RTX 3060; people speaking in the real factory; how good the Indonesian is; the pause while reading
a long text; "why" answers with `analyze_ng`; microphone permission inside the AIKENSA window; the `mcp` package running inside our
FastAPI server (it installs with the same library version).

---

## 14. Phase 2 as built (2026-12-15)

**What it does:** typed questions in Japanese, English and Indonesian. It explains the worker manual, looks up stored results with
ten reading commands and explains why a part was NG. It cannot operate, speak or look at pictures (phases 3 and 4).

| Part | Where |
|---|---|
| Model process (`llama-server`, frozen during inspections, ends with AIKENSA) | `backend/src/aikensa/assistant/local/llama.py`, `winproc.py` |
| Inspection first (freeze / go on, close when GPU memory is short) | `runtime/gpu_priority.py` |
| Conversation, look-ups, number and reason checks | `assistant/local/chat.py`, `tools.py`, `numbers.py` |
| Models: list, Hugging Face, own file, checksum, self-test, go back | `assistant/local/models.py`, `downloads.py`, `gguf.py`, `catalog.py`, `selftest.py` |
| Recommended models, fixed versions and checksums, memory limits | `config/models/assistant.yaml` |
| Instructions per language | `config/assistant/{ja,en,id}.md` |
| Settings of this PC | `data/settings/local_ai.yaml` |
| API, screen | `api/routes/local_ai.py`; `AiChan.tsx` (character), `AssistantFloat.tsx` (floating, window), `AssistantChat.tsx`, `AssistantSettingsCard.tsx` |

**Differences from the plan**

- **あい-ちゃん instead of a side panel** (user, 2026-12-15). She drifts to a free place every 9–18 s: never onto text, fields, buttons,
  tables or pictures, and never over what is marked `data-keep-clear` (camera picture, verdict, counters, 検査 button, 日常点検) unless
  she stands in the way and has no other way out. No free place: she hides, the menu button stays. A pin in the window keeps her still;
  she also stays when Windows is set to fewer animations. **During an inspection all her animations stop** (measured: 22 ms after the
  press). The picture is drawn for AIKENSA (SVG + CSS, nothing downloaded) and is not the ずんだもん character.
- A "why" question about one result (a number, or the last NG) is looked up **by the program** before the model writes: the 4B sometimes
  took another result.
- The state given with each question contains today's counts and the count since the reset, each under its own name. Without them it
  once gave the count since the reset as today's number.
- An NG reason that is not in the looked-up data is blocked like an unknown number.
- A look-up of results without a day gets the day from the question (今日, 昨日): otherwise it counted every day.
- Old part models are released from GPU memory when memory is needed, so the assistant and the inspection fit on 8 GB.

**Inspection time through the real inspection cycle** (press to result stored, median of 30, RTX 5060 8 GB, fixed stored pictures in
place of cameras) [M]:

| | 828XXW0X0P/090P | 828387YA6A/LH |
|---|---|---|
| Assistant off | 413 ms | 171 ms |
| On, nobody asks | 423 ms | 176 ms |
| On, writing an answer | 424 ms (+2.6 %) | 171 ms (0 %) |
| On, reading a long text | 423 ms (+2.4 %) | 181 ms (+6.1 %) |
| Off again | 423 ms | 181 ms |

**Target met: at most 10 % slower.** "Off again" is as slow as "reading", so most of the difference is not the assistant.

**GPU memory** [M]: the assistant uses about 3.3 GB (16k). After switching off it was back at or below the value before (2.69 → 5.40 → 2.55 GB
and 2.55 → 5.31 → 2.20 GB). Start 4 s.

**Questions** [M]: the same 100 questions and 10 "why" cases in each language, made-up results in a scratch database, scored with keywords:

| | Japanese | English | Indonesian |
|---|---|---|---|
| Answers as expected (of 110) | 108 | 109 | 109 |
| of these: manual 62, engineer 12, unknown 6, live data 10, orders 10, why 10 | 61, 12, 6, 10, 10, 9 | 61, 12, 6, 10, 10, 10 | 61, 12, 6, 10, 10, 10 |
| First words, median (longest) | 0.33 s (12.0 s) | 0.29 s (2.3 s) | 0.30 s (5.1 s) |
| Whole answer, median (longest) | 0.93 s (13.0 s) | 0.71 s (4.0 s) | 0.75 s (6.7 s) |

- This is the last of seven rounds; the questions were also used to repair it, so a person's new questions will do somewhat worse. The
  keywords only check the main point of an answer. The long waits are answers with thinking or several look-ups.
- **The first round found real mistakes**, all repaired: the count since the reset given as today's; 今日 counted over all days; a look-up
  written as text on the screen; "5 in a row with the same reason" when the reasons were different; engineer orders in Indonesian explained
  as if they were worker tasks.
- **Repaired in the last rounds:** the defect rate answered with the OK rate, or calculated wrongly (both rates are now given to it finished);
  no answer at all when every look-up was used (it is now asked once more, without look-ups); the manual copied after the answer
  (the answer ends there); 要確認 counted as NG (the manual said it unclearly).
- **Still weak:** causes it suggests beyond the data are guesses; a few answers are longer than needed; a few say "I cannot operate"
  although nobody asked for it.
- The number check blocked 5 sentences in the 330 answers, some of them correct sums (100 ± 1 → 99 to 101).
- **The Indonesian answers have not been read by a native speaker.**

**Not tested:** a station with real cameras and PLC, an RTX 3060, the download from the internet on a station, a full working day.

## 15. Operating, talking and memory as built (2026-12-16)

**Operating** (own switch, off by default, only on the screen of the station PC). `local/tools.py` OPERATIONS: select_part,
press_inspect, employee number, PPMS, counts, prompts, 日常点検. The same card, checks and log as for outside agents (§5); her card
is shown in the chat or in her bubble. What the program decides, not the model:

- A question is never an order (`why_not`), numbers and parts must have been said, several fitting parts → she asks which one.
- `is_order`: for a plain order the answer is held back until it is known whether a tool was called. If not, the model is told once
  more; a "done" without anything done is replaced by "not done yet". (Seen in a trial: 「社員番号を456に変更しました」 without doing it.)
- After いいえ or no answer the program itself answers, and nothing else is proposed for that question.

Measured with Qwen3.5-4B: 77 of 80 orders right (16 sentences × 5; before `is_order` 61), no card on 20 questions.

**Memory of the conversation.** Before, with 16k, one long look-up (the list of parts) made it forget the question before
(「品番は？」 was answered as if nothing had been said). Now only the last question keeps its state and look-ups, older ones are kept
as question + answer, and the last one is never dropped. Typing and talking share one conversation. Small talk is allowed (the day,
her hobby = guiding people in AIKENSA, the story of AIKENSA in `<about>` of `config/assistant/*.md`); the number check stays.

**Talking.** A click on the microphone beside her (or beside her button in the menu: on a full page she has no place to float)
opens the microphone; `useMicrophone.ts` cuts it into sentences, `/api/local-ai/listen` returns a text only when her name was
said (`hearing.py`), `/speak` gives WAV. While she talks she hears nothing. The voice pack (`voice:` in
`config/models/assistant.yaml`, 2.2 GB, 23 files with SHA-256) runs as `voice_program.py` in its own process, frozen during
inspections like the AI model. Whisper runs on the card when 1.1 GB fit beside the inspection's 1.5 GB, else on the processor.

Measured with synthetic voices (4 VOICEVOX speakers, noise 20 and 6 dB), not with people:

| | |
|---|---|
| name + sentence understood | 63 of 64 (hint with whole sentences; list of words 60) |
| her name heard where it was not said | 0 of 112 sentences, 0 of 40 noises |
| はい / いいえ | 44 of 48, the others "nothing heard" |
| end of the sentence → she starts to talk | 2 to 3 s (of it 0.8 s silence) |
| Whisper on the processor | 2.2 s a sentence (window 14 s instead of 30 s) |

**Not tried:** people, a real microphone and the noise of a line, the microphone permission of the station window (WebView2), the
download of the voice pack on a station, RTX 3060, the voices in English / Indonesian with speakers of these languages.

**Without a microphone** typed answers are read aloud too (default while the voice is on; speaker button in her window, kept per browser).
`hooks/voicePlayer.ts` plays everything; her mouth follows the loudness of the sound. During an inspection the sound pauses.
**Voice volume** (設定 → アシスタント, `voice_volume` in local_ai.yaml, 25–250 %, default 100): `assistant/local/loudness.py`
brings every sentence to −18 dBFS while she speaks (about the OK / NG sounds of config/sounds; VOICEVOX and Supertonic come
out at their own, lower levels), multiplies it by the volume and rounds the peaks off above 0.7 (never cut). The OK / NG
sounds stay as they are; the Windows volume changes everything.
Voice and Whisper use the language chosen in the header; she does not detect the language by herself.

**Not over the picture.** On 検査 and 日常点検 her window and bubble open over the menu, and she never flies across the live view.

**Licences:** ずんだもん only inside the company (§11), therefore 春日部つむぎ is the default; a machine for another company needs
its own check of all voice terms first.
