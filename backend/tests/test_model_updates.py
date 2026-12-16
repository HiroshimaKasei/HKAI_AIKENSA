"""Released AI models: publish on one PC, update on another (folder and Hugging Face), and everything that
must stop a model: wrong signature, damaged file, missing class, an inspection running, a person's own
choice."""

from __future__ import annotations

import hashlib
import inspect
import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.core.fetch import fetch
from aikensa.core.paths import AppPaths
from aikensa.engine.library import Inspector
from aikensa.inference.registry import ModelRegistry
from aikensa.model_updates import settings as cfg
from aikensa.model_updates import sources
from aikensa.model_updates.release import Release, UpdateError, new_key, public_key, sign, verify
from aikensa.model_updates.service import ModelUpdates
from aikensa.model_updates.settings import Connection
from tests.test_model_import import PART

REPO_ROOT = Path(__file__).resolve().parents[2]
CLIP, HANIRE = "TP2/clip@current", "TP2/hanire@current"
DETECT = {"task": "detect", "names": {0: "CLIP"}}
CLASSIFY = {"task": "classify", "names": {0: "OK", 1: "HANIRE"}}


@pytest.fixture(autouse=True)
def _fake_checkpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    """Checkpoints here are JSON (task, names, version): no torch needed."""

    def info(self: ModelRegistry, sha: str) -> dict[str, Any]:
        d = json.loads(self.path(sha).read_text("utf-8"))
        return {"blocking": [], **d, "names": {int(k): v for k, v in d["names"].items()}}

    monkeypatch.setattr(ModelRegistry, "info", info)


class Pc:
    def __init__(self, home: Path, part: dict[str, Any] | None = PART) -> None:
        (home / "config" / "stations").mkdir(parents=True)
        reasons = (REPO_ROOT / "config" / "reasons.yaml").read_text(encoding="utf-8")
        (home / "config" / "reasons.yaml").write_text(reasons, encoding="utf-8")
        self.paths = AppPaths(home=home, data_dir=home / "data")
        self.part_file = self.paths.parts_dir / "TEST" / "TP2.yaml"
        self.part_file.parent.mkdir(parents=True)
        if part is not None:
            self.part_file.write_text(yaml.safe_dump(part, allow_unicode=True), encoding="utf-8")
        self.busy = False
        self.changed: list[set[str]] = []
        self.updates = ModelUpdates(
            self.paths, Inspector(self.paths, station="test"), self._when_idle, self.changed.append
        )
        self.reg = self.updates.registry

    def _when_idle(self, fn: Callable[[], None]) -> bool:
        if not self.busy:
            fn()
        return not self.busy

    def link(self, alias: str, info: dict[str, Any], version: str) -> str:
        f = self.paths.data_dir / f"{alias.split('/')[1].split('@')[0]}_{version}.pt"
        f.write_text(json.dumps({**info, "version": version}), "utf-8")
        return str(self.reg.add(f, alias=alias).sha256)

    def publisher(self, source: Path | str, token: str | None = None) -> Pc:
        self.updates.save_settings(str(source), True, token)
        self.updates.become_publisher("engineering")
        return self

    def publish(self, *aliases: str, note: str = "") -> None:
        self.updates.publish(list(aliases), note, wait=True)
        assert self.updates.job["state"] == "done", self.updates.problem

    def follow(self, other: Pc) -> Pc:
        c = cfg.load(other.paths).connection()
        assert c is not None
        self.updates.connect(Connection.from_code(c.code()))
        return self

    def check(self) -> dict[str, str]:
        self.updates.check(wait=True)
        return self.states()

    def states(self) -> dict[str, str]:
        return {r["alias"]: r["state"] for r in self.updates.state()["slots"]}

    def problems(self) -> dict[str, str]:
        return {r["alias"]: r["problem"]["code"] for r in self.updates.state()["slots"] if r["problem"]}


@pytest.fixture
def share(tmp_path: Path) -> Path:
    d = tmp_path / "共有フォルダ"
    d.mkdir()
    return d


@pytest.fixture
def maker(tmp_path: Path, share: Path) -> Pc:
    pc = Pc(tmp_path / "maker").publisher(share)
    pc.link(CLIP, DETECT, "v1")
    pc.link(HANIRE, CLASSIFY, "v1")
    pc.publish(CLIP, HANIRE, note="first")
    return pc


@pytest.fixture
def line(tmp_path: Path, maker: Pc) -> Pc:
    """A station with the first release."""
    pc = Pc(tmp_path / "line").follow(maker)
    assert pc.check() == {CLIP: "same", HANIRE: "same"}
    return pc


# -- the goal: retrain one model, every station gets it --------------------------------------------------
def test_one_retrained_model_reaches_the_station(maker: Pc, line: Pc, share: Path) -> None:
    assert cfg.load(line.paths).auto_update  # on by default
    before = line.part_file.read_bytes()
    old = line.reg.aliases()
    v2 = maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE, note="fewer wrong half-inserted clips")
    assert len(list((share / "models").glob("*.pt"))) == 3  # only the new file was added

    assert line.check() == {CLIP: "same", HANIRE: "same"}
    assert line.reg.aliases() == {CLIP: old[CLIP], HANIRE: v2}
    assert line.part_file.read_bytes() == before  # crop, resolution, thresholds, tolerances stay
    assert line.changed[-1] == {HANIRE}
    s = line.updates.state()
    assert s["release"]["number"] == 2 and s["job"]["done"] == [HANIRE] and s["problem"] is None
    assert "release 2" in line.reg.alias_detail(HANIRE)["note"]
    line.check()
    last = line.updates.state()["last_update"]  # still told after a check with nothing new
    assert (last["number"], last["aliases"]) == (2, [HANIRE])
    assert last["note"] == "fewer wrong half-inserted clips"
    assert len(line.changed) == 2  # nothing new: nothing linked again


def test_auto_update_off_only_tells(maker: Pc, line: Pc) -> None:
    line.updates.save_settings(cfg.load(line.paths).source, False)
    v2 = maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    assert line.check()[HANIRE] == "update"
    assert line.reg.aliases()[HANIRE] != v2
    line.updates.install(wait=True)
    assert line.reg.aliases()[HANIRE] == v2


def test_going_back_lasts_until_a_newer_release(maker: Pc, line: Pc) -> None:
    v1 = line.reg.aliases()[HANIRE]
    maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    line.check()
    line.updates.go_back([HANIRE])
    assert line.reg.aliases()[HANIRE] == v1
    assert line.check()[HANIRE] == "kept" and line.reg.aliases()[HANIRE] == v1  # the next start too
    with pytest.raises(UpdateError, match="no earlier model"):
        line.updates.go_back([HANIRE])
    v3 = maker.link(HANIRE, CLASSIFY, "v3")
    maker.publish(HANIRE)
    assert line.check()[HANIRE] == "same" and line.reg.aliases()[HANIRE] == v3


def test_an_old_release_published_again_goes_to_every_station(maker: Pc, line: Pc) -> None:
    v1 = maker.reg.aliases()[HANIRE]
    maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    line.check()
    maker.reg.set_alias(HANIRE, v1)
    maker.publish(HANIRE, note="back to v1")
    line.check()
    assert line.reg.aliases()[HANIRE] == v1


def test_a_model_chosen_here_is_kept(maker: Pc, line: Pc) -> None:
    mine = line.link(HANIRE, CLASSIFY, "trained here")
    maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    assert line.check()[HANIRE] == "local" and line.reg.aliases()[HANIRE] == mine
    line.updates.install(wait=True)  # 更新 does not take it either
    assert line.reg.aliases()[HANIRE] == mine
    line.updates.install([HANIRE], wait=True)  # only when somebody says so
    assert line.states()[HANIRE] == "same"


# -- models that must not be used -------------------------------------------------------------------------
def test_missing_class_keeps_the_whole_part(maker: Pc, line: Pc) -> None:
    """The station's part file asks for HANIRE; a model without it (and the part's other new model) waits."""
    old = line.reg.aliases()
    part = json.loads(json.dumps(PART))
    part["pipeline"][2]["classes"] = {"OK": "OK", "HALF": "NG"}  # changed on the engineering PC only
    maker.part_file.write_text(yaml.safe_dump(part, allow_unicode=True), encoding="utf-8")
    maker.link(HANIRE, {"task": "classify", "names": {0: "OK", 1: "HALF"}}, "v2")
    maker.link(CLIP, DETECT, "v2")
    maker.publish(CLIP, HANIRE)
    assert line.check() == {CLIP: "update", HANIRE: "update"}
    assert line.problems() == {CLIP: "with", HANIRE: "classes"}
    assert line.reg.aliases() == old
    line.part_file.write_bytes(maker.part_file.read_bytes())  # the part file follows: now it fits
    assert line.check() == {CLIP: "same", HANIRE: "same"} and not line.problems()


def test_publishing_checks_the_model_first(maker: Pc, share: Path) -> None:
    before = (share / "release.json").read_bytes()
    maker.link(HANIRE, {"task": "classify", "names": {0: "GOOD", 1: "HALF"}}, "bad")
    row = {r["alias"]: r for r in maker.updates.publishable()}[HANIRE]
    assert row["changed"] and row["problem"]["code"] == "classes"
    with pytest.raises(UpdateError, match="HANIRE"):
        maker.updates.publish([HANIRE])
    maker.link(HANIRE, DETECT, "wrong kind")
    with pytest.raises(UpdateError, match="classify"):
        maker.updates.publish([HANIRE])
    maker.updates.publish([CLIP], wait=True)  # unchanged
    assert maker.updates.problem and maker.updates.problem["code"] == "nothing"
    assert (share / "release.json").read_bytes() == before


def test_damaged_file_is_not_used(maker: Pc, line: Pc, share: Path) -> None:
    old = line.reg.aliases()
    v2 = maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    f = share / "models" / f"{v2}.pt"
    good = f.read_bytes()
    f.write_bytes(good[:-1] + b"X")
    assert line.check()[HANIRE] == "update" and line.reg.aliases() == old
    assert line.problems() == {HANIRE: "download"} and line.updates.problem["code"] == "download"
    assert not list((line.paths.models_dir / "downloads" / "released").glob("*"))
    f.write_bytes(good)
    assert line.check()[HANIRE] == "same"


def test_only_known_publishers(maker: Pc, line: Pc, share: Path, tmp_path: Path) -> None:
    """Somebody who can write to the repository (stolen account) still cannot give a station a model."""
    old = line.reg.aliases()
    thief = Pc(tmp_path / "thief").follow(maker)
    thief.updates.become_publisher("engineering")
    thief.link(CLIP, DETECT, "evil")
    thief.link(HANIRE, CLASSIFY, "evil")
    thief.publish(CLIP, HANIRE)
    line.check()
    assert line.updates.problem["code"] == "bad_signature" and line.reg.aliases() == old

    env = json.loads((share / "release.json").read_text("utf-8"))
    env["key"] = cfg.load(maker.paths).publishers[0]  # claims to be the known PC
    (share / "release.json").write_text(json.dumps(env), "utf-8")
    line.check()
    assert line.updates.problem["code"] == "bad_signature" and line.reg.aliases() == old
    maker.link(CLIP, DETECT, "v2")
    maker.updates.publish([CLIP], wait=True)  # the publisher does not build on it either
    assert maker.updates.problem["code"] == "bad_signature"


def test_an_old_release_played_again_is_refused(maker: Pc, line: Pc, share: Path) -> None:
    first = (share / "releases" / "0001.json").read_bytes()
    v2 = maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    line.check()
    (share / "release.json").write_bytes(first)
    line.check()
    assert line.updates.problem["code"] == "older" and line.reg.aliases()[HANIRE] == v2


def test_signature_covers_every_character() -> None:
    key = new_key()
    rel = Release(number=1, created_at="t", publisher="p", models={})
    body = sign(rel, key)
    assert verify(body, [public_key(key)]) == rel
    with pytest.raises(UpdateError, match="wrong"):
        verify(body.replace(b'\\"number\\": 1', b'\\"number\\": 2'), [public_key(key)])
    with pytest.raises(UpdateError, match="publisher"):
        verify(body, [])
    for junk in (b"", b"[]", b"{}", b"\xff"):
        with pytest.raises(UpdateError):
            verify(junk, [public_key(key)])


# -- when ----------------------------------------------------------------------------------------------------
def test_never_during_an_inspection(maker: Pc, line: Pc) -> None:
    old = line.reg.aliases()
    maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    line.busy = True
    line.updates.check()
    line.updates._thread.join(0.6)  # type: ignore[union-attr]
    assert line.updates.busy() and line.reg.aliases() == old
    line.busy = False
    line.updates._thread.join(5)  # type: ignore[union-attr]
    assert line.reg.aliases() != old


def test_at_the_start_and_again_when_offline(
    maker: Pc, line: Pc, share: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aikensa.model_updates.service.RETRY_S", 0.05)
    v2 = maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)
    away = share.with_name("away")
    share.rename(away)
    seen = threading.Event()
    real = line.updates.check

    def check(wait: bool = False, quiet: bool = False) -> None:
        real(wait, quiet)
        if line.updates.problem:
            assert line.updates.problem["code"] == "offline" and line.reg.aliases()[HANIRE] != v2
            seen.set()

    monkeypatch.setattr(line.updates, "check", check)
    line.updates.start(delay_s=0.01)
    assert seen.wait(5)
    away.rename(share)
    for _ in range(100):
        if line.reg.aliases()[HANIRE] == v2:
            break
        threading.Event().wait(0.05)
    line.updates.stop()
    assert line.reg.aliases()[HANIRE] == v2


def test_a_running_pc_looks_again_without_noise(maker: Pc, line: Pc, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aikensa.model_updates.service.AGAIN_S", 0.05)
    told: list[dict[str, Any]] = []

    class Bus:
        def publish(self, _type: str, **data: Any) -> None:
            told.append(data)

    line.updates.bus = Bus()  # type: ignore[assignment]
    checks = 0
    real = line.updates.check

    def check(wait: bool = False, quiet: bool = False) -> None:
        nonlocal checks
        real(wait, quiet)
        checks += 1

    def until(ok: Callable[[], bool]) -> bool:
        return any(ok() or threading.Event().wait(0.05) for _ in range(200))

    monkeypatch.setattr(line.updates, "check", check)
    line.updates.start(delay_s=0.01)
    assert until(lambda: checks >= 4)
    assert len(told) == 1 and told[0]["done"] == []  # only the first check after the start is told
    v2 = maker.link(HANIRE, CLASSIFY, "v2")
    maker.publish(HANIRE)  # while the station runs
    assert until(lambda: line.reg.aliases()[HANIRE] == v2 and len(told) == 2)
    line.updates.stop()
    assert told[1]["done"] == [HANIRE]


# -- two publishing PCs -----------------------------------------------------------------------------------
def test_two_pcs_never_overwrite_each_other(maker: Pc, share: Path) -> None:
    src = sources.FolderSource(share)
    was = src.read_release()
    maker.link(CLIP, DETECT, "v2")
    maker.publish(CLIP)
    rel = verify((share / "release.json").read_bytes(), cfg.load(maker.paths).publishers)
    with pytest.raises(UpdateError) as e:
        src.publish(rel, b"mine", {}, was)
    assert e.value.code == "conflict"
    (share / ".publishing").mkdir()
    with pytest.raises(UpdateError) as e:
        src.publish(rel, b"mine", {}, src.read_release())
    assert e.value.code == "busy"


# -- settings ------------------------------------------------------------------------------------------------
def test_keys_stay_on_the_pc(maker: Pc, tmp_path: Path) -> None:
    u = Pc(tmp_path / "x").updates
    u.save_settings("https://huggingface.co/acme/models/tree/main", True, " hf_SECRET ")
    u.become_publisher("eng")
    s = cfg.load(u.paths)
    assert s.source == "acme/models" and s.secret("token") == "hf_SECRET"
    text = cfg.settings_file(u.paths).read_text("utf-8")
    shown = json.dumps(u.state())
    for secret in ("hf_SECRET", s.secret("signing_key") or "?"):
        assert secret not in text and secret not in shown
    u.save_settings("acme/models", False)  # the key is kept ...
    assert cfg.load(u.paths).token and not cfg.load(u.paths).auto_update
    u.save_settings("acme/other", True)  # ... but belongs to one place
    assert cfg.load(u.paths).token is None
    with pytest.raises(UpdateError):
        u.save_settings("acme/other", True, "two words")


def test_key_typed_before_the_connection_code_stays(maker: Pc, tmp_path: Path) -> None:
    """A client PC: somebody saved the access key first and pasted the connection code afterwards."""
    u = Pc(tmp_path / "x").updates
    u.save_settings(None, True, "hf_READ")
    assert u.state()["has_token"] and not u.state()["configured"]
    code = maker.updates.state()["connection_code"]
    u.connect(cfg.Connection.from_code(code))
    s = cfg.load(u.paths)
    assert s.secret("token") == "hf_READ" and u.state()["configured"]
    other = code.split(";")
    other[1] = "acme/other"
    u.connect(cfg.Connection.from_code(";".join(other)))  # another place: the key is not sent there
    assert cfg.load(u.paths).token is None


@pytest.mark.parametrize(
    "bad", ["models", "http://evil.example/x", "a/b/c", "../x/y", "acme/mo dels", "a/b;c"]
)
def test_bad_sources(bad: str) -> None:
    with pytest.raises(UpdateError):
        sources.normalise(bad)


def test_connection_code(maker: Pc) -> None:
    c = cfg.load(maker.paths).connection()
    assert c is not None and Connection.from_code(f"  {c.code()}\n") == c
    for bad in ("", "x;y;z", "aikensa-models;acme/models", f"aikensa-models;acme/models;{'A' * 44}x"):
        with pytest.raises(UpdateError):
            Connection.from_code(bad)


# -- Hugging Face --------------------------------------------------------------------------------------------
class FakeHub:
    """huggingface.co (needs the key, forwards files) and its file server (must never see the key)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.cdn_auth: list[str | None] = []
        self.ranges: list[str | None] = []
        self.cut = 0  # the file server ends the connection after so many bytes (once)
        hub = self

        class Cdn(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None: ...

            def do_GET(self) -> None:
                hub.cdn_auth.append(self.headers.get("Authorization"))
                hub.ranges.append(self.headers.get("Range"))
                data = hub.files[self.path.lstrip("/")]
                start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                body = data[start:]
                self.wfile.write(body[: hub.cut] if hub.cut else body)
                hub.cut = 0

        self.cdn = ThreadingHTTPServer(("127.0.0.1", 0), Cdn)

        class Hub(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None: ...

            def do_GET(self) -> None:
                name = self.path.removeprefix("/acme/models/resolve/main/")
                if self.headers.get("Authorization") != "Bearer hf_read":
                    self.send_error(401)
                elif self.path == "/api/models/acme/models":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"{}")
                elif name not in hub.files:
                    self.send_error(404)
                elif name.endswith(".pt"):
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{hub.cdn.server_port}/{name}")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(hub.files[name])

        self.hub = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
        for srv in (self.cdn, self.hub):
            threading.Thread(target=srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        for srv in (self.cdn, self.hub):
            srv.shutdown()
            srv.server_close()


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeHub]:
    h = FakeHub()
    monkeypatch.setattr(sources, "HF", f"http://127.0.0.1:{h.hub.server_port}")
    yield h
    h.close()


def test_update_from_hugging_face(hub: FakeHub, maker: Pc, share: Path, tmp_path: Path) -> None:
    hub.files = {p.relative_to(share).as_posix(): p.read_bytes() for p in share.rglob("*") if p.is_file()}
    pc = Pc(tmp_path / "hf")
    pc.updates.connect(Connection(source="acme/models", publishers=cfg.load(maker.paths).publishers))
    pc.check()
    assert pc.updates.problem["code"] == "no_access"  # no key yet
    pc.updates.save_settings("acme/models", True, "hf_read")
    assert pc.updates.test() == {"number": 1, "can_publish": False}
    hub.cut = 10  # the connection breaks: it goes on where it stopped
    assert pc.check() == {CLIP: "same", HANIRE: "same"}
    assert "bytes=10-" in hub.ranges
    assert hub.cdn_auth and set(hub.cdn_auth) == {None}  # the key never reached the other server
    del hub.files["release.json"]
    pc.check()
    assert pc.updates.problem["code"] == "older"  # the release disappeared: keep going with what is here


def test_the_key_is_never_sent_unencrypted(tmp_path: Path) -> None:
    ref = SimpleNamespace(url="http://localhost:9/x", sha256="0" * 64, size=1)
    with pytest.raises(RuntimeError):
        fetch(ref, tmp_path / "x", lambda n: None, threading.Event(), "hf_read")


def test_publish_to_hugging_face(hub: FakeHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import huggingface_hub

    real, calls = huggingface_hub.HfApi, []

    class Api:
        private, moved = True, False

        def __init__(self, **kw: Any) -> None:
            inspect.signature(real).bind(**kw)
            assert kw["token"] == "hf_read"

        def model_info(self, repo: str) -> Any:
            return SimpleNamespace(private=self.private, sha="c1")

        def get_paths_info(self, *a: Any, **kw: Any) -> list[Any]:
            inspect.signature(real.get_paths_info).bind(self, *a, **kw)
            return [SimpleNamespace(path=p) for p in a[1] if p in hub.files]

        def create_commit(self, *a: Any, **kw: Any) -> None:
            inspect.signature(real.create_commit).bind(self, *a, **kw)
            assert kw["parent_commit"] == "c1"  # refused by the server when somebody else was faster
            if self.moved:
                err = RuntimeError("precondition failed for hf_read")
                err.response = SimpleNamespace(status_code=412)  # type: ignore[attr-defined]
                raise err
            calls.append([o.path_in_repo for o in a[1]])
            for o in a[1]:
                src = o.path_or_fileobj
                hub.files[o.path_in_repo] = src if isinstance(src, bytes) else Path(src).read_bytes()

    monkeypatch.setattr(huggingface_hub, "HfApi", Api)
    pc = Pc(tmp_path / "eng").publisher("acme/models", "hf_read")
    sha = pc.link(CLIP, DETECT, "v1")
    Api.private = False
    pc.updates.publish([CLIP], wait=True)
    assert pc.updates.problem["code"] == "public_repo" and not calls  # never into a public repository
    Api.private = True
    pc.publish(CLIP)
    assert calls == [[f"models/{sha}.pt", "releases/0001.json", "release.json"]]
    assert hashlib.sha256(hub.files[f"models/{sha}.pt"]).hexdigest() == sha
    pc.link(CLIP, DETECT, "v2")
    Api.moved = True
    pc.updates.publish([CLIP], wait=True)
    assert pc.updates.problem["code"] == "conflict"


# -- a new PC: small package + repository ----------------------------------------------------------------
def test_new_pc_from_a_package_without_models(maker: Pc, tmp_path: Path) -> None:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings
    from tests.conftest import TEST_STATION

    def app(home: Path) -> TestClient:
        (home / "config" / "stations" / "test.yaml").write_text(TEST_STATION, encoding="utf-8")
        return TestClient(create_app(Settings(station="test", home=home), configure_logging=False))

    with app(maker.paths.home) as c:
        assert c.get("/api/transfer/contents", params={"models": False}).json()["model_repo"]
        package = c.get("/api/transfer/export", params={"models": False}).content
    secret = cfg.load(maker.paths).secret("signing_key") or "?"
    assert secret.encode() not in package

    new = Pc(tmp_path / "new", part=None)
    with app(new.paths.home) as c:
        up = c.post("/api/transfer/import", content=package).json()
        assert up["plan"]["model_repo_status"] == "new" and up["plan"]["parts"][0]["models_missing"]
        res = c.post(f"/api/transfer/import/{up['token']}/apply", json={}).json()
        assert "models missing" in res["skipped"]["TP2"]  # without the repository it cannot work
        up = c.post("/api/transfer/import", content=package).json()
        res = c.post(f"/api/transfer/import/{up['token']}/apply", json={"model_repo": True}).json()
        assert res["imported"] == ["TP2"] and sorted(res["models_online"]) == [CLIP, HANIRE]
        for _ in range(100):
            s = c.get("/api/model-updates").json()
            if s["job"]["state"] != "running":
                break
            threading.Event().wait(0.05)
        assert {x["alias"]: x["state"] for x in s["slots"]} == {CLIP: "same", HANIRE: "same"}, s
        assert new.part_file.read_bytes() == maker.part_file.read_bytes()  # crop, detection values, …

        r = c.put("/api/model-updates/settings", json={"source": "nonsense"})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "bad_source"
        assert c.post("/api/model-updates/publish", json={"aliases": [CLIP]}).json()["detail"]["code"] == (
            "not_publisher"
        )
        assert c.post("/api/model-updates/test").json() == {"number": 1, "can_publish": False}
