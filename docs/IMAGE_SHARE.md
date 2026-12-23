# 画像の共有 (image sharing) — design

Stations send a share of their inspection images to one place; one PC collects them (for review and training)
and deletes the old ones there. Built 2026-12-21. Code: `backend/src/aikensa/image_share/`, page
設定 → 画像の共有 (`frontend/src/components/ImageSharePanel.tsx`), manual `engineer#share`.

## Where the images go

- **A private Hugging Face Storage Bucket**, by default `<owner>/aikensa-images` next to the model repository
  (`<owner>/<models>` of 設定 → モデル更新), or a folder (`<model folder>\aikensa-images`), or any `owner/name` / folder
  set on the page.
- Why a bucket and not a model / dataset repository: a repository keeps every file in its git history, so deleting old
  images frees no storage. A bucket has no history: a deleted file is gone and its space is free at once. Buckets count
  toward the organisation's storage (100 GB private on a free organisation, models included).
- A missing bucket is made (private) by the first PC that writes; a public bucket is refused.
- Layout: `<station>/<YYYYMMDD>/<part>/<HHMMSS_mmm>_<STATUS>[_P<position>]_<nama|kekka>.jpg` — the local image
  path with the station id in front (`_P<position>` only with an inspection layout).

## Sending (every station)

- On by default: every NG / RECHECK and 30 % of the other inspections, nama + kekka, nothing older than 14 days.
- Which inspection is sent: `crc32("<station>:<id>:<ts>") % 100 < percent` — the same answer after every restart.
- One background thread (`ImageShare`) reads the results DB through its own read-only connection, takes inspections
  after the cursor (`data/image_share/state.yaml: last_id`), and uploads 10 files at a time, each time only while no
  inspection runs (`production.state != "busy"`). The cursor moves after each upload, so nothing is sent twice and
  an interrupted upload is sent again.
- The first start begins at the newest inspection (no backlog). Images the PC has deleted already are skipped.
- Every 60 s; after an error 5, 15, then 30 minutes. The access key is the page's own (DPAPI-encrypted) or the model
  updates key. Stations usually hold a read-only model key: sending then fails with `no_write` until a key that may
  write is entered on the page.

## Collecting (one PC)

- The collecting PC is the publishing PC (it has the signing key) unless chosen otherwise on the page. Only it deletes.
- Every 30 minutes (and on 今すぐ受け取る・削除する): lists the bucket, deletes the day folders older than `keep_days`
  (default 14), downloads files that are not on this PC (same size) into `data/collected_images/`, 50 at a time,
  while no inspection runs; stops below 5 GB free.
- Downloaded images on the collecting PC are never deleted by this feature. ダウンロードした画像を開く opens the folder in Explorer,
  only on the screen of that PC itself.

## Not verified / open

- Not yet run against Hugging Face itself (tests use a folder and a fake `HfApi` with the bucket calls of
  huggingface_hub 1.33: `bucket_info`, `create_bucket`, `batch_bucket_files`, `list_bucket_tree`,
  `download_bucket_files`).
- Whether a fine-grained key can be limited to one bucket (write but not delete) is not documented; a station's key
  that may write could also delete. Models stay safe: a station takes only releases signed by the publishing PC.
- Images of customer parts leave the factory (private bucket): check this is allowed.
