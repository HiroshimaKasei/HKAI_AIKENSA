"""画像の共有: stations send every NG / RECHECK and a share of the other inspections' images to one place in
the background (never during an inspection, never twice, nothing older than the days kept there); the
collecting PC takes them and deletes the old days there. A Hugging Face bucket is made private, a public one
is refused, and the access key never comes out of the API."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aikensa.core import secrets
from aikensa.core.paths import AppPaths
from aikensa.image_share import settings as cfg
from aikensa.image_share.service import ImageShare, picked
from aikensa.image_share.settings import ShareError, ShareSettings
from aikensa.model_updates import settings as model_cfg
from aikensa.results.images import image_paths
from aikensa.results.store import InspectionRow, ResultStore


class Line:
    """A station: its results DB, its images, its image sharing."""

    def __init__(self, root: Path, name: str, api: Any = None, busy: Any = None) -> None:
        self.paths = AppPaths(home=root, data_dir=root / "data")
        self.images = root / "data" / "images"
        (root / "data" / "db").mkdir(parents=True, exist_ok=True)
        self.store = ResultStore(root / "data" / "db" / "results.db")
        self.busy = busy or (lambda: False)
        self.share = ImageShare(self.paths, name, self.store, self.images, lambda: self.busy(), api=api)
        self.n = 0

    def set(self, **kw: Any) -> None:
        token = kw.pop("token", None)
        self.share.save_settings({**self.share.settings().model_dump(exclude={"token"}), **kw}, token)

    def inspect(self, status: str, ts: datetime | None = None, keep: bool = True) -> tuple[str, str]:
        self.n += 1
        ts = ts or datetime.now().replace(hour=12) + timedelta(seconds=self.n)  # each its own file name
        p = image_paths(ts, "TP1/RH", status)
        for rel in (p.raw, p.result):
            f = self.images / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            if keep:
                f.write_bytes(b"jpg " + rel.encode())
        self.store.add_inspection(
            InspectionRow(
                ts=ts, station="s", recipe_id="TP1/RH", part_number="TP1", status=status,  # type: ignore[arg-type]
                reason=None, inspector_id=None, ppms=None, input_status="complete", trigger="io",
                duration_ms=1.0, measurements={}, models={}, trace=[], image_raw=p.raw, image_result=p.result,
            )
        )  # fmt: skip
        return p.raw, p.result


def files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_every_ng_and_a_steady_share_of_the_rest() -> None:
    s = ShareSettings()
    assert (s.upload, s.percent, s.always_ng, s.keep_days, s.cleanup, s.auto_download) == (
        True,
        30,
        True,
        14,
        True,
        True,
    )
    ts = "2026-12-21T10:00:00"
    sent = sum(picked("line1", i, ts, "OK", s) for i in range(2000))
    assert 500 < sent < 700  # about 30 %
    assert [picked("line1", i, ts, "OK", s) for i in range(50)] == [
        picked("line1", i, ts, "OK", s) for i in range(50)
    ]  # the same after a restart
    assert all(picked("line1", i, ts, st, s) for i in range(50) for st in ("NG", "RECHECK"))
    none = s.model_copy(update={"percent": 0, "always_ng": False})
    assert not any(picked("line1", i, ts, st, none) for i in range(200) for st in ("OK", "NG"))


def test_a_station_sends_the_collecting_pc_takes_and_deletes(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    line = Line(tmp_path / "line", "Line 1")
    line.set(target=str(shared), percent=0)  # only NG / RECHECK
    assert line.share.state()["target_from"] == "own" and line.share.state()["kind"] == "folder"
    before = line.inspect("NG")  # made before sending was ever on: no backlog
    line.share.send_once()
    assert not shared.exists() or files(shared) == set()

    ng = line.inspect("NG")
    line.inspect("OK")  # not in the share (0 %)
    line.inspect("RECHECK", keep=False)  # deleted on this PC already: nothing to send
    line.inspect("NG", ts=datetime.now() - timedelta(days=20))  # older than the 14 days kept there
    line.share.send_once()
    assert files(shared) == {f"Line_1/{r}" for r in ng}
    assert not any(before[0] in f for f in files(shared))
    st = line.share.state()
    assert st["send"]["today_files"] == 2 and st["send"]["waiting"] == 0 and st["send"]["state"] == "idle"
    line.share.send_once()  # nothing twice
    assert line.share.state()["send"]["today_files"] == 2

    line.set(raw=False)  # only kekka from now on
    ng2 = line.inspect("NG")
    line.share.send_once()
    assert f"Line_1/{ng2[1]}" in files(shared) and f"Line_1/{ng2[0]}" not in files(shared)

    # the collecting PC: deletes the old days there, takes the rest
    old = shared / "Line_2" / "20250101" / "TP1_RH" / "080000_000_NG_nama.jpg"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    master = Line(tmp_path / "master", "master")
    master.set(target=str(shared), collect=True, upload=False)
    assert master.share.collector()
    master.share.collect_once()
    assert not old.exists() and not (shared / "Line_2").exists()
    got = files(master.paths.collected_images_dir)
    assert got == files(shared) == {f"Line_1/{r}" for r in (*ng, ng2[1])}
    c = master.share.state()["collect"]
    assert c["last_cleanup"]["deleted_files"] == 1 and c["last_download"]["files"] == 3
    assert c["listing"]["stations"] == [
        {
            "station": "Line_1",
            "files": 3,
            "bytes": c["listing"]["bytes"],
            "here": 3,
            "oldest_day": datetime.now().date().isoformat(),
            "newest_day": datetime.now().date().isoformat(),
        }
    ]
    master.share.collect_once()  # nothing new: nothing downloaded again, the last download stays shown
    assert master.share.state()["collect"]["last_download"] == c["last_download"]

    line.set(upload=False)
    line.inspect("NG")
    assert line.share.send_once()["state"] == "off"


def test_nothing_is_sent_while_an_inspection_runs(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    busy = threading.Event()
    busy.set()
    line = Line(tmp_path / "line", "line1", busy=busy.is_set)
    line.set(target=str(shared))
    line.share.send_once()
    ng = line.inspect("NG")
    t = threading.Thread(target=line.share.send_once)
    t.start()
    time.sleep(0.6)
    assert not shared.exists() or files(shared) == set()
    busy.clear()  # the inspection is over
    t.join(5)
    assert files(shared) == {f"line1/{r}" for r in ng}


class Status(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"HTTP {code}")
        self.response = SimpleNamespace(status_code=code)


class FakeHub:
    """The bucket calls of huggingface_hub.HfApi."""

    def __init__(self, token: str) -> None:
        self.token = token
        self.buckets: dict[str, dict[str, Any]] = {}
        self.refuse: int | None = None
        self.calls: list[str] = []

    def bucket_info(self, bucket: str) -> Any:
        if self.refuse:
            raise Status(self.refuse)
        if bucket not in self.buckets:
            raise Status(404)
        return SimpleNamespace(private=self.buckets[bucket]["private"])

    def create_bucket(self, bucket: str, *, private: bool, exist_ok: bool) -> None:
        self.calls.append(f"create {bucket} private={private}")
        self.buckets.setdefault(bucket, {"private": private, "files": {}})

    def batch_bucket_files(self, bucket: str, *, add: Any = None, delete: Any = None) -> None:
        files = self.buckets[bucket]["files"]
        for local, remote in add or []:
            files[remote] = Path(local).read_bytes()
        for remote in delete or []:
            files.pop(remote, None)

    def list_bucket_tree(self, bucket: str, prefix: str | None = None, *, recursive: bool) -> list[Any]:
        return [
            SimpleNamespace(type="file", path=p, size=len(b), uploaded_at=datetime.now())
            for p, b in self.buckets[bucket]["files"].items()
            if p.startswith(prefix or "")
        ]

    def download_bucket_files(self, bucket: str, pairs: list[tuple[str, str]]) -> None:
        for remote, local in pairs:
            Path(local).write_bytes(self.buckets[bucket]["files"][remote])


def test_a_private_bucket_next_to_the_models_with_their_key(tmp_path: Path) -> None:
    hubs: list[FakeHub] = []

    def api(token: str) -> FakeHub:
        hubs.append(FakeHub(token))
        if len(hubs) > 1:
            hubs[-1].buckets = hubs[0].buckets  # one Hugging Face
        return hubs[-1]

    line = Line(tmp_path / "line", "line1", api=api)
    with pytest.raises(ShareError) as e:
        line.share.send_once()
    assert e.value.code == "not_set"
    model_cfg.save(
        line.paths,
        model_cfg.UpdateSettings(
            source="acme/aikensa-models", publishers=["k"], token=secrets.protect("hf_m")
        ),
    )
    st = line.share.state()
    assert (st["target"], st["target_from"], st["kind"], st["collector"]) == (
        "acme/aikensa-images",
        "models",
        "hf",
        False,
    )
    line.share.send_once()
    ng = line.inspect("NG")
    line.share.send_once()
    assert hubs[0].token == "hf_m" and hubs[0].calls == ["create acme/aikensa-images private=True"]
    assert set(hubs[0].buckets["acme/aikensa-images"]["files"]) == {f"line1/{r}" for r in ng}
    assert line.share.test()["files"] == 2

    line.set(token="hf_own")  # a key of its own for the images
    assert line.share.state()["has_token"]
    assert "hf_own" not in cfg.settings_file(line.paths).read_text("utf-8")
    line.inspect("NG")
    line.share.send_once()
    assert hubs[-1].token == "hf_own"
    hubs[-1].refuse = 403
    line.inspect("NG")
    with pytest.raises(ShareError) as e:
        Line(tmp_path / "line", "line1", api=lambda t: hubs[-1]).share.send_once()
    assert e.value.code == "no_write"

    public = FakeHub("hf_x")
    public.buckets["acme/aikensa-images"] = {"private": False, "files": {}}
    other = Line(tmp_path / "other", "other", api=lambda t: public)
    other.set(target="acme/aikensa-images", token="hf_x")
    with pytest.raises(ShareError) as e:
        other.share.test()
    assert e.value.code == "public_bucket"


def test_the_page(client: TestClient, tmp_path: Path) -> None:
    d = client.get("/api/image-share").json()
    assert d["settings"]["upload"] and d["settings"]["percent"] == 30 and d["settings"]["keep_days"] == 14
    assert d["settings"]["cleanup"] and d["target"] is None and d["target_from"] == "none"
    assert not d["collector"] and d["send"]["state"] in ("idle", "off")
    body = {**d["settings"], "target": str(tmp_path / "shared"), "token": "secret-key-1"}
    r = client.put("/api/image-share", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["has_token"] and "secret-key-1" not in r.text and r.json()["target_from"] == "own"
    assert client.put("/api/image-share", json={**body, "percent": 101}).status_code == 422
    assert client.put("/api/image-share", json={**body, "keep_days": 0}).status_code == 422
    bad = client.put("/api/image-share", json={**body, "target": "not a place"})
    assert bad.status_code == 409 and bad.json()["detail"]["code"] == "bad_source"
    t = client.post("/api/image-share/test")
    assert t.status_code == 200 and t.json()["kind"] == "folder" and t.json()["files"] == 0
    assert client.post("/api/image-share/now").status_code == 200


def test_open_the_downloaded_images(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """設定 → 画像の共有 → ダウンロードした画像を開く: Explorer on this PC, never for a browser on the LAN."""
    from aikensa.api.routes import image_share

    opened: list[Path] = []
    monkeypatch.setattr(image_share, "open_folder", opened.append)
    lan = TestClient(client.app, client=("192.168.0.55", 50000))
    assert lan.post("/api/image-share/open-folder").status_code == 403 and not opened
    assert not lan.get("/api/image-share").json()["here"]
    here = TestClient(client.app, client=("127.0.0.1", 50000))
    d = here.get("/api/image-share").json()
    assert d["here"] and here.post("/api/image-share/open-folder").status_code == 204
    assert [str(p) for p in opened] == [d["collect"]["folder"]]

    def fails(folder: Path) -> None:
        raise OSError("no screen")

    monkeypatch.setattr(image_share, "open_folder", fails)
    r = here.post("/api/image-share/open-folder")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_explorer"
