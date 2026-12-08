# data/ (runtime, not in git)

Default location of everything the program writes. Override with `AIKENSA_DATA_DIR`.

| Folder | Contents |
|---|---|
| `db/` | SQLite results database |
| `images/` | Inspection images (`nama` raw / `kekka` annotated) |
| `models/` | Model registry (checkpoints by content hash) — Phase 1 |
| `calibration/` | Versioned calibration profiles — Phase 1 |
| `samples/` | Images replayed by the `file` camera driver in the dev station |
| `logs/` | Rotating application log + native fault log |
