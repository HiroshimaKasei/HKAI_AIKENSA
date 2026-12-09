"""Sound library, operator count prompts (拘束 bundle / 梱包 pack) and the sounds API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import OperatorConfig, PartFile, Recipe
from aikensa.domain.sounds import due_prompt, is_sound_name, load_sound_library
from aikensa.engine.library import PartLibrary
from aikensa.engine.runner import RecipeError, compile_recipe

from .conftest import REPO_ROOT

SOUNDS = REPO_ROOT / "config" / "sounds"
PARTS = REPO_ROOT / "config" / "parts"
WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "  # enough bytes to be recognisable; never decoded here


def recipe_raw(**extra: Any) -> dict[str, Any]:
    return {
        "part_number": "P1",
        "name": {"ja": "部品"},
        "image": {"rect": [0, 0, 10, 10]},
        "mm_per_px": 0.1,
        "pipeline": [{"id": "d", "step": "detect_yolo", "model": "m"}],
        "models": {"m": {"alias": "x/clip@current", "task": "detect"}},
        **extra,
    }


def op(**kw: Any) -> OperatorConfig:
    return OperatorConfig.model_validate(kw)


def write_library(root: Path, files: list[str], defaults: dict[str, str] | None = None) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for f in files:
        (root / f).write_bytes(WAV)
    d = defaults or {"ok": "ok.wav", "ng": "ng.wav", "bundle": "bundle.wav", "pack": "pack.wav"}
    lines = ["schema: 1", "defaults:", *(f"  {k}: {v}" for k, v in d.items())]
    (root / "sounds.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------------
# Schema
# ------------------------------------------------------------------------------------------------
def test_operator_section_is_optional_and_parses() -> None:
    assert Recipe.model_validate(recipe_raw()).operator == OperatorConfig()
    r = Recipe.model_validate(recipe_raw(operator={
        "bundle": {"every": 10, "sound": "b.wav", "text": {"ja": "束ねてください", "en": "Bundle"}},
        "pack": {"every": 150, "reset_count": True},
        "sounds": {"ok": "ok.mp3"},
    }))  # fmt: skip
    assert r.operator.bundle is not None and r.operator.bundle.every == 10
    assert r.operator.bundle.text is not None and r.operator.bundle.text.get("en") == "Bundle"
    assert r.operator.pack is not None and r.operator.pack.sound is None and r.operator.pack.reset_count
    assert r.operator.sounds.ok == "ok.mp3" and r.operator.sounds.ng is None


@pytest.mark.parametrize(
    "operator",
    [
        {"bundle": {"every": 0}},
        {"pack": {"every": -5}},
        {"pack": {}},
        {"pack": {"every": 10, "sound": "../stations/x.wav"}},
        {"pack": {"every": 10, "sound": "sub/x.wav"}},
        {"bundle": {"every": 10, "sound": "x.exe"}},
        {"sounds": {"ng": "..\\x.wav"}},
        {"bundle": {"every": 10, "colour": "red"}},
        {"beep": {"every": 10}},
    ],
)
def test_operator_section_rejects_bad_values(operator: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Recipe.model_validate(recipe_raw(operator=operator))


def test_sound_names() -> None:
    assert is_sound_name("mixkit-bell-notification-933.wav") and is_sound_name("a.mp3")
    for bad in ("", ".wav", "../a.wav", "a/b.wav", "a\\b.wav", "a.txt", "sounds.yaml", "a.wav/"):
        assert not is_sound_name(bad), bad


def test_variant_overrides_operator() -> None:
    raw = recipe_raw(
        operator={"bundle": {"every": 10, "text": {"ja": "束ねてください"}}, "pack": {"every": 150}},
        variants={
            "A": {},
            "B": {"operator": {"pack": {"every": 100, "sound": "p.wav"}}},
            "C": {"operator": {"bundle": None}},
        },
    )
    pf = PartFile(raw=raw, file_id="P1")
    a, b, c = (pf.resolve(v).operator for v in ("A", "B", "C"))
    assert a.pack is not None and a.pack.every == 150 and a.pack.sound is None
    # deep merge: only the given keys change, the rest is inherited
    assert b.pack is not None and (b.pack.every, b.pack.sound) == (100, "p.wav")
    assert b.bundle is not None and b.bundle.text is not None and b.bundle.text.ja == "束ねてください"
    # null switches a prompt off for one variant
    assert c.bundle is None and c.pack is not None and c.pack.every == 150


# ------------------------------------------------------------------------------------------------
# Due prompt
# ------------------------------------------------------------------------------------------------
def test_due_prompt_bundle_and_pack_like_legacy() -> None:
    o = op(bundle={"every": 10}, pack={"every": 150})  # 23GO 5902A509
    due = {n: due_prompt(o, n) for n in range(0, 301)}
    assert due[0] is None and due[9] is None and due[11] is None
    assert due[10] == due[20] == due[140] == due[160] == "bundle"
    assert due[150] == due[300] == "pack"  # pack wins when both are due
    assert sum(1 for v in due.values() if v == "bundle") == 30 - 2
    assert sum(1 for v in due.values() if v == "pack") == 2


def test_due_prompt_edge_cases() -> None:
    assert due_prompt(None, 10) is None
    assert due_prompt(OperatorConfig(), 10) is None
    assert due_prompt(op(bundle={"every": 10}), -10) is None
    assert due_prompt(op(bundle={"every": 10}), 50) == "bundle"
    assert due_prompt(op(pack={"every": 50}), 50) == "pack"
    assert due_prompt(op(pack={"every": 50}), 10) is None
    # pack interval that is not a multiple of the bundle interval
    o = op(bundle={"every": 10}, pack={"every": 25})
    assert [due_prompt(o, n) for n in (10, 20, 25, 30, 50)] == ["bundle", "bundle", "pack", "bundle", "pack"]


# ------------------------------------------------------------------------------------------------
# Library + compile check
# ------------------------------------------------------------------------------------------------
def test_shipped_library_has_its_defaults() -> None:
    lib = load_sound_library(SOUNDS)
    assert lib.problems(OperatorConfig()) == []
    for name in (lib.defaults.ok, lib.defaults.ng, lib.defaults.bundle, lib.defaults.pack):
        assert lib.path(name) is not None, name
    assert set(lib.files()) >= {lib.defaults.ok, lib.defaults.ng, lib.defaults.bundle, lib.defaults.pack}


def test_effective_sounds(tmp_path: Path) -> None:
    write_library(tmp_path, ["ok.wav", "ng.wav", "bundle.wav", "pack.wav", "my.wav"])
    lib = load_sound_library(tmp_path)
    eff = lib.effective(
        op(bundle={"every": 10, "sound": "my.wav"}, pack={"every": 50}, sounds={"ng": "my.wav"})
    )
    assert eff == {"ok": "ok.wav", "ng": "my.wav", "bundle": "my.wav", "pack": "pack.wav"}
    assert lib.effective(None)["pack"] == "pack.wav"


def test_missing_sound_fails_compile(tmp_path: Path) -> None:
    write_library(tmp_path, ["ok.wav", "ng.wav", "bundle.wav", "pack.wav"])
    lib = load_sound_library(tmp_path)
    good = Recipe.model_validate(recipe_raw(operator={"bundle": {"every": 10}, "pack": {"every": 50}}))
    compile_recipe(good, sounds=lib)
    compile_recipe(good)  # without a library the sounds are not checked (station keeps inspecting)
    bad = Recipe.model_validate(recipe_raw(operator={"pack": {"every": 50, "sound": "nope.wav"}}))
    with pytest.raises(RecipeError, match=r"pack sound 'nope\.wav'"):
        compile_recipe(bad, sounds=lib)
    bad_ok = Recipe.model_validate(recipe_raw(operator={"sounds": {"ok": "nope.wav"}}))
    with pytest.raises(RecipeError, match=r"ok sound 'nope\.wav'"):
        compile_recipe(bad_ok, sounds=lib)


def test_missing_default_only_matters_when_used(tmp_path: Path) -> None:
    write_library(tmp_path, ["ok.wav", "ng.wav"])  # no bundle.wav / pack.wav
    lib = load_sound_library(tmp_path)
    assert lib.problems(OperatorConfig()) == []
    probs = lib.problems(op(pack={"every": 50}))
    assert len(probs) == 1 and "pack.wav" in probs[0]


def test_bad_manifest(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_sound_library(tmp_path)
    write_library(tmp_path, [], {"ok": "../ok.wav", "ng": "ng.wav", "bundle": "b.wav", "pack": "p.wav"})
    with pytest.raises(ValidationError):
        load_sound_library(tmp_path)


def test_shipped_recipes_sounds_and_legacy_intervals() -> None:
    reasons = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    sounds = load_sound_library(SOUNDS)
    lib = PartLibrary(PARTS, reasons)
    for info in lib.infos():
        compile_recipe(lib.recipe(info.id), reasons, sounds)  # every shipped sound file exists
    expected = {  # (bundle every, pack every) from legacy; see each recipe's legacy.notes OPERATOR
        "828387YA6A/RH": (10, 50),
        "828387YA6A/LH": (10, 50),
        "5902A509/LH": (10, 150),
        "5902A509/RH": (10, 150),
        "5819A107": (10, 170),
    }
    for rid, (bundle, pack) in expected.items():
        o = lib.recipe(rid).operator
        assert o.bundle is not None and o.pack is not None, rid
        assert (o.bundle.every, o.pack.every) == (bundle, pack), rid
    assert lib.recipe("828387YA6A/LH").operator.bundle.sound == "mixkit-software-interface-remove-2576.wav"  # type: ignore[union-attr]
    for rid in ("828XXW0X0P_CLIPSOUNYUUKI/090P", "828XXW0X0P_CLIPSOUNYUUKI/040P", "808387UA1A", "8462284S00"):
        o = lib.recipe(rid).operator
        assert o.bundle is None and o.pack is None, rid  # no legacy prompt found


# ------------------------------------------------------------------------------------------------
# API
# ------------------------------------------------------------------------------------------------
@pytest.fixture
def sound_dir(home: Path) -> Path:
    root = home / "config" / "sounds"
    write_library(root, ["ok.wav", "ng.wav", "bundle.wav", "pack.wav", "extra.mp3"])
    (root / "notes.txt").write_text("not a sound", encoding="utf-8")
    (home / "config" / "secret.wav").write_bytes(b"outside")
    return root


def test_api_lists_sounds(sound_dir: Path, client: TestClient) -> None:
    r = client.get("/api/sounds")
    assert r.status_code == 200
    body = r.json()
    assert [s["name"] for s in body["sounds"]] == ["bundle.wav", "extra.mp3", "ng.wav", "ok.wav", "pack.wav"]
    by_name = {s["name"]: s for s in body["sounds"]}
    assert by_name["ok.wav"]["default_for"] == ["ok"] and by_name["extra.mp3"]["default_for"] == []
    assert by_name["ok.wav"]["size"] == len(WAV)
    assert body["defaults"]["pack"] == "pack.wav" and body["problem"] is None


def test_api_lists_without_manifest(client: TestClient) -> None:
    body = client.get("/api/sounds").json()
    assert body["sounds"] == [] and body["defaults"] == {} and "not found" in body["problem"]


def test_api_serves_a_sound(sound_dir: Path, client: TestClient) -> None:
    r = client.get("/api/sounds/ok.wav")
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    assert r.content == WAV
    assert client.get("/api/sounds/extra.mp3").headers["content-type"] == "audio/mpeg"


@pytest.mark.parametrize(
    "path",
    [
        "/api/sounds/missing.wav",
        "/api/sounds/notes.txt",
        "/api/sounds/sounds.yaml",
        "/api/sounds/..%2Fsecret.wav",
        "/api/sounds/..%5Csecret.wav",
        "/api/sounds/%2e%2e%2fsecret.wav",
        "/api/sounds/..",
        "/api/sounds/CON.wav",
    ],
)
def test_api_rejects_unsafe_or_missing(sound_dir: Path, client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.status_code in (400, 404), (path, r.status_code)
    assert r.content != b"outside"
