"""SAM 2 on this PC (設定 → SAM 2): the program downloads the chosen SAM 2 model, tries every source in
order, errors when all fail (nothing linked), links it to the parts' SAM slots; the box expansion before SAM
is a part value (AI settings). Sources are file:// URLs: the tests never download (AIKENSA_NO_DOWNLOAD=1)."""

from __future__ import annotations

import copy
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.core.paths import AppPaths
from aikensa.core.settings import Settings
from aikensa.engine.library import PartLibrary
from aikensa.inference.registry import ModelRegistry
from aikensa.inference.sam_download import (
    MIN_BYTES,
    SamDownloadError,
    SamOption,
    download,
    fetch,
    load_catalog,
    verify_weights,
)
from aikensa.runtime.sam_models import SOURCE_PREFIX, SamModels

from .conftest import REPO_ROOT
from .test_part_transfer import STATION
from .test_sam_refine import GAUGE, sam2_state

MAGIC = b"SAM2-TEST"
RID = "GAUGE_100MM/2_SEAM"


def fake_verify(path: Path, file: str) -> None:
    """Stands for verify_weights: the test weights start with MAGIC."""
    if not path.read_bytes().startswith(MAGIC):
        raise SamDownloadError("not SAM 2 weights")


def weights(path: Path, tag: bytes = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(MAGIC + tag + bytes(MIN_BYTES + 10))
    return path


def gauge_raw() -> dict[str, Any]:
    raw = copy.deepcopy(yaml.safe_load(GAUGE.read_text(encoding="utf-8")))
    raw["models"]["sam"] = {"alias": "DAILY_CHECK/sam@current", "task": "sam"}
    pipe = raw["pipeline"]
    i = next(n for n, s in enumerate(pipe) if s["id"] == "count")
    pipe.insert(i + 1, {"id": "refine", "step": "sam_refine", "source": "gauge", "model": "sam"})
    next(s for s in pipe if s["id"] == "length")["source"] = "refine"
    raw["verdict"].insert(2, {"when": "empty(refine)", "reason": "GAUGE_OUTLINE_NG"})
    return raw


def make_home(root: Path, sources: dict[str, list[str]]) -> Path:
    (root / "config" / "stations").mkdir(parents=True)
    (root / "config" / "stations" / "st.yaml").write_text(STATION, encoding="utf-8")
    for f in ("reasons.yaml", "sounds/sounds.yaml"):
        (root / "config" / f).parent.mkdir(parents=True, exist_ok=True)
        (root / "config" / f).write_text((REPO_ROOT / "config" / f).read_text(encoding="utf-8"), "utf-8")
    cat = {
        "default": "sam2_t",
        "models": {
            mid: {"label": {"ja": mid, "en": mid}, "file": f"{mid}.pt", "size_mb": 1, "sources": urls}
            for mid, urls in sources.items()
        },
    }
    (root / "config" / "models").mkdir(parents=True)
    (root / "config" / "models" / "sam2.yaml").write_text(yaml.safe_dump(cat), encoding="utf-8")
    parts = root / "data" / "parts" / "DAILY_CHECK" / "GAUGE"
    parts.mkdir(parents=True)
    (parts / "GAUGE_100MM.yaml").write_text(yaml.safe_dump(gauge_raw(), allow_unicode=True), "utf-8")
    return root


def sam_models(home: Path) -> SamModels:
    paths = AppPaths(home=home, data_dir=home / "data")
    lib = PartLibrary(paths.parts_dir, reasons_file=paths.reasons_file)
    return SamModels(paths, lib, ModelRegistry(paths.models_dir), verify=fake_verify)


# -- the catalogue ---------------------------------------------------------------------------------
def test_shipped_catalogue() -> None:
    cat = load_catalog(REPO_ROOT / "config" / "models" / "sam2.yaml")
    assert cat.default == "sam2_t"
    assert {"sam2_t", "sam2_b", "sam2.1_t", "sam2.1_b"} <= set(cat.models)
    for mid, o in cat.models.items():
        assert o.file == f"{mid}.pt"
        assert all(u.startswith("https://") for u in o.sources) and len(o.sources) >= 2
        assert "huggingface.co" in o.sources[0]  # Hugging Face first, then Meta's server
    with pytest.raises(ValueError):
        SamOption(label={}, file="gauge.pt", size_mb=1, sources=["https://x/y.pt"])
    with pytest.raises(ValueError):
        SamOption(label={}, file="sam2_t.pt", size_mb=1, sources=["ftp://x/y.pt"])


# -- download ------------------------------------------------------------------------------------------
def test_next_source_when_one_fails_and_error_when_all_fail(tmp_path: Path) -> None:
    good = weights(tmp_path / "src" / "good.pt")
    bad = tmp_path / "src" / "not_sam.pt"
    bad.write_bytes(bytes(MIN_BYTES + 10))
    missing = tmp_path / "src" / "missing.pt"
    opt = SamOption(
        label={}, file="sam2_t.pt", size_mb=1, sources=[missing.as_uri(), bad.as_uri(), good.as_uri()]
    )
    seen: list[str] = []
    path, url = download(opt, tmp_path / "work", lambda got, total, u: seen.append(u), verify=fake_verify)
    assert url == good.as_uri() and path.name == "sam2_t.pt"
    assert path.read_bytes() == good.read_bytes()
    assert bad.as_uri() in seen  # the wrong file was downloaded, then refused
    assert not list((tmp_path / "work").rglob("*.part"))

    opt2 = opt.model_copy(update={"sources": [missing.as_uri(), bad.as_uri()]})
    with pytest.raises(SamDownloadError) as err:
        download(opt2, tmp_path / "work", verify=fake_verify)
    msg = str(err.value)
    assert "any source" in msg and "missing.pt" in msg and "not SAM 2 weights" in msg
    assert not (tmp_path / "work" / "sam2_t" / "sam2_t.pt").exists()  # nothing left to use


def test_short_or_tiny_files_and_no_network_in_tests(tmp_path: Path) -> None:
    tiny = tmp_path / "tiny.pt"
    tiny.write_bytes(b"<html>not found</html>")
    with pytest.raises(SamDownloadError, match="not a model"):
        fetch(tiny.as_uri(), tmp_path / "out.pt")
    assert not (tmp_path / "out.pt").exists()
    with pytest.raises(SamDownloadError, match="network downloads are off"):
        fetch("https://huggingface.co/facebook/sam2-hiera-tiny/resolve/main/x.pt", tmp_path / "x")


def test_verify_weights_names_what_the_file_holds(tmp_path: Path) -> None:
    torch = pytest.importorskip("torch")
    f = tmp_path / "sam2_b.pt"
    torch.save({"model": sam2_state(96, 12)}, f)  # tiny weights under the base name
    with pytest.raises(SamDownloadError, match=r"holds sam2_t\.pt, not sam2_b\.pt"):
        verify_weights(f, "sam2_b.pt")
    sd = sam2_state(96, 12)
    sd["no_obj_embed_spatial"] = torch.zeros(1)
    torch.save(sd, f)
    with pytest.raises(SamDownloadError, match=r"holds sam2\.1_t\.pt"):
        verify_weights(f, "sam2_b.pt")
    torch.save({"model.0.conv.weight": torch.zeros(1)}, f)
    with pytest.raises(SamDownloadError, match="no SAM 2 model"):
        verify_weights(f, "sam2_b.pt")
    torch.save({"model": sam2_state(96, 12)}, f.with_name("sam2_t.pt"))  # right trunk, weights missing
    with pytest.raises(SamDownloadError, match="ultralytics cannot load it"):
        verify_weights(f.with_name("sam2_t.pt"), "sam2_t.pt")


# -- the PC's SAM model --------------------------------------------------------------------------------
def test_download_once_and_link_every_sam_slot(tmp_path: Path) -> None:
    src = weights(tmp_path / "src" / "t.pt")
    home = make_home(tmp_path / "h", {"sam2_t": [src.as_uri()], "sam2_b": [(tmp_path / "nope.pt").as_uri()]})
    sam = sam_models(home)
    s = sam.state()
    assert s["model"] == "sam2_t" and s["auto_download"] is True
    assert [x["alias"] for x in s["slots"]] == ["DAILY_CHECK/sam@current"]
    assert s["slots"][0]["sha256"] is None and len(s["slots"][0]["recipes"]) == 3
    assert sam.missing() == ["DAILY_CHECK/sam@current"]

    out = sam.apply(wait=True)
    assert out["job"]["state"] == "done" and out["job"]["linked"] == ["DAILY_CHECK/sam@current"]
    slot = out["slots"][0]
    assert slot["model"] == "sam2_t" and slot["file"].endswith("sam2_t.pt")
    assert next(m for m in out["models"] if m["id"] == "sam2_t")["downloaded"]
    e = sam.registry.resolve_alias("DAILY_CHECK/sam@current")
    assert e.source == f"{SOURCE_PREFIX} sam2_t: {src.as_uri()}"
    assert not list((home / "data" / "models" / "downloads").rglob("*.pt"))  # moved into the store

    src.unlink()  # already on this PC: no second download
    assert sam.apply(wait=True)["job"]["state"] == "done"

    # every source of sam2_b fails: an error, the slot keeps its model
    bad = sam.apply("sam2_b", wait=True)
    assert bad["job"]["state"] == "error" and "nope.pt" in bad["job"]["error"]
    assert sam.registry.resolve_alias("DAILY_CHECK/sam@current").sha256 == e.sha256
    with pytest.raises(ValueError):
        sam.apply("sam9_x")


def test_automatic_run_fills_only_slots_without_a_model(tmp_path: Path) -> None:
    src = weights(tmp_path / "src" / "t.pt")
    home = make_home(tmp_path / "h", {"sam2_t": [src.as_uri()]})
    sam = sam_models(home)
    own = weights(tmp_path / "own_sam.pt", b"own")
    sam.registry.add(own, alias="DAILY_CHECK/sam@current", name="own_sam.pt")
    sam.apply(only_missing=True, wait=True)
    assert sam.registry.resolve_alias("DAILY_CHECK/sam@current").file.endswith("own_sam.pt")  # kept

    sam.save_settings(None, auto_download=False)
    sam.start(delay_s=0)
    time.sleep(0.2)
    assert sam.job["state"] == "done"  # (the run above) nothing new started
    with pytest.raises(ValueError):
        sam.save_settings("sam9_x", True)


# -- API -----------------------------------------------------------------------------------------------
@contextmanager
def app_client(home: Path) -> Iterator[TestClient]:
    from aikensa.api.app import create_app

    app = create_app(Settings(station="st", home=home), configure_logging=False)
    with TestClient(app) as c:
        c.app.state.aikensa.runtime.sam.verify = fake_verify  # type: ignore[attr-defined]
        yield c


def _wait_job(c: TestClient) -> dict[str, Any]:
    for _ in range(200):
        s = c.get("/api/settings/sam").json()
        if s["job"]["state"] != "running":
            return s
        time.sleep(0.02)
    raise AssertionError("the SAM download did not finish")


def test_settings_api_choose_apply_and_expand(tmp_path: Path) -> None:
    t = weights(tmp_path / "src" / "t.pt")
    b = weights(tmp_path / "src" / "b.pt", b"base")
    home = make_home(tmp_path / "h", {"sam2_t": [t.as_uri()], "sam2_b": [b.as_uri()]})
    with app_client(home) as c:
        s = c.get("/api/settings/sam").json()
        assert s["model"] == "sam2_t" and s["job"]["state"] == "idle"
        assert s["parts"] == [
            {"recipe_id": "GAUGE_100MM/1_LEFT", "file_id": "GAUGE_100MM", "variant": None,
             "name": s["parts"][0]["name"], "step": "refine", "enabled": True, "margin_px": 8, "margin": 0.1,
             "builtin": False, "local": False, "program_margin_px": None, "program_margin": None}
        ]  # fmt: skip
        assert c.put("/api/settings/sam", json={"model": "sam9_x"}).status_code == 422
        s = c.put("/api/settings/sam", json={"model": "sam2_b", "auto_download": False}).json()
        assert s["model"] == "sam2_b" and s["auto_download"] is False
        assert c.post("/api/settings/sam/apply", json={}).status_code == 200
        s = _wait_job(c)
        assert s["job"]["state"] == "done" and s["slots"][0]["model"] == "sam2_b"

        # the box expansion is a part value: written into the part file, shown on both pages
        r = c.put(f"/api/parts/{RID}/inference/refine", json={"values": {"margin_px": 20, "margin": 0.05}})
        assert r.status_code == 200, r.text
        step = next(x for x in r.json()["steps"] if x["step"] == "refine")
        assert step["margin_px"] == 20 and step["margin"] == 0.05
        assert step["expand_keys"] == ["margin_px", "margin"]
        assert step["conf_key"] is None and step["size_key"] is None
        part = home / "data" / "parts" / "DAILY_CHECK" / "GAUGE" / "GAUGE_100MM.yaml"
        refine = next(x for x in yaml.safe_load(part.read_text("utf-8"))["pipeline"] if x["id"] == "refine")
        assert refine["margin_px"] == 20 and refine["margin"] == 0.05
        assert c.get("/api/settings/sam").json()["parts"][0]["margin_px"] == 20
        for bad in ({"margin_px": 600}, {"margin_px": 2.5}, {"margin": -0.1}, {"conf": 0.5}):
            assert c.put(f"/api/parts/{RID}/inference/refine", json={"values": bad}).status_code == 422, bad
        # the 検出ビューア tries a value without saving it
        from aikensa.engine.inference_settings import apply_values

        insp = c.app.state.aikensa.runtime.inspector  # type: ignore[attr-defined]
        tried = apply_values(insp.recipe(RID), {"refine": {"margin_px": 40}})
        assert next(s for s in tried.pipeline if s.id == "refine").params["margin_px"] == 40
