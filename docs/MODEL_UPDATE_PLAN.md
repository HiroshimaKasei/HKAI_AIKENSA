# Plan: one place for the AI models, every station updates from it

Status: **phases 1 and 2 (§9) are built, 2026-12-16; §0 says what was built and where it differs from the plan below.**
Phases 3 and 4 are proposals. Asked by the user: "a server that keeps the model checkpoints so all will update upon start", with
Hugging Face.

Marks: **[M]** measured or tried on this PC today, **[S]** stated by Hugging Face (links in §10), **[?]** not known yet.

---

## 0. As built (2026-12-16)

User: "update one model file in the server (for retraining), and other can automatically update (make a setting for auto update too,
on by default)"; part settings travel in the part package, which also names the repository.

| Topic | Built |
|---|---|
| Update | **Automatic by default** (設定 → モデル更新 → 自動更新). Off = a notice on the dashboard with 「更新」 (the button is hidden while engineering is locked). Checked 20 s after the start and every 30 minutes (no connection: every 10), without an event while nothing changes; links move only between two inspections. |
| Shared slot | (2026-12-22) A new model lacks a class that only some parts on its slot need: those get a slot of their own with the model they had (`engine/own_slot.py`, `_keep_apart`), the others take the new one. The first release of such a slot lists the models released before for the shared one (`earlier`), so a station that was off for a while follows too. |
| Older programs | (2026-12-22) The list is written with `schema: 2` (parts name their classes, a model may order its ids anew). A program that reads ids refuses it (`bad_release`: update AIKENSA) and keeps its models. |
| What changes | Models only (but see *Shared slot*). No part file is touched: crop, resolution, mm/px, detection values, tolerances stay. |
| Release | `release.json` (newest), `releases/<n>.json`, `models/<sha256>.pt` in a private Hugging Face repository or a folder. The text of the release is signed (Ed25519). A release older than one already seen is refused. |
| Known publishers | Not a list in git: the **connection code** (`aikensa-models;<place>;<public key>`) is pasted once, or comes with a part package. It holds no secret. |
| New PC | A part package without models (0.8 MB instead of 1.2 GB for 17 parts [M]) brings parts, settings, the place and the publisher's key. The access key is typed once per PC, the models are downloaded. |
| Seen | After an update the dashboard says which models came with which release (one day, or until closed; `last` in `updates.yaml`). モデル管理 has 今すぐ確認, a search, and per model 「公開 n」 / 「更新あり」. 接続テスト only tests, and says so. |
| 「元に戻す」 | Back to the model from before the update, kept until a newer release. A model linked by hand on this PC is never replaced automatically. |
| 日常点検 | A result of today made with another gauge model no longer counts. |
| Packages | `cryptography` and `huggingface_hub` are installed on every PC (the plan said: only on the publishing PC), so that every PC can become the publishing PC and the normal program update brings them. Stations download with plain https. |
| Not used | Files uploaded on the Hugging Face website: not signed, so stations ignore them. Publish in モデル管理 → 公開. |

Code: `backend/src/aikensa/model_updates/`, `core/fetch.py`, `api/routes/model_updates.py`; tests: `backend/tests/test_model_updates.py`.
Tried on this PC with two simulated PCs, a shared folder and the real checkpoints: 39 models published, a fresh PC ready after one
package import (29 of 32 recipes; the other 3 have no models on the first PC either), then one model exchanged and taken by the other
PC after a restart with its own crop unchanged. The same day release 1 went to the private
repository `HiroshimaKasei/aikensa-models`, and a simulated new PC took all 38 slots from it (869 MB in about 2 minutes) [M].
**First client PC, 2026-12-16:** release 2 (one keypoint model) reached it with a restart (the SHA-256 in its モデル管理 is the released one). Since
the same day a PC that keeps running looks again every 30 minutes.

### Part settings on the same repository (アセット管理, 2026-12-18)

User: "I also want it to save the part setting file … the client should have some kind of asset manager … better done manually …
just in case wrong settings got updated to the server." Built:

| Topic | Built |
|---|---|
| Where | The same repository and the same publisher keys as the models: `parts.json` (newest list, signed with its own context so a model release can never pass as a part list), `part-releases/<n>.json`, `parts/<sha256>.zip` (one part package per version: part file + pictures, NG reason texts, sounds; no models, no PC values). |
| Taking | **Never automatic.** 品番・レシピ管理 → アセット管理 reads the list when it opens (and the 30-minute timer reads it with the models); the dashboard says when a part of this PC has a newer version. A person presses 「版 n を取り込む」, sees what changes (and in orange which models are not published), then 「取り込む」. Replaced files go to `data/backups/`. |
| Versions | Up to 20 per part listed, every package kept: 「前の版」 takes an earlier one (the way back from a wrong publication). A version is its `content` (SHA-256 over part file + pictures), so the page can say 最新 / 新しい版あり / この PC で変更あり / この PC にない / 未公開. |
| Publishing | Only the publishing PC; drafts and invalid parts are refused; a part using a model slot that is not in the model release is flagged (publish the model too). The package carries the crop and the publishing PC's camera offsets of the part (手動補正 品番毎). |
| Crop / offsets | Compared apart from the rest (`content` leaves the crop out; `crop` and `offsets` are recorded per version): a PC's own crop or offset is not "changed". Taking a version, a PC chooses to take the server's crop (off = keeps its own, `ImportChoice.crop`, also in the .zip import) and the offsets (on when it has none). |
| Archive / delete | Publishing PC, ⋯ of a row: アーカイブ hides a part from the other PCs (a PC that has it sees アーカイブ済み), 復元 shows it again; サーバーから削除 removes the part and its packages from the repository (cannot be undone; publish again from a PC that has it). |
| 日常点検 gauge | User: "the daily inspection for crop and offset should also be uploaded to the server and controlled there." The gauge comes with the program (`config/builtin_parts`), so its file is never published nor replaced: its row (marked 日常点検) publishes only the publishing PC's **crop values** of it, the fields of its PC settings in `part_settings.GAUGE_FIELDS` (canvas crop / corners, rotation, mm/px, the windows of the positions: a window is in pixels of its crop and mm/px was measured on it, so they travel together), and its **camera offsets**. The AI values in the same file (`steps`: SAM border) stay on each PC: they belong to that PC's SAM model. The package (`transfer.package.values_only`) holds only that settings file and the offsets; `content` = `crop` = SHA-256 of the crop values. Taking: 「日常点検の位置もサーバーのものにする」 (merged into this PC's file, `with_gauge_values`; the old file goes to the settings history) and the offsets, chosen apart. A PC that took the newest version is 最新 even when it kept or later moved its own position (「取り込んだ版」), a newer version makes it 新しい版あり (dashboard too). Going back, archive / restore / delete as for any part. A .zip import of the gauge with PC settings now also takes only its crop values. 2026-12-18 (user: the gauge's tolerance could not be changed): its tolerances are saved on the PC too (its file is never edited) and are gauge values: published and taken with the position. |

Code: `model_updates/part_releases.py`, `api/routes/part_updates.py`, `frontend/src/components/PartAssetsPanel.tsx`; tests:
`backend/tests/test_part_updates.py`. Tried with two simulated PCs and a shared folder (publish 2 versions, take, go back) [M];
not yet on Hugging Face or a station.

### Structure of the repository

One repository for all models of all parts. AIKENSA writes it; nobody sorts or uploads files by hand.

```
aikensa-models/                        private
├─ release.json                        the newest release: number, date, publisher, signature, and the list below
├─ releases/
│   ├─ 0001.json                       every release stays (history, way back)
│   └─ 0002.json
└─ models/
    ├─ be021686…08b4.pt                file name = SHA-256 of the content: the same model is stored once,
    └─ 9d6bfdbc….pt                    a retrained one gets a new name, nothing is ever overwritten
```

The list gives each slot its file: `658107YA0A/clip@current` → `be021686…`, name `P658107YA0A_detect.pt`, task, size, note, release.
A slot is `<part>/<role>`; roles in use: `clip`, `clip-flip`, `clip-height`, `hanire`, `katabu`, `katabu-flip`, `end-keypoint`,
`end-segment`. Two parts may use the same file (828447UA0A and 808387UA1A do).

| What | Where | Why |
|---|---|---|
| Our AI models | This repository | Change with each retraining |
| SAM 2, the assistant's model | Not here | Public files, downloaded from their own sources |
| Part files, pictures, crop, tolerances | Part package (.zip) | Values adjusted per machine |
| Program | GitHub `HKAI_AIKENSA` | **Never models**: every PC clones it, and git keeps every old version for good |

Tried with the package of the PC `sekkei-master` (2026-12-16, 1,026 MB): 38 slots, 34 model files, 869 MB, largest 53 MB.

**Hugging Face or GitHub?** Decided 2026-12-16 (user): **Hugging Face**. The comparison, for later:

| | Hugging Face | Second private GitHub repository |
|---|---|---|
| In AIKENSA | Built | Not built: needs a new source in `model_updates/sources.py` |
| Files in git itself | Yes, made for it | Blocked over 100 MiB, under 1 GB per repository advised: full after the first retrainings |
| Git LFS | – | Free: 10 GiB stored and 10 GiB downloaded per month, then downloads stop: about 11 new PCs |
| Release attachments | – | The way that fits: 2 GiB per file, 1,000 files per release, no limit on total size or download |

With GitHub the same structure would be used: `release.json` and `releases/` in git, the model files as attachments of one release
called `models`. GitHub's numbers: <https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases>,
<https://docs.github.com/en/billing/concepts/product-billing/git-lfs>.

---

## 1. Recommendation

**Use one private Hugging Face repository.** One PC publishes tested models. Every station looks there when AIKENSA starts,
downloads only what changed and checks it. At first a person presses 「更新」 before a new model is used.

| Topic | Choice | Why |
|---|---|---|
| Place | Private Hugging Face repository | Made for models, keeps all versions. Free: 100 GB private [S]; we have 1.2 GB in 37 files [M]. |
| Second source | A shared folder or USB stick with the same content | For a site without internet, or a customer who forbids the cloud. Also lets us test without Hugging Face. |
| When | In the background, shortly after the start | The station never waits for the internet before it can inspect. |
| Installing | **After someone presses 「更新」**; automatic is a setting | A new model can change OK / NG results. |
| Part files (crop, mm/px, pitches) | **Not automatic.** Shown as 「新しい版があります」 | They hold values adjusted on each station. |
| Safety | Every release is **signed** by the publishing PC | A `.pt` file can contain program code (§5). |

Not included: SAM 2 and あい-ちゃん's model. They already come from their own public sources with a fixed checksum.

---

## 2. Decisions for you

Answered 2026-12-16: 2 = automatic from the beginning, 4 = yes. Open: 1 and 3.

1. **Cloud.** Do any customers forbid keeping part data or models in an outside cloud? In my test Hugging Face delivered a file from
   a US address [M]; choosing the storage region is listed under the paid Team plan [S]. If it is forbidden: shared folder instead.
2. **Installing.** Press 「更新」 first (recommended), or automatic from the beginning?
3. **Who publishes?** Which PC, and which one or two people? I suggest one engineering PC, not a line PC.
4. **Start of phase 1** (§9).

---

## 3. How it works

```
Engineering PC                     Hugging Face (private)            Station PCs
test a model                       manifest.yaml + signature         at start: is there a newer release?
「公開」 ── signed release ──────►   models/<checksum>.pt   ────────►  download changed files, check them
                                   releases/0012.yaml …              「更新」 → used from the next inspection
                                                                     no internet → go on with what is there
```

**A release** has a number, date, publisher and note ("658107YA0A: fewer wrong half-inserted clips"). It lists, for every model
slot (for example `658107YA0A/clip`), the model's checksum, kind and classes. Model files are never overwritten.

### On a station

1. About 20 seconds after the start AIKENSA reads the small release file. No answer: it tries again later, without an error on 検査.
2. It looks only at the models of the parts on this PC and downloads those that are missing here.
3. Each file is checked (§4). Then 「新しいモデルがあります」 appears with the part, the note and the date.
4. After 「更新」 the models of one part change together, only while no inspection is running.
5. The previous models stay. 「元に戻す」 goes back, also without internet.

| Case on the station | What happens |
|---|---|
| Same model as the release | Nothing |
| Older released model | Offered as an update |
| A part here has no model in a slot | Downloaded and linked without asking: the part could not be inspected before |
| An engineer linked another model on this PC by hand | **Kept.** Shown as 「この PC だけのモデル」 with a button to take the released one |
| The release has a part this PC does not have | Ignored (phase 3 offers the part) |
| The 日常点検 gauge model changes | Today's 日常点検 has to be done again |

Every stored result already records the exact model used, so it can always be seen from when a new model judged.

### On the publishing PC

モデル管理 → **公開**: choose the parts, see what differs from the last release, write a note, publish. It is refused when a part is not
ready. An older release can be published again: that is the way back for all stations at once.

---

## 4. Checks before a model is used

A model that fails one of these is not used. The station keeps the old one and says why.

1. The signature of the release is right.
2. Size and checksum of the file are right. An interrupted download continues where it stopped [M].
3. It loads and is the right kind (detection, keypoint, …).
4. It has every class **this PC's** part file asks for. If not: 「品番の設定も更新が必要です」.
5. Enough disk space is left.

Phase 4 adds test pictures: known OK and NG pictures travel with the release, and the station inspects them with the new model
before 「更新」 can be pressed.

---

## 5. Security

**The main risk:** AIKENSA has to open `.pt` files in a way that can run program code inside them (`inference/checkpoint.py`). Hugging Face
scans uploads but says itself that the scan is not 100 % reliable [S]. Someone who got into the account could reach every station.

| Protection | How |
|---|---|
| **Signature** | The publishing PC signs each release with a key that never leaves it. Stations accept only known publishers. The list comes with the program from GitHub, so a stolen Hugging Face account alone is not enough. |
| **Order** | Signature and checksum are verified **before** a file is opened. |
| **One read-only key per station** | It can read this one repository only [S]. A lost PC: delete its key, the others go on. |
| **Keys stored encrypted** | Entered once in 設定, encrypted for this Windows user like the MySQL password. Never in git, logs, part packages or answers to あい-ちゃん / agents. |
| **Key sent to Hugging Face only** | Downloads are forwarded to another server. Python's standard download code passes the key on to it [M]; ours has to remove it there. A test makes sure of it. |
| **Few people can publish** | One or two accounts with two-step login. Agents and あい-ちゃん can neither publish nor update. |

Good to know: a key that is not used for a year expires by itself [S]. The station then says that a new key is needed.

---

## 6. What you would do (I cannot do this for you)

1. Create a Hugging Face account with a company address and switch on two-step login.
2. Create an organization and a **private** repository, for example `aikensa-models`.
3. Create one key for publishing (write) and one per station (read, this repository only).
4. Type each key into 設定 → モデル更新 on its PC. Do not send keys by chat or e-mail.
5. If the factory network is filtered: allow `huggingface.co` and `*.hf.co`. The second is where the test file came from [M]; the full
   list of addresses is not documented on the pages I read [?].

---

## 7. Cost and size

- **Storage:** 1.2 GB now [M] of 100 GB free [S]. A new release adds only the changed files, at most about 53 MB each for our own
  models [M].
- **Plan:** free should be enough. Team costs $20 per user and month [S] and adds control over keys and storage region.
- **Limits:** free accounts may make 1,000 to 5,000 requests in 5 minutes [S]; a station needs a few per start. There is also a download
  allowance whose size I did not find [?]. Whether a free organization allows keys limited to one repository is not stated [?].
  **Phase 1 checks both first.**

---

## 8. How it fits into AIKENSA

| Part | Today | Change |
|---|---|---|
| Model store (`inference/registry.py`) | Files by checksum, links with history | Remember where a link came from; change several links in one step |
| Download (`assistant/local/downloads.py`) | Resume + checksum, public files only | Shared module, with the key and the redirect rule |
| Check (`engine/model_assign.py`) | Kind, loads, classes | Used as it is |
| Part packages (`transfer/package.py`) | Export / import by .zip | Used for part files in phase 3 |
| Start (`update.ps1`) | Program update from GitHub | Unchanged; models are updated by the running server |
| New | – | `model_updates/` (release file, signature, sources, station, publish), 設定 → モデル更新, notice on the dashboard |

Publishing needs the `huggingface_hub` package on the publishing PC. Stations need no new package: they use plain downloads, and the
package for signatures is already installed [M].

---

## 9. Phases

Each phase ends with a short report, and the next one starts after your OK.

| Phase | What | Tested |
|---|---|---|
| **1. Publish** | Release file, signature, folder and Hugging Face as sources, 公開 on モデル管理. First the two open points of §7 | Publish to a folder and to a private test repository; wrong key, interrupted upload, two people publishing at once |
| **2. Stations** | Check at start, download, checks, 「更新」, 「元に戻す」, notice, setting (ask / automatic / off) | No internet, connection cut, damaged file, wrong signature, missing class, hand-linked model kept, inspection running; key never sent to another server |
| **3. Part files** | New parts and new versions of part files are offered; local changes are shown side by side and never overwritten without a question | A station with its own crop and tolerances keeps them |
| **4. Test pictures** | OK / NG pictures with the release, inspected before 「更新」; after that, automatic installing becomes reasonable | A deliberately bad model is stopped |

All of it is tested on simulated stations first, then on one real station before the others.

| Risk | Answer |
|---|---|
| A new model is worse | Note and date are shown, 「元に戻す」 on the station, the old release published again for all, test pictures in phase 4 |
| Stations use different models | The dashboard shows the release of this PC; results record the model |
| Hugging Face is down or changes its rules | Stations go on with their models; the same release works from a shared folder |
| The publishing PC is lost | Its key is taken out of the publisher list and a new one added with a program update |

---

## 10. Sources

- Storage and sizes: <https://huggingface.co/docs/hub/storage-limits>
- Prices and regions: <https://huggingface.co/pricing>
- Keys: <https://huggingface.co/docs/hub/security-tokens>
- Request limits: <https://huggingface.co/docs/hub/rate-limits>
- `.pt` scanning: <https://huggingface.co/docs/hub/security-pickle>

Measured on 2026-12-16: size and number of models on this PC; checksum in the file list, continuing a download in the middle and
the delivering server, with a small public test file; the key being passed on after a redirect, with two local test servers.
