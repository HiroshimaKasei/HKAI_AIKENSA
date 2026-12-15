"""The local AI assistant against a stand-in for llama-server (``fake_llama.py``, a real child process) and a
made-up graphics card. Nothing is downloaded: the "internet" is a small server on 127.0.0.1."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from datetime import date, timedelta
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest
import yaml

from aikensa.assistant.core import COMMANDS
from aikensa.assistant.local import downloads, service, tools
from aikensa.assistant.local.catalog import FileRef, load_catalog
from aikensa.assistant.local.chat import _Screen, asked_day, which_result
from aikensa.assistant.local.gguf import GgufError, read_gguf
from aikensa.assistant.local.gpu import GB, GpuMemory
from aikensa.assistant.local.llama import LlamaServer
from aikensa.assistant.local.numbers import Known, Sentences
from aikensa.core.paths import AppPaths
from aikensa.inference import ultralytics_backend
from aikensa.inference.ultralytics_backend import UltralyticsBackend
from aikensa.runtime.gpu_priority import GpuGuest, GpuPriority

from .test_mcp import Station, st  # noqa: F401
from .test_production import BAD, REPO_ROOT, prod_home  # noqa: F401

FAKE = Path(__file__).with_name("fake_llama.py")


# -- files ---------------------------------------------------------------------------------------
def gguf(arch: str = "qwen35", chat: bool = True, data: int = 4096, extra: bytes = b"", **meta: Any) -> bytes:
    """A small GGUF file: a header and one table of numbers."""

    def s(x: str) -> bytes:
        return struct.pack("<Q", len(x.encode())) + x.encode()

    rows = {"general.architecture": arch, "general.name": "Tiny", f"{arch}.block_count": 2, **meta}
    if chat:
        rows["tokenizer.chat_template"] = "{{ messages }}"
    out = b"GGUF" + struct.pack("<IQQ", 3, 1, len(rows))
    for k, v in rows.items():
        out += s(k) + (struct.pack("<I", 8) + s(v) if isinstance(v, str) else struct.pack("<II", 4, v))
    out += s("w") + struct.pack("<IQIQ", 1, data // 4, 0, 0)
    out += b"\0" * (-len(out) % 32)
    return out + b"\1" * data + extra


class Web:
    """A download server with Range support; ``cut``: drops the connection after so many bytes."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.cut: list[int] = []
        self.ranges: list[str | None] = []
        web = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None: ...

            def do_GET(self) -> None:
                data = web.files.get(self.path.lstrip("/"))
                if data is None:
                    self.send_error(404)
                    return
                rng = self.headers.get("Range")
                web.ranges.append(rng)
                start = int(rng.split("=")[1].split("-")[0]) if rng else 0
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                end = start + web.cut.pop(0) if web.cut else len(data)
                self.wfile.write(data[start:end])

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def put(self, name: str, data: bytes) -> dict[str, Any]:
        self.files[name] = data
        url = f"http://127.0.0.1:{self.http.server_port}/{name}"
        return {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


@pytest.fixture
def web() -> Iterator[Web]:
    w = Web()
    yield w
    w.http.shutdown()


class FakeGpu:
    def __init__(self) -> None:
        self.total, self.free = 8 * GB, 7 * GB
        self.version: tuple[int, ...] | None = (621, 47)

    def memory(self) -> GpuMemory | None:
        return GpuMemory(self.total, self.free) if self.version else None

    def name(self) -> str | None:
        return "Test GPU" if self.version else None

    def driver(self) -> tuple[int, ...] | None:
        return self.version


class FakeLlama(LlamaServer):
    log_: Path
    made: ClassVar[list[FakeLlama]] = []

    def command(self) -> list[str]:
        FakeLlama.made.append(self)
        # the interpreter itself: a venv's python.exe starts a second process, which would not be frozen
        exe = getattr(sys, "_base_executable", sys.executable)
        return [exe, str(FAKE), str(self.port), str(self.log_), str(self.model)]


class Ai:
    """The assistant of the running test station ``st``."""

    def __init__(self, st: Station, web: Web, log: Path) -> None:  # noqa: F811
        self.st, self.web, self.log = st, web, log
        self.ai = st.state.local_ai
        self.gpu: FakeGpu = self.ai.gpu

    def get(self) -> dict[str, Any]:
        return self.st.http.get("/api/settings/local-ai").json()  # type: ignore[no-any-return]

    def put(self, **kw: Any) -> Any:
        return self.st.http.put("/api/settings/local-ai", json={"enabled": True, **kw})

    def install(self, mid: str = "good") -> dict[str, Any]:
        self.st.http.post("/api/local-ai/models", json={"recommended": mid}).raise_for_status()
        return self.job()

    def job(self) -> dict[str, Any]:
        wait(lambda: self.get()["job"]["state"] != "running")
        return self.get()["job"]  # type: ignore[no-any-return]

    def on(self, **kw: Any) -> None:
        self.put(**kw).raise_for_status()
        self.settled("ready")

    def settled(self, state: str) -> None:
        wait(lambda: self.ai.status_ != "starting")
        assert self.ai.status_ == state, self.ai.error

    def ask(self, question: str, **kw: Any) -> list[dict[str, Any]]:
        body = {"conversation": "test-talk-1", "question": question, **kw}
        with self.st.http.stream("POST", "/api/local-ai/ask", json=body) as r:
            assert r.status_code == 200, r.read()
            return [json.loads(ln) for ln in r.iter_lines()]

    def asked(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def alive(self) -> list[FakeLlama]:
        return [s for s in FakeLlama.made if s.p is not None and s.p.poll() is None]


def wait(fn: Any, timeout: float = 20) -> None:
    end = time.monotonic() + timeout
    while not fn():
        assert time.monotonic() < end
        time.sleep(0.01)


def text(events: list[dict[str, Any]]) -> str:
    out = ""
    for e in events:
        out = "" if e["type"] == "clear" else out + e.get("text", "")
    return out


@pytest.fixture
def ai(st: Station, web: Web, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Ai]:  # noqa: F811
    paths = st.rt.paths
    paths.assistant_dir.mkdir(parents=True)
    for f in (REPO_ROOT / "config" / "assistant").glob("*.md"):
        (paths.assistant_dir / f.name).write_bytes(f.read_bytes())
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("build/bin/llama-server.exe", b"MZ")
        f.writestr("../evil.dll", b"x")
    cat = yaml.safe_load((REPO_ROOT / "config" / "models" / "assistant.yaml").read_text(encoding="utf-8"))
    cat["runtime"]["builds"] = [
        {"id": "new", "min_driver": [580, 0], "files": [web.put("llama.zip", z.getvalue())]}
    ]
    label = {"label": {"ja": "良", "en": "Good (recommended)"}, "note": {"ja": "", "en": ""}}
    pic = web.put("pic.gguf", gguf("clip", chat=False))
    cat["models"] = {
        "good": {**label, "license": "mit", "model": web.put("good.gguf", gguf()), "mmproj": pic},
        "other": {**label, "license": "mit", "model": web.put("other.gguf", gguf(extra=b"2"))},
        "english": {**label, "license": "mit", "model": web.put("en.gguf", gguf(extra=b"english"))},
        "picture": {**label, "license": "mit", "model": pic},
    }
    (paths.models_config_dir / "assistant.yaml").write_text(
        yaml.safe_dump(cat, allow_unicode=True), encoding="utf-8"
    )
    FakeLlama.log_ = tmp_path / "asked.jsonl"
    FakeLlama.made = []
    monkeypatch.setattr(service, "WATCH_S", 0.05)
    st.state.local_ai.server_class = FakeLlama
    st.state.local_ai.gpu = FakeGpu()
    yield Ai(st, web, FakeLlama.log_)
    st.state.local_ai.close()
    wait(lambda: not [s for s in FakeLlama.made if s.p is not None])


# -- off -----------------------------------------------------------------------------------------
def test_off_by_default(ai: Ai) -> None:
    s = ai.get()
    assert s["here"] and s["status"]["state"] == "off" and not s["settings"]["enabled"]
    assert s["installed"] == [] and s["contexts"] == [16384, 24576, 32768]
    assert ai.put().status_code == 409  # no model yet
    r = ai.st.http.post("/api/local-ai/ask", json={"conversation": "c" * 8, "question": "x"})
    assert (r.status_code, r.json()["detail"]) == (409, "off")
    assert ai.st.http.post("/api/local-ai/start").status_code == 409
    ai.st.ready()
    ai.st.inspect()
    assert FakeLlama.made == [] and ai.st.rt.gpu._guest is None
    assert ai.st.rt.inspector.on_out_of_memory is None


# -- installing a model ----------------------------------------------------------------------------
def test_install_use_undo_remove(ai: Ai) -> None:
    job = ai.install()
    assert (job["state"], job["kind"], job["label"]) == ("done", "install", "Good")
    assert job["bytes"] == job["total"]
    s = ai.get()
    (m,) = s["installed"]
    assert m["test"]["ok"] and m["test"]["tools"] and m["test"]["picture"] and m["free_license"]
    assert s["settings"]["model"] == "good" and s["runtime"]["installed"]
    assert s["status"]["state"] == "off" and ai.alive() == []  # tested, not switched on
    root = ai.ai.store.root
    assert not list(root.rglob("evil.dll")) or (root / "runtime" / "b13304-new" / "evil.dll").is_file()
    assert not list((root / "downloads").iterdir())
    assert ai.st.http.post("/api/local-ai/models", json={"recommended": "good"}).status_code == 409

    ai.on()
    first = ai.alive()
    assert len(first) == 1 and ai.get()["running"]["model"] == "good"
    assert ai.install("other")["state"] == "done"  # the self-test borrows the GPU …
    ai.settled("ready")  # … and the assistant comes back
    assert ai.get()["running"]["model"] == "good"
    ai.st.http.post("/api/local-ai/models/other/use").raise_for_status()
    ai.settled("ready")
    assert ai.get()["running"]["model"] == "other" and len(ai.alive()) == 1
    assert ai.st.http.delete("/api/local-ai/models/other").status_code == 409  # in use
    ai.st.http.post("/api/local-ai/undo").raise_for_status()
    ai.settled("ready")
    s = ai.get()["settings"]
    assert (s["model"], s["previous"]) == ("good", "other")
    ai.st.http.delete("/api/local-ai/models/other").raise_for_status()
    assert ai.st.http.post("/api/local-ai/undo").status_code == 409
    ai.put(enabled=False)
    assert ai.alive() == [] and ai.ai.running is None and ai.st.rt.gpu._guest is None


def test_a_model_must_pass_its_test(ai: Ai) -> None:
    job = ai.install("english")
    assert job["state"] == "error" and "Japanese" in job["error"]
    assert ai.get()["settings"]["model"] is None
    assert ai.st.http.post("/api/local-ai/models/english/use").status_code == 409
    job = ai.install("picture")
    assert "picture module" in job["error"]
    assert [m["id"] for m in ai.get()["installed"]] == ["english"]


def test_own_file(ai: Ai) -> None:
    http = ai.st.http

    def send(data: bytes) -> str:
        uid = http.post("/api/uploads").json()["id"]
        http.put(f"/api/uploads/{uid}?offset=0", content=data).raise_for_status()
        return uid  # type: ignore[no-any-return]

    def take(data: bytes, pic: bytes | None = None, name: str = "Mein Modell.gguf") -> Any:
        body = {"upload": send(data), "filename": name}
        if pic:
            body["mmproj_upload"] = send(pic)
        return http.post("/api/local-ai/models", json=body)

    whole = gguf()
    bad = {
        "damaged": (whole[:-100], None),
        "not a model": (b"PK\3\4" + b"x" * 100, None),  # .pt = a zip
        "cut in the header": (whole[:40], None),
        "picture module": (gguf("clip", chat=False), None),
        "no conversation": (gguf(chat=False), None),
        "one of several": (gguf(**{"split.count": 3}), None),
        "wrong picture module": (whole, whole),
    }
    for what, (data, pic) in bad.items():
        r = take(data, pic)
        assert r.status_code == 422, what
    left = [f for f in ai.ai.store.root.rglob("*") if f.is_file()]
    assert left == [] and ai.get()["installed"] == []
    assert take(whole, gguf("clip", chat=False)).status_code == 200
    assert ai.job()["state"] == "done"
    (m,) = ai.get()["installed"]
    assert (m["id"], m["source"], m["license"]) == ("mein-modell", "file", None)
    assert take(whole).status_code == 409  # the name is taken


def test_cancel_and_damaged_download(ai: Ai) -> None:
    ai.web.files["good.gguf"] = gguf(extra=b"?")[: len(gguf())][:-1] + b"?"  # not what was promised
    job = ai.install()
    assert "checksum" in job["error"] and not list(ai.ai.store.root.rglob("model.gguf*"))
    ai.web.files["good.gguf"] = gguf()
    ai.web.cut = [10] * 1000
    http = ai.st.http
    http.post("/api/local-ai/models", json={"recommended": "good"}).raise_for_status()
    http.post("/api/local-ai/job/cancel").raise_for_status()
    assert ai.job()["state"] == "cancelled"


def test_download_goes_on_where_it_stopped(web: Web, tmp_path: Path) -> None:
    data = bytes(range(256)) * 40
    ref = FileRef(**web.put("a.bin", data))
    web.cut = [1000, 2000]
    got: list[int] = []
    downloads.fetch(ref, tmp_path / "a.bin", got.append, threading.Event())
    assert (tmp_path / "a.bin").read_bytes() == data and sum(got) == len(data)
    assert web.ranges == [None, "bytes=1000-", "bytes=3000-"]
    gone = FileRef(url=ref.url + "x", sha256=ref.sha256, size=ref.size)
    with pytest.raises(downloads.DownloadError, match="404"):
        downloads.fetch(gone, tmp_path / "b.bin", got.append, threading.Event())


def test_no_network_and_no_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(downloads.DownloadError, match="downloads are off"):
        downloads.search("qwen")
    with pytest.raises(downloads.DownloadError, match="disk"):
        downloads.need_disk(tmp_path, 10**16)


def test_hugging_face_files(monkeypatch: pytest.MonkeyPatch) -> None:
    def lfs(path: str, size: int) -> dict[str, Any]:
        return {"path": path, "size": size, "lfs": {"oid": "0" * 64}}

    tree = [
        lfs("m-Q8.gguf", 9), lfs("m-Q4.gguf", 5), lfs("big-00001-of-00002.gguf", 50), {"path": "README.md"},
        lfs("mmproj-F32.gguf", 4), lfs("mmproj-F16.gguf", 2),
    ]  # fmt: skip
    info = {"id": "a/b", "sha": "abc", "gated": False, "tags": ["license:gemma"], "downloads": 3}
    monkeypatch.setattr(downloads, "_api", lambda p: tree if "tree" in p else info)
    d = downloads.files("a/b")
    assert [f["path"] for f in d["files"]] == ["m-Q4.gguf", "m-Q8.gguf"] and d["split_files"] == 1
    assert d["mmproj"]["path"] == "mmproj-F16.gguf" and d["free_license"] is False
    assert d["files"][0]["url"].endswith("/a/b/resolve/abc/m-Q4.gguf")  # this version, not "main"
    assert downloads.repo_name("https://huggingface.co/a/b/tree/main?x=1") == "a/b"
    assert downloads.repo_name("qwen 4b") is None
    assert downloads.search("a/b")[0]["repo"] == "a/b"


def test_shipped_catalog() -> None:
    cat = load_catalog(AppPaths(REPO_ROOT, REPO_ROOT / "data"))
    assert cat.models["qwen3.5-4b"].tested and cat.runtime.build_for((621, 47)).id == "cuda13"  # type: ignore[union-attr]
    assert cat.runtime.build_for((560, 0)).id == "cuda12"  # type: ignore[union-attr]
    assert cat.runtime.build_for((500, 0)) is None and cat.runtime.build_for(None) is None
    for m in cat.models.values():  # fixed versions: the same file on every PC
        assert "/resolve/main/" not in m.model.url and set(m.label) == {"ja", "en", "id"}


# -- GPU memory ------------------------------------------------------------------------------------
def test_memory(ai: Ai) -> None:
    ai.install()
    ai.gpu.free = int(1.5 * GB)
    ai.put().raise_for_status()
    ai.settled("error")
    assert ai.get()["status"]["error"]["code"] == "memory" and ai.alive() == []
    ai.gpu.free = 7 * GB
    ai.st.http.post("/api/local-ai/start").raise_for_status()  # try again
    ai.settled("ready")
    assert ai.get()["running"]["context"] == 16384
    ai.gpu.free = int(0.1 * GB)  # another program takes it
    wait(lambda: ai.ai.status_ == "error")
    assert ai.alive() == []
    ai.gpu.total, ai.gpu.free = 12 * GB, 11 * GB
    ai.on(context=32768)
    assert ai.get()["running"]["context"] == 32768
    assert ai.put(context=999).status_code == 422
    ai.put(enabled=False)
    ai.gpu.version = None
    ai.put()
    ai.settled("error")
    assert ai.get()["status"]["error"]["code"] in ("no_gpu", "no_runtime")


def test_out_of_memory_during_an_inspection(ai: Ai, monkeypatch: pytest.MonkeyPatch) -> None:
    ai.install()
    ai.on()

    class OutOfMemoryError(RuntimeError): ...

    monkeypatch.setattr(ultralytics_backend, "_bgr_for_model", lambda image, model: image)
    b = UltralyticsBackend.__new__(UltralyticsBackend)
    b._lock = threading.Lock()
    b.free_cache = lambda: None  # type: ignore[method-assign]
    tries = []

    def predict(*a: Any, **kw: Any) -> list[Any]:
        tries.append(bool(ai.alive()))
        if len(tries) == 1:
            raise OutOfMemoryError("CUDA out of memory")
        return []

    b._predict = predict  # type: ignore[method-assign]
    detect = partial(b.detect, None, None, conf=0.5, iou=0.5, imgsz=640, max_det=9)
    with pytest.raises(OutOfMemoryError):
        detect()  # no assistant to close: the error stays
    tries.clear()
    b.on_out_of_memory = ai.st.rt.inspector.on_out_of_memory
    assert detect() == []
    assert tries == [True, False]  # closed, then the step ran once more
    assert ai.ai.status_ == "error" and ai.ai.error["code"] == "memory"  # type: ignore[index]


def test_release_models() -> None:
    b = UltralyticsBackend.__new__(UltralyticsBackend)
    b._lock = threading.Lock()
    freed = []
    b.free_cache = lambda: freed.append(1)  # type: ignore[method-assign]
    b._models = {("a", "detect"): 1, ("b", "detect"): 2}  # type: ignore[dict-item]
    b._sahi = {("b", "x", "y"): 3}  # type: ignore[dict-item]
    assert b.release({"a"}) == 2 and list(b._models) == [("a", "detect")] and b._sahi == {}
    assert b.release({"a"}) == 0 and freed == [1]


# -- inspections first -------------------------------------------------------------------------------
def test_the_order_of_pause_and_resume() -> None:
    g, seen = GpuPriority(), []
    g.begin()
    g.register(GpuGuest(lambda: seen.append("pause"), lambda: seen.append("go"), lambda p: seen.append(p)))
    g.begin()
    g.end()
    assert seen == ["pause"] and g.busy  # registered during an inspection: waits at once
    g.end()
    g.part_loaded("TP1")
    assert seen == ["pause", "go", "TP1"] and not g.busy and g.wait_idle(0)
    g.register(GpuGuest(lambda: 1 / 0, lambda: None, lambda p: None))  # type: ignore[arg-type,return-value]
    with g.inspection():
        pass  # a broken guest never stops an inspection


def test_frozen_while_inspecting(ai: Ai) -> None:
    ai.install()
    ai.on()
    ai.st.ready()
    body = {"conversation": "long-talk", "question": "ながく話して"}
    with ai.st.http.stream("POST", "/api/local-ai/ask", json=body) as r:
        lines = r.iter_lines()
        while json.loads(next(lines))["type"] != "text":
            pass
        with ai.st.busy():
            (server,) = ai.alive()
            assert server._frozen
            types = []
            while (ev := json.loads(next(lines)))["type"] != "waiting":
                types.append(ev["type"])
            assert ev["on"] is True
            time.sleep(0.3)
        assert ai.st.prod.last["status"] == "OK" and not server._frozen  # type: ignore[index]
        while (ev := json.loads(next(lines)))["type"] != "waiting":
            pass
        assert ev["on"] is False
        assert json.loads(next(lines))["type"] == "text"  # the same answer goes on
        r2 = ai.st.http.post("/api/local-ai/ask", json={**body, "question": "x"})
        assert (r2.status_code, r2.json()["detail"]) == (409, "busy")
    wait(lambda: ai.asked()[-1].get("stopped"))  # closing the page stops the model
    assert text(ai.ask("x")) == "わかりました。"


# -- answers ---------------------------------------------------------------------------------------
def test_answers(ai: Ai) -> None:
    ai.install()
    ai.on()
    ai.st.ready()
    ai.st.inspect()
    ev = ai.ask("今日は何本検査した?", page="inspection")
    assert text(ev) == "良品は 1 本です。"  # "let me look" is gone
    assert {"type": "looked_up", "command": "get_production_summary"} in ev
    assert ev[-1]["type"] == "done" and ev[-1]["looked_up"] == 1
    system = ai.asked()[-1]["messages"][0]["content"]
    assert "日常点検" in system and "{manual}" not in system and "![" not in system
    assert {t["function"]["name"] for t in ai.asked()[-1]["tools"]} == {*tools.LOOKUPS, "offer_page"}

    ev = ai.ask("うそを言って")
    assert text(ev) == "検査画面を見てください。" and ev[-1]["held_back"] == 1

    ev = ai.ask("画面をひらく")
    assert next(e for e in ev if e["type"] == "page")["page"] == "results"
    n = len([m for m in ai.asked()[-1]["messages"] if m["role"] == "user"])
    assert n == 3  # it remembers the conversation
    assert ai.st.http.delete("/api/local-ai/conversations/test-talk-1").status_code == 204
    ai.ask("x")
    assert len([m for m in ai.asked()[-1]["messages"] if m["role"] == "user"]) == 1
    assert ai.st.http.post("/api/local-ai/ask", json={"conversation": "x", "question": ""}).status_code == 422


def test_it_always_answers(ai: Ai) -> None:
    """Also when it would look things up for ever, or says nothing the first time."""
    ai.install()
    ai.on()
    ev = ai.ask("なんども調べて")
    assert text(ev) == "これで答えます。" and ev[-1]["looked_up"] == 3 and not ev[-1]["empty"]
    assert "<worker_manual" in ai.asked()[-1]["stop"]  # copying the manual after the answer ends it
    ai.st.http.delete("/api/local-ai/conversations/test-talk-1")
    ev = ai.ask("だまって")
    assert text(ev) == "わかりました。" and ai.asked()[-1]["tool_choice"] == "none"


def test_it_only_looks(ai: Ai) -> None:
    """Never an operate command, whatever the model writes; looking works with the MCP server switched off."""
    assert all(COMMANDS[n].kind == "R" for n in tools.LOOKUPS)
    ai.install()
    ai.on()
    ev = ai.ask("TP1にして")
    assert text(ev) == "それはできません。" and ai.st.prod.part is None
    assert not [e for e in ev if e["type"] == "looked_up"]
    assert ai.st.http.get("/api/settings/assistant").json()["enabled"] is False


def test_why_looks_the_result_up_first(ai: Ai) -> None:
    ai.install()
    ai.on()
    ai.st.dets["clip"] = BAD
    ai.st.ready()
    ai.st.inspect()
    rid = ai.st.prod.last["id"]  # type: ignore[index]
    ev = ai.ask("なぜNG?")
    sent = ai.asked()[-1]["messages"]
    call = sent[-2]["tool_calls"][0]["function"]
    assert (call["name"], json.loads(call["arguments"])) == ("analyze_ng", {"result_id": rid})
    assert "ピッチ" in sent[-1]["content"] and ev[-1]["looked_up"] == 1
    chat = ai.ai.chat
    assert chat is not None
    last = chat.last_result()
    for q, lang, want in (
        ("検査39番はなぜNG?", "ja", 39),
        ("39番の検査がNGの理由は?", "ja", 39),
        ("Why was inspection #39 NG?", "en", 39),
        ("Kenapa inspeksi nomor 39 NG?", "id", 39),
        ("なぜ12月11日の検査は6件だけ?", "ja", None),
        ("今日のNGの原因は?", "ja", None),
        ("なぜ日常点検をするの?", "ja", None),
        ("Why is it NG?", "en", rid),
    ):
        assert which_result(q, lang, True, last) == want, q
    assert which_result("なぜNG?", "ja", False, last) is None
    ai.st.prod.last = None  # after a restart: the stored one
    again = chat.last_result()
    assert again and (again["id"], again["verdict"]) == (rid, "NG")
    state = chat.station_state("inspection", "ja")
    assert state["last_result"]["reason"] == last["reason"]["ja"]  # type: ignore[index]
    assert state["inspected_today"].startswith("1 in all: 0 OK, 1 NG, 0 RECHECK; OK rate (良品率) 0.0 %")
    assert state["current_count_since_reset"] == "0 OK, 1 NG, 0 RECHECK"


def test_what_a_small_model_mixes_up() -> None:
    today = date.today()
    assert asked_day("今日一番多いNGの理由は?") == today.isoformat()
    assert asked_day("How many NG yesterday?") == (today - timedelta(days=1)).isoformat()
    assert asked_day("今日と昨日の違いは?") is None and asked_day("12月10日は?") is None
    seen: list[dict[str, Any]] = []
    screen = _Screen(Known("5"), [], seen.append, 0.0)
    screen.feed("結果はありません。\n<function=get_last_result>\n</function>\n</tool_call>\n5本です。\n")
    screen.flush()
    assert screen.text() == "結果はありません。\n5本です。" and screen.held_back == 3
    row = {"not_ok_in_a_row": 6, "same_reason_in_a_row": {"reason": "X", "count": 1}, "or_more": False}
    codes = tools.to_text(
        {"reason": "CLIP_PITCH_NG", "n": {"CLIP_PITCH_NG": 3}}, "ja", {"CLIP_PITCH_NG": "ピッチ"}
    )
    assert codes == '{"reason":"ピッチ","n":{"ピッチ":3}}'
    day = {"ok": 14, "ng": 5, "recheck": 1, "yield_pct": 70.0}
    rates = json.loads(tools.to_text(day, "ja"))
    assert rates["ok_rate_percent (良品率)"] == 70.0 and rates["ng_rate_percent (不良率)"] == 25.0
    said = tools.to_text(row, "ja")
    assert "6 results in a row" in said and "this same reason: 1 in a row" in said
    assert "all with this reason" in tools.to_text(
        {"not_ok_in_a_row": 2, "same_reason_in_a_row": {"count": 2}}, "en"
    )


def test_comes_back_after_a_restart_and_ends_with_aikensa(ai: Ai, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "START_DELAY_S", 0.05)
    ai.install()
    ai.on()
    (s,) = ai.alive()
    p = s.p
    ai.ai.close()
    assert p is not None and p.poll() is not None
    ai.ai.start()
    wait(lambda: ai.ai.status_ == "ready")
    (s,) = ai.alive()
    assert s.p is not None
    s.p.kill()  # it dies by itself: said, not hidden
    wait(lambda: ai.ai.status_ == "error")
    assert ai.ai.error["code"] == "ended"  # type: ignore[index]


def test_only_the_station_pc_changes_it(ai: Ai, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.api.routes import assistant, local_ai

    monkeypatch.setattr(local_ai, "is_local", lambda r: False)
    monkeypatch.setattr(assistant, "is_local", lambda r: False)
    assert ai.get()["here"] is False
    assert ai.put().status_code == 403
    assert ai.st.http.post("/api/local-ai/models", json={"recommended": "good"}).status_code == 403
    assert ai.st.http.get("/api/local-ai/status").status_code == 200


# -- header, numbers, sentences ----------------------------------------------------------------------
def test_gguf_header(tmp_path: Path) -> None:
    f = tmp_path / "m.gguf"
    f.write_bytes(
        gguf(**{"qwen35.embedding_length": 64, "qwen35.attention.head_count": 4,
                "qwen35.attention.head_count_kv": 2})
    )  # fmt: skip
    g = read_gguf(f)
    assert (g.name, g.is_chat_model, g.is_picture_module) == ("Tiny", True, False)
    assert g.context_bytes(1000) == 2 * 2 * (16 + 16) * 2 * 1000
    f.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 2**60, 1))
    with pytest.raises(GgufError, match="damaged"):
        read_gguf(f)


def test_number_check() -> None:
    k = Known("OK 1,234 本、良品率 0.986、104.27 mm、許容 ±0.5、品番 82833W090P、P1 P11、12月11日")
    for ok in (
        "1234本です", "１２３４本", "98.6 %", "104.3 mm", "0.5 mm", "82833W090P", "1. まず", "P1-P11",
        "W090P", "十分です", "千二百三十四本",
    ):  # fmt: skip
        assert k.unknown(ok) == [], ok
    for bad in ("1235本", "98.7 %", "五千本", "five thousand parts", "dua ratus", "99999W111Z", "AB12-9999"):
        assert k.unknown(bad), bad
    c = k.copy()
    c.add("5000")
    assert c.unknown("五千本") == [] and k.unknown("五千本")


def test_sentences() -> None:
    s = Sentences()
    out = [x for p in ("「はい。", "」と", "言う。次", " 1.5 mm. Next\n") for x in s.feed(p)]
    assert out == ["「はい。」", "と言う。", "次 1.5 mm.", " Next\n"] and s.flush() == ""
    assert (
        s.feed("1. It is 38.5 mm. ") == ["1. It is 38.5 mm."]
        and s.feed("\n2. Then 12. ")[-1] == "2. Then 12."
    )
