# data/ (runtime, not in git)

Default location of everything the program writes. Override with `AIKENSA_DATA_DIR`.

| Folder | Contents |
|---|---|
| `station/` | This PC's own station file (made at the first start) |
| `settings/` | Settings made on this PC, per station; also inspection layouts |
| `parts/` | This PC's part files and their pictures |
| `part_history/` | Earlier versions of edited part files, deleted parts |
| `db/` | SQLite results database |
| `images/` | Inspection images (`nama` raw / `kekka` annotated) |
| `models/` | Model registry (checkpoints by content hash) |
| `calibration/` | Lens and homography files per station and camera set, with their history |
| `datasets/` | データ収集: images for training |
| `part_updates/`, `image_share/` | State of アセット管理 and of 画像の共有 |
| `collected_images/` | 画像の共有: images of every station (collecting PC only) |
| `samples/` | Images replayed by the `file` camera driver in the dev station |
| `logs/` | Rotating application log + native fault log |
