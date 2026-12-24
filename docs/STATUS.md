# Status and next steps (handoff)

Last updated **2026-12-24**. Read this first when you pick the work up again, then `AGENTS.md` (rules, map) and
`docs/DECISIONS.md` (why things are the way they are). Keep this file current: it is the to-do list between sessions.

## Where the project stands

- **2026-12-24, branch `universal`: boards for 1–8 cameras in a row, lock on the number of cameras** (UNIVERSAL_PLAN.md §3.1, §3.2; phase
  U1b). Every camera set has its own template board (`config/calibration_boards.yaml`); the long board and canvas come from the
  company's 5-camera machine. 設定 → カメラ: locked once chosen, unlock with a warning, every affected part listed before saving,
  以前の構成に戻す. Parts whose cameras are missing are refused (`cameras`) instead of being judged with a black part.
  Tried in a browser on simulated cameras: a new PC with 5, then 8 in a row (0.09–0.10 px on every camera), 8 → 5 → 8 and
  8 → 3 → 8 with everything back as before. Print files for the user's quotation (4 and 5 cameras) made on 2026-12-24.
  Target 2.5 m with 5 cameras: width, detection and accuracy checked in simulation, the calibration page tells the width and gaps.
  **Not verified:** more than 2 real cameras, a real print of the long boards, the A3 board as a template.
  Corrected on the way: a camera without a valid homography was left out of the merge without a word; a homography could have been
  worked out again from the corner numbers of another board; `release.json` read at the moment it is replaced (**`main` too**).
- **2026-12-23, branch `universal`: `main` merged in up to `8e24306`** (merges `812ea51`, `ae5f1e6`) and the new code of `main`
  adapted to 1–8 cameras, camera sets, layouts and the PLC protocols:
  engineering lock (a worker can use a layout while it is locked, not edit one; the 検査ビルダー is behind the password);
  matching the cameras (choose up to 4 cameras to compare, or a camera set); agents and あい-ちゃん read layouts and never see the
  address of a PLC of any kind; dashboard with a layout (lot, PPMS and next pack per part number); calibration and layout files are
  replaced with `replace_file`.
  **Found and corrected in the code that came from `main`; `main` still has it (to bring there: the user decides):**
  at the first start after the update to class names, a press could be judged by the old class ids before the part files were
  changed: a wrong clip colour could pass as OK. Now inspections and changes of part files never overlap
  (`StationRuntime.part_files`; also for an import, 元に戻す and a model linked by hand). Also: one refused write stopped the renaming of the
  remaining parts; a package import could stop half way; the 日常点検 values of the PC were missing for a moment at every save.
  **Errors of this branch found and corrected on the way:** going from 2 to 4 or more cameras threw the chosen serials (and then the
  calibration) away; saving the camera roles put the PLC connection, its functions and the MySQL switch back to the station file until
  the next start (the MySQL part **is on `main` too**); a camera taken away lost its serial and its image values at the next save;
  layouts and the PLC's part table did not follow a variant that was undone, split off or moved; the check of a layout read every
  part of the PC twice a second beside the PLC inputs. In Indonesian the small numbers box on 検査 overlapped (**`main` too**).
  README (ja / en), manual (ja / en / id) with new pictures and PDFs, and the documents in `docs/` brought up to this state. The pictures come from
  a simulated line PC (8 pretend IC4 cameras in 2 sets, a pretend Modbus PLC, real strip pictures and the real models); the four of the
  assistant are older (her model is not on this PC): w-assistant, w-assistant-order, w-assistant-talk, e-settings-assistant.
  Checked with the real models: 828XXW0X0P/090P with the newer clip model = OK, a layout with three strips = OK / OK / NG (a clip missing).
- **2026-12-22, branch `universal`: 検査ビルダー, several parts with one press** (docs/UNIVERSAL_PLAN.md §8, phase U2b).
  Page 検査ビルダー: parts on the merged picture (add several, drag, arrow keys, re-arrange as a column / row / grid), test without
  saving, use. 検査 shows every position with its verdict, vertical / horizontal / grid. One row, count and picture pair per part.
  Sensors and lamps per position. Tried in a browser on `dev8` with real strip pictures on 4 simulated cameras (the same strip
  three times, and two part numbers with an empty and a switched-off position). Also: all cameras are read at once, and a
  calibration file is parsed once per change (it was parsed for every live picture and every press; **`main` still does**).
  **Not verified:** real cameras, real sensors / lamps, more than 4 positions at once. **Missing:** layouts in part packages,
  agents selecting a layout.
  Trial data on the development PC (gitignored): `dev8` shows three real strips (`data/samples/calib8`, calibration of the
  front set for them, part 828XXW0X0P/040P with changed `clip_ids`: never export that copy). The calibration boards are in
  `data/samples/calib8_boards`, their calibration in `data/calibration/dev8_before_grid`.
- **2026-12-22, branch `universal`: 1–8 cameras, camera sets, PLC protocols and functions** (docs/UNIVERSAL_PLAN.md, phases
  U1 and U2). 設定 → カメラ: number of cameras and カメラ構成 (each with its own canvas and homographies); キャリブレーション and
  品番・レシピ管理 → 領域・ウィンドウ choose the set. 設定 → PLC入力: SiO / Modbus TCP / SLMP, a function for every input and output
  (`domain/dio.py`, `runtime/dio.py`). Tried in a browser: 8 simulated cameras calibrated and merged in two sets (`dev8`), 2 → 6
  cameras with a restart, Modbus against a pretend PLC on this PC (counts, lot reset, inspect, outputs, all off at the change).
  **Not verified:** a real PLC (any protocol), more than 2 real cameras (USB3 load), SLMP outside the automatic tests.
  **Missing:** training (U3), 日常点検 for sets other than the main one, EtherNet/IP and
  PROFINET (U4). The manual was brought up to date on 2026-12-23.
  Next: the user's answers to UNIVERSAL_PLAN §7 (PLC, cameras, kinds of model, where training runs), then U3.
- **2026-12-22, clip classes by name** (`engine/class_names.py`): the clip order checks no longer go by class id, so a
  retrained model only needs the same class names. Every PC changes its part files at the next start (9 files on `lab`:
  tried on a copy, all variants compared; the real ones change when this PC restarts). Afterwards アセット管理 on the publishing PC
  shows those parts as changed: publish them once, so that new PCs get the names. The ids are read with the model that was linked
  when they were written. Before linking, モデル管理 → 取り込み・割り当て
  (and a check's own モデルを割り当て) compares the old and the new model class by class (id, name).
- **2026-12-22, classes that differ, without training again**: a class of the model gets another name or is switched off while linking
  (`ModelRegistry.with_classes`), クリップ構成 takes a class out of a part (`drop_class`). Tried with the two real 828XXW0X0P detectors on
  collected line images.
- **2026-12-22, a new model without a class that only one part needs** (`engine/own_slot.py`): that part keeps its model on a slot of its
  own, the others take the new one; a station does this by itself while updating. **To do on `lab`** (828XXW0X0P detector without HOLE,
  linked on 2026-12-22, not published): モデル管理 → 公開 → 「828XXW0X0P_CLIPSOUNYUUKI」は前のモデルのまま使う, publish both models, then the
  part settings on アセット管理. The release list now has schema 2: a PC with an older program keeps its models and says "update AIKENSA"
  until it has restarted with this version. Tried with the two real detectors on two scratch PCs (publish, automatic update, 12 of 12 line
  images right for 828XXW0X0P); no usable image of 828XXW0X0P_CLIPSOUNYUUKI was there to try. Known limits: restart `lab` with this version
  before exporting or publishing part settings (a package made by the older program carries ids next to a newer model); a class whose
  name became another word at the same id keeps its old name (NG and a class problem on the part page, never a wrong OK).
- **2026-12-22, matching by gain or by exposure, and a target colour for white** (設定 → 画質): the page chooses what ②
  changes (ゲイン default / 露光時間, at most `exposure_max_us` = 100 ms), and ① aims at a set R/G, B/G (1.00 = neutral)
  instead of always neutral. One set per PC in `brightness.yaml`, kept when a camera is matched. Tests and simulated cameras
  only; **not yet on real DFK 33UX178**.
- **2026-12-22, engineering behind a password** (設定 → ロック, `runtime/engineering_lock.py`, `api/lock_gate.py`): with a
  password every engineering page shows an unlock screen (エンジニアモード) and the server refuses every engineering call
  (423 `locked`); the worker screens go on. Off until a password is set (セットアップ step 7 says so, yellow). Unlocked per
  browser (cookie, in memory), locks after 15 min without mouse / keyboard (set there), with the ロック button in the
  header and at every restart. The commands `test_part`, `run_detection`, `capture_image` and `get_settings` of agents are
  refused too until somebody unlocks on the PC's own screen. Forgotten: `bat/reset-password.bat` (asks, no restart).
  Each PC has its own password (not in part packages). To confirm with the user: 15 min, and open without a password.
- **2026-12-22, 設定 → 画像の共有 → ダウンロードした画像を開く**: opens `data/collected_images/` in Explorer on the collecting PC.
- **2026-12-22, gain matched to a brightness, cameras side by side** (設定 → 画質): the live views and controls of cam1 / cam2
  stand next to each other. A box over the same white on each camera shows its R / G / B and brightness live; ① white balance,
  then ② gain until the box has the target brightness (default 200, one value per PC in `brightness.yaml`), auto exposure and
  auto gain off, saved for that camera (`vision/gain_match.py`, `StationRuntime.match_brightness_area`). Not reachable = the camera
  goes back to its values. Saved image controls now follow the physical camera when cam1 / cam2 are swapped. Tested with
  simulated cameras; **not yet tried on real DFK 33UX178** (gain steps, noise at high gain, flicker of the line's lights).
- **2026-12-21, white balance from an area + 日常点検 before inspecting**: 設定 → 画質 → 範囲でホワイトバランス: a box drawn
  on the live view over something white / grey; red / blue ratios are set so it comes out neutral (a few rounds on new
  frames), auto white balance off, saved (`vision/white_balance.py`, `StationRuntime.white_balance_area`). 設定 → 検査画面 →
  日常点検 (off by default, `runtime/daily_gate.py`, data/settings/<station>/daily_check.yaml): every gauge position needs
  an OK from the last 24 h (set), else the 検査 button is refused (`daily_check`) and 検査 / 品番選択 show a red notice with
  the steps and a button to 日常点検. When a complete 日常点検 runs out, the 社員番号 is cleared once (the next worker
  enters theirs; PPMS stays). Header: date and time on every page (`HeaderClock.tsx`, this PC's clock). Tested with a simulated camera model and fake gauge results; **white balance not yet
  tried on a real DFK 33UX178** (its balance ratio range and how many rounds it needs).
- **2026-12-21, 画像の共有** (設定 → 画像の共有, `image_share/`, docs/IMAGE_SHARE.md): every station sends every NG / RECHECK
  and 30 % of the other inspections (nama + kekka) to a private Hugging Face Storage Bucket `<owner>/aikensa-images` next to
  the model repository (or a folder), in the background, only while no inspection runs; the publishing PC downloads them
  into data/collected_images/ and deletes what is older than 14 days there. On by default. Tested with a folder and a fake
  Hugging Face client; **not yet tried on Hugging Face itself**: the stations' model key may be read-only (then a key that
  may write goes on the page), and whether a fine-grained key can be limited to one bucket is not documented.
- **2026-12-18, あい-ちゃん voice volume** (設定 → アシスタント → 声の大きさ, `assistant/local/loudness.py`): her voice came out at
  the voice programs' own level, quieter than the OK / NG sounds, and only the Windows volume (for every sound) changed it.
  Now every sentence is evened out to about the OK / NG sounds and set to this PC's volume (25–250 %); peaks are rounded off.
  Measured on the real voices: before −21 to −23 dBFS (VOICEVOX) and −23 to −24 (Supertonic), after −18 for all at 100 %.
  Not yet heard through a station's speaker.
- **2026-12-18, 日常点検 gauge tolerances on this PC and in アセット管理**: the gauge's file comes with the program, so
  「公差を品番ファイルに保存」 was refused. Now its tolerance card saves on this PC (`data/settings/<station>/parts/
  GAUGE_100MM.yaml`, `pitch`, every position or one; 「プログラムの値に戻す」), its nominal is read-only, and the
  tolerances are gauge values (`part_settings.GAUGE_FIELDS`) published and taken with the position. Test:
  `test_daily_check_gauge_tolerances_are_this_pcs_and_published`. Note: taking a gauge version published before this
  also takes its (no) tolerances = the program's. Not yet on Hugging Face / a station.
- **2026-12-18, あい-ちゃん: sleep, wake up, 60 outfits, 60 animations, special days** (`frontend/src/components/aichan/`):
  at the start she sleeps on the left, wakes up and flies off; animations now and then (not near the live picture), a new
  outfit on waking and every 2 h; 17 days with their own outfit + animations (お正月, クリスマス 12/15–12/25, HUT RI …);
  after 10 min without mouse / keyboard she flies left and sleeps. Preview on 設定 → アシスタント. Tried on a simulated
  server with the assistant shown by a test override; not yet on a station.
- **2026-12-18, the 日常点検 position on the server (アセット管理)** (docs/MODEL_UPDATE_PLAN.md §0, 日常点検 gauge): the
  publishing PC publishes the gauge's position (crop, rotation, windows, mm/px) and its camera offsets as versions; each PC takes
  them by hand (position and offsets chosen apart), an earlier one too; the gauge file (comes with the program) and the AI values
  (SAM border) are never sent. Tested with two simulated PCs and a folder repository (pytest). Not tried on Hugging Face or a station.
- **2026-12-18, delete a part on this PC** (品番・レシピ管理 → 削除, `engine/part_trash.py`): for a part made by mistake; it goes to
  「削除した品番」 and 元に戻す puts it back. Drafts use the same place. Tried on a simulated server.
- **2026-12-18, part settings on the server (アセット管理)** (docs/MODEL_UPDATE_PLAN.md §0, end): the publishing PC publishes part
  files to the model repository; the other PCs see 新しい版あり (also on the dashboard) and take a version by hand, an earlier one too.
  Tried with two simulated PCs and a folder. Not yet tried on Hugging Face or a station; manual pictures for the tab not made yet.
  Same day: the crop and the camera offsets (品番毎) travel with each version, each PC chooses to take them (also in the .zip
  import: 切り出し範囲も取り込む); the publishing PC can archive / restore / delete parts on the server.
- **2026-12-16, model updates are visible** (docs/MODEL_UPDATE_PLAN.md §0): a client PC took release 2 from Hugging Face, but nobody could
  see it. Now: green message on the dashboard, events there in words (`frontend/src/eventText.ts`; hover = the raw event, the I/O page
  stays raw), モデル管理 with 今すぐ確認, search and the release per model. Tried on a simulated server (release 1 → 2). A
  running PC looks again every 30 minutes (test only, not seen on a station).
- **2026-12-16, part boxes have a real search** (`components/PartSelect.tsx`, all pages): a click empties the box, words in any order,
  full-width letters too. Before, the old part's text stood in the way. Tried in a browser.
- **2026-12-16, a new check's slot was missing on モデル管理 → 取り込み・割り当て**: slots of switched-off checks were hidden, and a new check stays
  off until it has a model. Now listed as 「検査オフ」 (`part_model_report(with_off=True)`); linking needs no force. Seen once, not fixed: a
  model import in the first seconds after the start can fail while torchvision is still loading (try again).
- **2026-12-16, second client PC had only the access key** (no connection code): 接続テスト stayed dark without a reason. Now the page says
  why, and a key typed before the code is kept. A PC with an older program: code first, then the key.
- **2026-12-16, 声を試す** in 設定 → アシスタント: one sentence through the speaker, in the language of the screen. Tried without sound
  in a browser. The answers to typed questions are read aloud as well (no microphone needed; speaker button in her window), her
  mouth follows the sound, and on 検査 / 日常点検 her window opens over the menu instead of over the live view.
- **2026-12-16, no network = offline** (docs/DECISIONS.md): the start tries GitHub for 60 s (`AIKENSA_UPDATE_WAIT_S`), then starts the
  present version; MySQL has its own state `offline`, is tried every 30 s and then sends every waiting row. Tested
  (tests/test_production.py) and tried here with an address that does not answer, an unknown name and a copy of the repository.
  **Not tried on a station with the cable pulled, or with the real MySQL server.** Seen meanwhile, not changed: the dashboard says
  日常点検 済 after a single position, also after NG; the 日常点検 page itself is right.
- **2026-12-16, Whisper size can be chosen** (large-v3-turbo / small / base; table in docs/ASSISTANT_PLAN.md §7). Tested with stand-ins, all
  three measured with computer voices, base downloaded and switched to on a simulated server. **Not tried with people's voices.**
- **2026-12-16, 手順書 for workers** (日常点検, 検査; all parts) are Excel files on the company's file server, folder `AIKENSA_MAIN`,
  not in git. Their screen pictures show the present screens: when 検査 / 日常点検 / 品番選択 change, they need new ones.
- **2026-12-16, all manual pictures and the 6 PDFs were made again** (ja / en / id), with the new screens: export, assistant, model
  updates, 公開. The old card of an agent's question was kept (unchanged screen).
- **2026-12-16, あい-ちゃん operates, talks and remembers** (docs/ASSISTANT_PLAN.md §15, docs/DECISIONS.md): orders behind はい / いいえ
  (own switch), talking mode after 「あいーちゃん」 (Whisper + VOICEVOX / Supertonic, 2.2 GB download), earlier questions are kept, small
  talk, the story of AIKENSA, new character. Tested (tests/test_local_ai.py), with the real model, and in a browser with synthetic
  speech instead of a microphone. **Not tried: real people and noise, the microphone in the station window, the download of the voice
  pack, a station.** Before a machine for another company uses the voice: check the voice terms.
- **2026-12-16, README** is Japanese, the English one is `README.en.md`: change both.
- **2026-12-16, 画像を書き出す** (results/export.py, `/api/image-export`): a button on 検査 and データ収集 exports the saved pictures of a
  part as one .zip (`<part>/OK/nama/…`, `results.csv`); default today, OK + NG, raw only. Made while it is sent, waits during an
  inspection. Tested (tests/test_image_export.py) and tried in a browser on a simulated server. **Not tried in the station window
  (WebView2) or on a station during production.**
- **2026-12-16, camera offsets in the part package** (docs/DECISIONS.md): export / import per part and 日常点検 position. Tested
  (tests/test_part_transfer.py) and tried with two simulated PCs: the same place on the canvas on both. **Not tried between two real
  machines**; the package of `sekkei-master` from this morning has no offsets: the user exports it again after updating that PC.
- **2026-12-16, downloads failed on a client PC with CERTIFICATE_VERIFY_FAILED** (the AI assistant's model): Python only knows the root
  certificates Windows has already stored. All downloads now let Windows check the certificate (it fetches missing roots), then try
  the public roots of `certifi`; never unchecked (tests/test_fetch_tls.py; both ways tried with the real servers here). **Not yet
  confirmed on that PC.**
- **2026-12-16, setup on a client PC failed with WinError 1114 on c10.dll**: an old Visual C++ runtime (reproduced here with
  msvcp140.dll 14.25 – 14.34; 14.38 and newer work). Setup now names it and no longer offers the NVIDIA / CPU advice for it.
  **Not yet confirmed on that PC**, and the new setup was tried with stand-ins, not as a full run.
- **2026-12-16, model updates** (docs/MODEL_UPDATE_PLAN.md §0, docs/DECISIONS.md): モデル管理 → 公開 on one PC, 設定 → モデル更新 on every
  PC (automatic by default), the repository goes along in the part package. Tested (tests/test_model_updates.py) and tried with two
  simulated PCs, a shared folder and the real checkpoints. Release 1 is in the private repository
  `HiroshimaKasei/aikensa-models` (38 slots, 34 files, 869 MB, from the package of `sekkei-master`), published by the PC `lab`; a
  simulated new PC took all of it from there. A client PC took release 2 the same day. **Not tried on a production line.** The package is the final version (user) and was
  imported on `lab` too: its parts and models are the same as release 1. Open: does a customer forbid an outside
  cloud; should `sekkei-master` publish itself (stations then need its key too). Phases 3 (part files online) and 4 (test pictures)
  wait for the user.
- **2026-12-15, local AI assistant, phase 2: typed chat** (docs/ASSISTANT_PLAN.md §14, docs/DECISIONS.md): off by default, switched
  on in 設定 → アシスタント after a model was downloaded there. Answers worker questions in ja / en / id from the worker manual,
  looks up results, explains why a part was NG; never operates. Frozen during every inspection. Tested: tests/test_local_ai.py with
  a stand-in for the AI program, and the real Qwen3.5-4B on this PC (330 questions, inspection time, GPU memory). **Not tested on a
  station** (real cameras, PLC, RTX 3060, a full day, the download there), and no native speaker read the Indonesian answers.
- **2026-12-15, a missing part always reads 製品認識不良** (docs/DECISIONS.md, docs/WORKFLOW_DESIGN.md §3.1): checked before
  the part's own rules on every part; only the reason changes, never OK / NG / RECHECK. Each result stores the rule that
  decided (`decided_by`). Tested (tests/test_part_check.py, every part) and compared old / new on stored pictures with the
  real models (no status changed). **Not yet run on a station**; pictures of a part with only one end missing were not
  available, that case is tested with fake models.
- **2026-12-15, MCP server for agents, phase 1** (docs/ASSISTANT_PLAN.md §5, docs/DECISIONS.md): 46 commands that read,
  test and operate, off by default, switched on in 設定 → エージェント (MCP); はい / いいえ question at the bottom left for
  every operation; log in `data/logs/assistant/`; `aikensa mcp connect | tools | call`. Tested (tests/test_mcp.py: every
  command, and refused when off / busy / いいえ / expired) and tried on a scratch server (station `devcalib`) with a
  separate MCP client and a browser. **Not tested with a real PLC or real cameras**; connecting Claude Code to a station
  was skipped (user).
  The answers were corrected the same day after a trial by a Claude agent on a simulated station: not measured is never
  "out of tolerance", 日常点検 is told apart from production, "nothing was detected" and repeating reasons are stated,
  `get_status` lists what needs attention, shorter answers (docs/ASSISTANT_PLAN.md §5.3).
  No edit commands and no voice: phases 3–6 wait for the user.
- **2026-12-15, detected item of a copied part** (docs/WORKFLOW_DESIGN.md §3.6): クリップ構成 → 検出するもの sets the
  detector class of every clip at once; classes the model does not have are named and can be removed (a copy of
  808387YA0A with an `item` model could not be published). The 公開 checklist names the classes.
- **2026-12-15, 検査タイマー per part** (docs/WORKFLOW_DESIGN.md §3.10): 基本 tab → on / off + seconds (part file, off by
  default); 検査 shows a bar over the picture that counts down and goes on below 0 in red; paused while inspecting and
  while a 拘束 / 梱包 prompt is open. Tested (tests/test_production.py) and checked in a browser on a scratch server with
  a fake detector (running, over, paused, both prompts, reload, NG, failed capture, off; light / dark). **Not yet used
  on a line.**
- **2026-12-15, markings in the part workflow** (docs/WORKFLOW_DESIGN.md §3.9): クリップ構成 → マーキング adds /
  changes / removes markings between clips (a clip-detector class) or in a window (own detector, like the 型部):
  presence only, or a distance from the left / right clip with nominal ± tolerance (a pitch column, not in TOTAL),
  wrong colour = MARKING_COLOR_MISMATCH, not found = MARKING_NOT_FOUND (new); RH / LH mirrored. The 828387YA1A order
  markings can be moved / recoloured, and add / remove clip works on that part now. Tested with fake models and in a
  browser on scratch copies; **not run on real images**. The result image
  (検査 screen / 検査結果 / 試す) draws the markings: found (purple box + class), missing (red dashed box over the
  gap + reason), wrong colour (red box + reason), and the 828387YA1A order markings (tests/test_annotate.py; no
  828387YA1A photo on this PC to try it on).
- **2026-12-15, every window adjustable**: 領域・ウィンドウ now changes the shape of any step's window (whole image /
  left or right strip + width / rectangle), padding on whole-image steps too, and the crop around each detection
  (半入れ crop size, clip-height pad). Tested (tests/test_part_windows.py) and checked in a browser on scratch copies of
  P13C 658207LE0A (end_l strip → rectangle 1800 → test → save → strip 2200 again: file as before) and JC2D 6582X7UX0A
  (padded segmentation windows). Not run on a station with linked models.
- **2026-12-15, bigger text**: every font size is two steps over Mantine's default (xs 16 … xl 24 px, headings and
  badges with it; `frontend/src/main.tsx` theme + `theme.css`), the sidebar is 280 px. Checked in a browser at
  1920×1080 in ja / en / id on every page and tab with a script that finds cut-off or wrapped labels (simulated
  station, default states; dialogs and every state of the part page not opened one by one).
- **2026-12-14, loading page at start-up** (docs/DECISIONS.md): the AIKENSA shortcut opens the station window first
  (~1.2 s on this PC), with a loading page that follows the update check, an update install and the server start
  (`data/logs/startup.json`); a second double-click only brings the window to the front. Tested: unit tests, the
  page in a browser (running / failed / ready), the real window against a scratch server, update.ps1 writing its
  steps, the launcher lock in PowerShell 5.1. **Not yet seen** on a line PC or during a real update with a UI rebuild.
  Manual not yet updated.
- **2026-12-14, part ends by keypoint or segmentation** (docs/WORKFLOW_DESIGN.md §3.8): クリップ構成 → 端の検出
  (キーポイント / セグメンテーション = the legacy 658217UA0A / UJ0A mask scan, 走査する行 per variant); 領域・ウィンドウ
  shows and saves each window's padding; the window test lists keypoint / segmentation finds under the confidence.
  Tested with a fake backend and a legacy-parity test only: not yet on real images with linked models.
- **2026-12-14, 終了 in ~1 s** (was 15 s: uvicorn waited for `/ws/events`, which only noticed a closed socket at its
  next 15 s ping). Measured on a scratch server: 15.3 s → 0.9 s. A start right after 終了 now waits for the old
  launcher / server / window to end instead of doing nothing. run.ps1's waiting paths were not run end to end here
  (they share the real lock names with a running AIKENSA).
- **2026-12-14, clip heights in the part workflow** (docs/WORKFLOW_DESIGN.md §3.7): クリップ構成 →
  「クリップの高さを測る」 adds a keypoint model slot and one height column per clip (not in TOTAL), measured from the
  clip box centre (legacy 658207LE0A keeps the crop centre); 試す shows each clip's crop with the reference line and
  the keypoint; 新規 has a template 「クリップピッチ + クリップ高さ」; the model check flags a pose model with too few
  keypoints. Tested with fake models (unit / API tests); **never run on real clip images** (none exist for
  658207LE0A). Manual not yet updated.
- **2026-12-14, the 日常点検 gauge comes with the program** (`config/builtin_parts`, docs/DECISIONS.md): every PC gets
  gauge changes (SAM 2) with a program update; its own crop / windows / mm/px and changed AI values stay in its
  settings. The program also reads every part on the one merged canvas (no `high` homography: per-part offsets).
  Tested; not yet seen on the client PC. **Per PC to do:** 808387UA1A / 828447UA0A were on `high`: check their
  crop and set a per-part offset (検査 → カメラ補正) if lines do not meet. The gauge YOLO model still comes by
  package / Models page. Manual not yet updated (waits for the user's approval).
- **2026-12-14, small features:** the SAM 2 border is drawn on result images (dashed yellow = box given to SAM,
  yellow = mask outline, white = rotated rectangle measured; orange "not used" when the mask is rejected), with a
  プレビュー on 設定 → SAM 2 (live cameras, unsaved values). 検査 has a カメラ補正 button (the calibration page's
  手動補正 for the current part). 品番選択 shows the selected part in a green bar and a green card and scrolls to it.
  Checked in tests and on a scratch server; real SAM 2 checked on a painted 100 mm bar (100.04 mm), not yet on a real
  gauge. Inference precision was checked and left as it is (YOLO / SAHI / SAM 2 run FP32 weights; cuDNN may use
  TF32, PyTorch's default; the user chose not to change it).
- **新規 (new part) since 2026-12-14** (docs/WORKFLOW_DESIGN.md §3.4 "as built"): 品番・レシピ管理 → 新規 makes a part
  file as a **下書き** from a copy of a part or a template (`config/part_templates/`), own or shared models. A draft is
  not on 品番選択 and cannot be inspected; the 基本 tab shows a checklist (images from データ収集, crop / scale / clips
  changed since creation, models, テスト on OK_ / NG_ images) and 公開 / 下書きを削除. Tested in API tests and in the
  browser on a scratch server (copy → capture → test → publish → appears on 品番選択). Not yet used on a real part.
- **One part page for everything of a part** since 2026-12-11 (docs/WORKFLOW_DESIGN.md §5.6): 品番・レシピ管理 → 品番の設定
  has the sections 基本 / 領域・ウィンドウ / クリップ・ピッチ / 検出設定. 領域・ウィンドウ = canvas crop (4-corner parts can
  now be dragged corner by corner; the part image size follows, mm/px stays), the windows with テスト, and
  **ウィンドウ検査** (add a detection + count or a classification on a window; saved off until a model is linked).
  設定 → 検査領域 and the 切り出しツール page are removed (`/engineering/crop` redirects). Tested in unit / API tests and
  in the browser on a scratch server with copies of the fixture parts (add a check, corner drag + save). Not yet run
  with a real model on a window check (no such model exists yet).
- **Stations are per PC since 2026-12-11** (`data/station/station.yaml`, docs/WORKFLOW_DESIGN.md §6.3): the first start
  makes it from `config/station_templates/` (or takes over the old `-Station` file); セットアップ step 1 「この PC」 names it.
  Tested on a scratch install and in tests; not yet on a client PC. This lab PC's file was taken over from `lab.yaml`.
  The 2号機 client that failed with `2GO.yaml not found` should start normally after updating.
- **Variant editor (バリエーション card, part page)** since 2026-12-11: add / edit / rename / reorder / 基本に戻す / 分ける /
  削除 with undo; tested on scratch copies of the part files only.
- **Parts are per PC since 2026-12-11** (`data/parts/`, not in git): a new PC starts empty and works after a part
  package (.zip) is imported; this lab PC's 16 part files were moved there. Clients updating from git lose the parts
  that were in git (import the .zip again); files they had imported into `config/parts` are copied once.
  Not verified on a client PC yet. A screen that crashes now shows its error (no more blank window).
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
  - Dashboard: no camera views since 2026-12-10 (metrics only; the cameras are on 検査 and 設定 → カメラ).
  - `mysql-connector-python` installed; `mysql` is now a default extra of `setup.ps1`.
- **This PC's GPU is now an RTX 5060** (8 GB, driver 621.47, compute 12.0, Blackwell):
  - The venv was rebuilt on uv's own CPython 3.11.18 (`backend\.python`) with torch 2.11 + cu128.
  - `aikensa ml check`: `gpu_ok True`. The cu128 kernels cover sm_75 / 80 / 86 / 90 / 100 / 120. RTX 30 (sm_86)
    runs natively and RTX 40 (sm_89) runs the sm_86 kernels. Only the RTX 5060 was tested physically.
  - Real KENGEN images on this GPU (`parts replay` vs the legacy DB): 387/387 OK and 26/26 NG agree, NG reasons
    included. Pitch tables are identical on 353/387; the max difference is 0.2 mm. Mean time is 0.37 s per part.
  - Stations `lab` and `devcalib` now run inference on `cuda:0`. A station on cuda without a GPU refuses to
    inspect with a clear error and never falls back to CPU silently.
  - **Warm-up:** the part's models are loaded and run once when the part is selected and at station start. The
    first press then takes 0.52 s instead of 32 s (cold CUDA start + model loading).
- **Done on 2026-12-09 (later), verified in the browser on `lab`:**
  - 品番選択: part pictures; LH / RH colours and pairs (recipe `side:`). The 5A45 CLIPSOUNYUUKI variants are
    renamed W/STRIP-RR DOOR,LH / RH, and KENGEN is removed (its recipe is now a test fixture).
  - 検査: the pitch table always shows nominal and the displayed ± tolerance; measured values fill in after an
    inspection.
  - 品番・レシピ管理:
    - picture card;
    - pitch card (judging vs displayed tolerance per PC);
    - エクスポート / インポート tab (part packages, also `aikensa parts export / import`).
  - Settings → カメラ: 180° rotation and requested fps per camera (tested live: cam2 at 3 fps, then back to 5).
    Turning a camera converts its lens and template calibration (exact, no recalibration; tested on simulated
    boards, not yet on a real camera).
  - キャリブレーション:
    - lens calibration map (cam1 on lab: 81 % well covered, no data top-left, views #5 / #8 about 0.6 px);
    - a "not ready" panel with a per-camera checklist instead of bare errors, in the merged preview and the
      adjust preview.
  - IC4 on every station: 23go switched from DirectShow; other drivers are refused; a missing SDK or driver and a
    wrong / missing camera show a red banner on every screen.
  - Proposals for review: `docs/PROPOSALS_2026-12-09.md` (long-press redo + MySQL rows, MCP permissions, recipe
    editor). Questions: docs/DECISIONS.md "Open" 11, 13–16.
- **Done on 2026-12-09 (night):**
  - **日常点検 page** (`/daily-check`): one page, the merged live view with the 3 gauge positions (① left camera,
    ② seam, ③ right camera), a 100 mm ruler + tolerance window drawn at each, a 測定 button under each, a zoom of
    the current position, its result, and a completion card when all 3 pass. Part file
    `data/parts/DAILY_CHECK/GAUGE/GAUGE_100MM.yaml`, one detection measured by its box width (step `span`).
    Checked in the browser on lab (no calibration there: positions and rulers drawn, measuring fails cleanly with
    "no homographies"). **Not run on real gauge images** (none in the legacy repos).
  - 品番・レシピ管理 → **スケール (mm/px)** per part per PC, with an explanation and a calculator; the 日常点検 page
    can move a position's frame per PC.
  - **Asymmetric −/+ tolerances** (engine, per-PC pitch card switch, 検査 pitch strip).
  - **One instance per PC** (`core/single_instance.py`): verified on lab, a second server is refused.
  - **Nominal values editable** on the pitch card, saved in the part file (byte-exact list edit, backup + undo);
    pitch columns labelled with what they measure (左端→C1, C1→C2 …). Checked in the browser on lab (not saved).
  - **7GO parts ported** (DECISIONS.md 2026-12-09): 808387YA0A / 828387YA0A, 828387YA1A / 828397YA1A, 731957YA0A,
    658107YA0A, KATABU_NASHI, 658207LE0A (P13C), JC2D 828447UA0A + 6582x7 hood seals, plain 5A45 (w5–8); models
    imported on this PC. Not run on real images of these parts. The plain 5A45 hand picking-order interlock is
    dropped (user).
  - **PPMS optional** on the 検査 page (inspection never needed it).
  - **Template placement guide** on 校正 → ホモグラフィ (board diagram + expected outline on each live camera);
    checked on devcalib. Not yet used with the real board on lab.
  - **終了 button** (quit): checked on the simulated station (supervisor stops, exit 76, done screen).
    The real WebView2 window closing itself is not yet seen (the user's lab window was running).
  - **Board orientation** drawn on the detected camera image + 180° warning; guide shows the real board.
    Checked on devcalib; not yet with the real board on lab.
  - **AIKENSA logo** (tab icon, header, shortcut icon) and launchers in `bat\` with
    `create-desktop-shortcut.bat` (dry-run checked; not run on this PC).
  - **Dashboard metrics** (counts, 良品率, 稼働時間, 出来高, hourly chart, NG reasons, per part, health) and
    **出来高** on the 検査 page; stop gap in Settings → 稼働時間. Tested with unit / API tests and on devcalib;
    not yet seen with a full day of real production.
  - **Camera problem banner** explains each problem kind and what to do (driver, none connected, not found,
    not assigned, wrong model, lost). Checked with tests; not yet seen with a camera really unplugged.
  - **Settings → 検査領域 → 部品の切り出し範囲**: the canvas area of every part and of the three 日常点検 gauge
    positions, drawn on the live merged canvas (click to move, x / y / w / h, back to the part file value), per PC.
    Checked in the browser on devcalib (nothing saved).
  - **This PC's `.env` now starts station `lab`** (was `dev`): AIKENSA.bat had been opening the simulated station,
    so the camera serials, 180° rotation and lens calibration saved on `lab` were not used. The template (canvas)
    calibration of `lab` is still not done.
  - **データ収集 page** (`/engineering/acquisition`, `runtime/acquisition.py`): saves images only (no verdict,
    counters, results or MySQL) for training. Source: raw camera frames, the merged canvas, or a part's region.
    Folder per PC (base folder default `data/datasets`, any full path allowed, sub-folder such as `NEWPART/OK`),
    file-name prefix (OK_ / NG_), PNG / JPEG, single shot or a timed series, recent thumbnails. A switch lets the
    PLC inspect button capture instead of inspecting while the page is open (20 s lease renewed by the page, so a
    closed page never stops production). Tested with simulated cameras and the simulated button.
  - **Crop work on Settings → 検査領域** (2026-12-09, late): the editor can use a **saved merged image**
    (`data/samples/merged/<profile>/*.png`) instead of the live canvas; parts cut with **4 corners** (warp) can be
    moved; a **rotation** (−45…45°, around the frame centre) levels a part when the template board is not level;
    **他の品番にコピー** copies area (+ rotation) and/or mm/px to parts with the same part image size. Part names read
    "5A45 · 82832W080P · W/STRIP-RR DOOR,RH" everywhere (vehicle first since 2026-12-10). 出来高 is shown in 本/h. Checked with tests and on devcalib
    with the user's saved merged image (test settings removed); not yet used on lab with a real part.
  - **Logo recoloured**: mid-blue tile, white eye outline (was dark: invisible on the dark theme).
  - **切り出しツール** (`/engineering/crop`): every step's window on the part image, move / resize, test the
    window with the real models (recipe run up to that step), save per PC or copy the `roi:` line for the part
    file (docs/WORKFLOW_DESIGN.md §5.3, from legacy YA6A `katabu_crop`). Checked on devcalib with the saved
    merged image and the real YA6A models (board image: nothing found, as expected); not yet on a real part.
  - **AI model settings per step** (2026-12-10): every step that runs a model has its input size (`imgsz`;
    SAHI `image_size` = size each tile is resized to) and confidence (`conf`; classifier `min_confidence`) in the
    part file. Card **AIモデルの設定** on the 検出ビューア (change → 検出する runs with the unsaved values → 品番ファイルに
    保存) and on the part page (link to the viewer). Saving edits only those values in the text (comments, line
    endings kept), a value a variant overrides is changed in that variant, backup + undo shared with the nominal
    values (`GET /api/parts/{id}/inference`, `PUT …/inference/{step}`, `POST …/test?values=`). Checked on devcalib
    (trial run); saving checked by tests only (not pressed on the real part files).
  - **日常点検: crop first, windows follow** (2026-12-10): changing the shared crop no longer refuses when a
    position's window would stick out; every window (① ② ③, this PC's or the part file's) moves with the crop and is
    pushed inside / shrunk to fit, saved as this PC's window and listed on the page (`windows_fitted`).
  - **日常点検 = the shared crop only** (2026-12-10): the page shows the crop (live, as the model sees it) with
    ①②③ windows + rulers instead of the whole canvas. The model (SAHI, step `detect`) always looks at the whole
    crop — the same image for ①②③ — and step `gauge` (filter_sort with `roi`) keeps the gauge whose centre is in
    the position's window (per-PC window overrides keep their step id `gauge`). Needs a server restart.
  - **Fit to one screen at 1920×1080** (2026-12-10): ダッシュボード (no camera views), 検査 and 日常点検 use the
    screen height without scrolling (`components/FitScreen.tsx`: the image takes the free space, tables scroll
    inside their card). Below ~1240×700 the pages scroll as before. The hourly chart always shows 00:00–23:00
    with `08:00`-style labels and an axis title. Checked in the browser on lab at 1920×1080 and 1280×800.
    Also fitted (2026-12-10): 検査結果 (only the table rows scroll, sticky header), データ収集 (preview + last saved
    left, capture and settings right) and 設定 (every tab but 検査領域; the 画質 controls scroll in their own
    column). Checked in the browser on lab at 1920×1080 (and 1280×800): no page scrollbar, nothing cut off.
  - **日常点検 result image** (2026-12-10): larger (the lower half of the page), 結果画像 / 元画像 switch, click =
    full-size view. Each 日常点検 measurement is an ordinary inspection, so both images were already saved:
    `data/images/<YYYYMMDD>/GAUGE_100MM_<position>/<time>_<status>_{nama,kekka}.jpg`, paths in the results DB.
  - **Image retention** (2026-12-10): 設定 → 画像の保存 = delete inspection images older than N days (default 30,
    `storage.keep_images_days` in the station file; per PC in `data/settings/<station>/storage.yaml`; 0 = keep).
    `runtime/image_retention.py` runs 30 s after start, every 6 h and after a save; it deletes only image files in
    `data/images/<YYYYMMDD>/` folders (and the emptied folders), never the results DB or the MySQL outbox. The page
    shows the space the images use. 検査結果 says 画像は削除済み for a deleted image. Tested (pytest); seen on lab
    (56 images, 49 MB, first cleanup at start deleted nothing); not yet seen deleting real old images (the oldest on
    lab are from 2026-12-08).
  - **検査 layout** (2026-12-10): the image (live / result) takes the full width, the pitch table under it, then
    one row with verdict + 検査 button, 現在数, output. Result images of long thin parts (wider than ~9:1, e.g.
    6528×431) size their text by the width and put the pitch labels in dark lanes above / below the part (before,
    the text was sized by the 215 px height and unreadable at screen width).
  - **New station onboarding** (2026-12-10): **セットアップ** page (`/engineering/setup`) = checklist install (GPU) →
    cameras → lens → homography → parts (models ready, crop set on this PC), each with links;
    **モデル管理 → 品番ごとの状態** (every part: models registered / loading / right task / class ids, crop);
    **品番選択** cards show AIモデル未準備; **検出ビューア** runs a part's recipe on the live image, a saved canvas or a
    file and shows every step's detections (class, confidence), measurements and the annotated image — nothing
    stored. Part files and the model registry are now parsed again only when they change (the status of 32 parts
    went from 22 s to 0.3 s; this also removes the YAML parsing from every inspection). Checked on devcalib (29 / 32
    ready: 5819A107 end_kp, 5902A509 LH/RH not registered there). Not yet seen on lab.
  - **日常点検 = one crop + three windows** (2026-12-10): `GAUGE_100MM.yaml` cuts one band of the canvas
    (`image.rect` [505, 1328, 6090, 1342]); ① ② ③ are windows of the gauge step (`roi` [0 | 2100 | 4200, 0, 1890,
    1342], the same canvas places as before, = legacy 7GO). Per PC the crop / rotation / scale is ONE value for all
    positions (key `*` in `data/settings/<station>/parts/GAUGE_100MM.yaml`), each window its own (`regions:`). The
    page draws the shared crop and the windows, zooms the window only (`image.jpg?window=gauge`) and edits both.
    Tested (pytest) and checked in the browser on devcalib (frames, zoom per window, both editors; nothing saved).
    Also fixed: choosing ①②③ in the stepper did nothing (Mantine needs onStepClick); unselected 測定 buttons
    were unreadable on the white board.
  - **検査 live view = the part's crop only** (as legacy), windows such as 型部 live in small views under it,
    their frames on the crop (switch 検査範囲の枠を表示, remembered per PC). After a result the page goes back to live
    after the result time (設定 → 検査画面 per PC, default 3 s; per part on 品番・レシピ管理; 0 = stay). Checked on
    devcalib with 828387YA6A LH (crop 1600×106 stream, katabu view, result → live after 3.0 s). Not yet seen on lab
    with real cameras. **設定 → 検査領域**: the area card and the windows card
    share one part selection.
  - **カメラ page merged into 設定 → カメラ** (2026-12-10): full-resolution snapshot and driver details per camera
    card; `/cameras` redirects there. **切り出しツール** labels of windows on the same strip are stacked, frames nested.
  - **検査結果 page** (`/results`): history of this PC's inspections with filters, detail and CSV export.
  - **日常点検 frames / ①②③ no longer stretched**: the canvas box keeps the canvas shape at the 48vh limit.
  - **MySQL `deltaTime` + `machineNo`**: deltaTime = seconds since the previous inspection here; 号機番号 per PC on
    Settings → MySQL; `aikensa mysql add-columns --apply` adds the nullable column. Tested with a fake server.
    Real server read with the login saved by the user in Settings: MySQL 8.0.46, 3 015 272 rows, no
    `machineNo` before; **column added on the real server 2026-12-09 19:23** (`aikensa mysql add-columns --apply`, user
    approved). `ClipInsertionMachine` is written by another program (7 / 23 / 21 …). Not yet seen: a new row
    from the other lines after the change (no production in the evening), AIKENSA rows with a machine number
    (no PC has its 号機番号 set; `lab` sends test rows only when MySQL is enabled).
- **SiO address on the Settings page (2026-12-11):** Settings → PLC入力 has the SiO unit's IP address / port
  (per PC, `io.yaml`), the connection state, 接続テスト (read only) and 保存して接続 (the I/O reconnects at once;
  refused during an inspection). Tested against a fake unit; not yet on a real SiO unit.
- **Big uploads in pieces (2026-12-11):** the part-package import blanked the station window on the client (a 1 GB
  request body kills the WebView2 page; nothing in the server log). Packages and checkpoints now go to `/api/uploads`
  in 8 MB pieces with a progress line. Reproduced and checked in a pywebview window here (1 GB, ~25 s); not yet
  re-run on the client.
- **Indonesian (2026-12-14):** third UI language (header 日本語 / EN / ID; `frontend/src/i18n/id.ts`) and the manual
  in Indonesian (`help/*.id.md`, pictures `public/manual/id/`). Texts that come with data fall back to English when they
  have no `id` (part names, templates; `config/reasons.yaml` has `id` for every code). The loading page of the station
  window and the text drawn on result images stay ja / en. Translation not yet reviewed by an Indonesian speaker.
- **In-app manual (2026-12-11):** 説明書 button in the header opens `/help` (worker / engineer, ja / en) at the
  section of the open screen; PDFs and pictures in `frontend/public/manual/` (made by `scripts/manual.mjs` from a
  simulated server; pictures with the data folder masked).
- **Variants: delete / rename / undo (2026-12-11):** 元に戻す is one route per part file
  (`POST /api/part-files/<file>/undo`); the part being inspected follows an undo (same part number) or is unselected,
  never left on a recipe id that no longer exists; a removed / renamed variant's picture goes to
  `data/part_history/<file>/pictures` and comes back with its undo; side "empty" cannot silently take the base's.
- **Gauge: YOLO + SAM 2 (2026-12-11):** step `sam_refine` (model task `sam`): each YOLO box, enlarged by `margin`
  (0.1 + 8 px), is the prompt of SAM 2 on a crop around it; the box becomes the mask's rotated extent, so `span`
  measures the outline. No usable mask = `GAUGE_OUTLINE_NG` (never the YOLO box). Tested with a fake SAM and with
  ultralytics SAM 2 tiny (random weights) on this RTX 5060 (~6 s load, 0.08 s per gauge). **Not yet:** real SAM 2
  weights on real gauge images. This PC's GAUGE_100MM part file uses it since 2026-12-14 (backup in
  data/part_history/GAUGE_100MM): NG until a SAM 2 model is linked; mm/px (0.1594, tuned on YOLO widths) to re-check.
- **SAM 2 download + settings (2026-12-14):** 設定 → SAM 2: choose the model (SAM 2 / 2.1 tiny … large,
  config/models/sam2.yaml); the program downloads it (Hugging Face → Meta's server → ultralytics; a source counts
  only when the file is whole and ultralytics loads it strictly as that model; all failing = error with every
  source's reason, nothing linked) and links it to every part's `sam` slot; at the start (auto_download, on) only
  slots without a model. `aikensa models sam-download`. Box expansion (sam_refine margin % + px) per part on the
  same tab, in the part page's AI settings and as a trial value in the 検出ビューア. Tested with file:// sources
  (tests never download: AIKENSA_NO_DOWNLOAD=1). Real download on this PC (2026-12-14): sam2_t from Hugging Face
  (Meta's sam2_hiera_tiny.pt, 156 MB) loaded strictly by ultralytics and linked to DAILY_CHECK/sam@current; SAM ran
  on the GPU. **Not yet:** an image with the gauge on it (the stored 2026-12-10 daily-check images show no gauge).
- `.\scripts\check.ps1`: **all checks passed** on 2026-12-09 (night).

## Next steps, in order

**For this branch (`universal`):**

1. The user's answers to UNIVERSAL_PLAN.md §7: which PLC, which cameras, which kind of model first, where training runs.
2. U3, training (UNIVERSAL_PLAN.md §5).
3. A real PLC, one protocol first: inputs before outputs, outputs only with the machine in a safe state.
4. More than 2 real cameras on one PC (USB3 load): print the long board, measure a square, enter it, calibrate all cameras at one
   board position; then an inspection layout on them with real sensors and lamps.
5. Matching the cameras and the engineering password on a station.
6. Layouts in part packages, agents that select a layout, 日常点検 for other camera sets (UNIVERSAL_PLAN.md §8, "Not there yet").

**From `main` (older list, still open unless struck out):**

0. **Built 2026-12-10 (build order step 1, committed 76b8780):** a production part's crop (rectangle / 4 corners /
   rotation), windows, mm/px, tolerances, 拘束 / 梱包 intervals and result time are saved in the part file
   (variant-aware, backup + 元に戻す); old per-PC values show 品番ファイルへ移す / 破棄; 備考 column per AI
   step.
   **Built 2026-12-10 (build order steps 2–3, committed):** クリップ構成 card on 品番・レシピ管理 (add / remove
   clip, type, 測定しない, nominal per segment, 画像から教える, 試す with the draft, 差分, 保存 / 元に戻す) and checks per
   clip (`select.positions`, compound `source: <check>.ok / .ng`, skipped on a wrong clip count, + 検査を追加).
   As built + deviations: docs/WORKFLOW_DESIGN.md §3.6. Engine + API tested (`test_clip_chain.py`, dry run of every
   edit on every real part file); **not yet tried with real models on `lab`** (restart AIKENSA to load it).
   **Designed, not built:** replay test, 判定 tab, 履歴 (§3.5 steps 4–6; new part as a draft + checklist is built).

1. **Inspection with the real cameras** (station `lab`, two IC4 cameras, RTX 5060). Show a real part. Check the
   verdict, the kekka image and the **pitch strip with real values**: the simulated boards only give
   PART_NOT_FOUND, so values and red NG cells have not been seen in the UI yet. Also check a PLC trigger from the
   I/O page.
   - On each station PC: run `.\scripts\setup.ps1` (managed Python + the matching torch build), then
     `aikensa ml check`.
   - State on 2026-12-09: both lab cameras (20520323 / 20520325) run at 5 fps on `lab`. But they point at a wall
     and a desk mat, not at a jig. Neither calibration board is detected, and `lab` has **no calibration** (no
     intrinsics, no homography). Before an inspection can run:
     1. Mount the cameras over the jig.
     2. Calibrate on キャリブレーション: lens with the intrinsic board in several poses, then the template board
        in both cameras.
     3. Set the part crops on 品番・レシピ管理 → 領域・ウィンドウ.
   - Without calibration, 検査 fails cleanly: "no homographies yet", nothing stored, counters unchanged. The
     inspection page then shows both cameras side by side with a note. The merged view comes back on its own
     once calibration is saved.
   - The MySQL server 10.1.6.253:3306 is reachable from this PC (TCP check, no login).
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
3. ~~Results history screen~~ done 2026-12-09: 検査結果 (`/results`): day range, part, verdict and text filters
   (part number / inspector / PPMS), pages of 100, detail view (kekka image, nama link, pitch table, models, step
   errors), CSV export (`/api/results.csv`, UTF-8 with BOM for Excel). Checked on devcalib's stored rows.
4. Real-hardware run on a production station (7号機 / 2・3号機): real SiO unit, real cameras, PLC button timing.
5. ~~Phase 1c: part / recipe editor~~ built (クリップ構成, 新規; WORKFLOW_DESIGN.md §3.4–§3.9).
6. Long-press redo (§1), once the open questions are answered (13 b/c + the server column choice).
   Assistant: try phase 2 (typed chat) on a station with an RTX 3060 for a day, then phase 3 (voice) of
   docs/ASSISTANT_PLAN.md after the user's OK.
7. 日常点検: test with a real 100 mm gauge on a calibrated station; link `DAILY_CHECK/gauge@current` on each PC
   (Models page) and set the scale of each part from the gauge result.

## Not verified yet (say so when reporting)

- A real PLC (SiO, Modbus TCP or SLMP) and a real MySQL server.
- More than 2 real cameras at once; real sensors and lamps of a layout; more than 4 positions of a layout in one press.
- Matching white and brightness on a real DFK 33UX178 (range of the balance ratios, gain steps, noise, flicker).
- 画像の共有 on Hugging Face itself. The engineering password on a station PC.
- The pitch strip with real values. It uses the same fields as the earlier pitch table, which was checked with a
  real result.
- Sound in the WebView2 station window. Browsers may block sound until the page is clicked once.

## Open questions for the user (docs/DECISIONS.md "Open")

- UNIVERSAL_PLAN.md §7: PLC, cameras, kinds of model, where training runs.
- Engineering password: lock after 15 min, and everything open while no password is set?
- 13: long-press redo (b, c, and the optional server columns). 14: MCP edit commands and access from other PCs.
  17: 日常点検 model on 7号機.

## Local state on this PC (not in git)

- Dev data in `data/`:
  - 2 result rows in `data/db/`, with images in `data/images/`, from the 2026-12-08 devcalib e2e test;
  - `data/settings/devcalib/production.yaml` (part + test values `9999` / `TEST-001`).
  It is safe to delete.
- `.claude/launch.json`: preview configs `aikensa-lab` (8010), `aikensa-devcalib` (8011) and `aikensa-dev8` (8018).
- Remote: GitHub `HiroshimaKasei/HKAI_AIKENSA` with the branches `main` (default), `agc` and `universal`. Push only when asked,
  to the branch, never to `main` (AGENTS.md rule 12).
