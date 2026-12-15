"""新規品番: a new part file starts as a 下書き (draft, ``status: draft``), made from a copy of an existing
part or from a template (docs/WORKFLOW_DESIGN.md §3.4). A draft is not on 品番選択, cannot be inspected and
writes no results; the part page shows its checklist (what is set, what is still as created) and 公開 removes
the draft status once its models are ready.

* copy: one part (a file, or one variant of it) with its steps, verdict rules and values and a new identity.
  Not copied: ``legacy`` (its ``result_dir`` would name the other part's MySQL rows) and the picture. Models:
  ``own`` = new aliases ``<new file>/<role>@current`` that start at the same model files (a model linked to
  the new part later does not change the source part), ``share`` = the same aliases (one model update
  changes both parts).
* template: ``config/part_templates/templates.yaml`` lists part files without identity; the identity is put
  after their ``schema: 1`` line and ``__PART__`` becomes the new file's name (model aliases).

The file as created is kept in ``part_history/<file>/created/`` (the checklist compares with it); a test
runs the part on its images that データ収集 saved (``OK_…`` / ``NG_…`` file names say what is expected).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import LocalizedText, PartFile, Recipe
from aikensa.engine.model_check import part_model_report
from aikensa.engine.part_edit import PartEditError, history_dir, set_values
from aikensa.engine.runner import compile_recipe
from aikensa.engine.variants import FILE_ID, split_raw
from aikensa.imageio import imread

if TYPE_CHECKING:
    from aikensa.engine.library import Inspector, PartLibrary
    from aikensa.inference.registry import ModelRegistry

log = logging.getLogger(__name__)

TEMPLATES_INDEX = "templates.yaml"
PART_TOKEN = "__PART__"
FOLDER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")  # customer / vehicle folder names
NOT_COPIED = ("legacy", "thumbnail", "status", "part_number", "name", "side", "customer", "vehicle")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp")
# データ収集 file names: <prefix><YYYYmmdd_HHMMSS_mmm>_<recipe id, '/' -> '-'>.<ext>
CAPTURE = re.compile(r"^(?P<prefix>.*?)\d{8}_\d{6}_\d{3}_(?P<suffix>.+)$")
MAX_SCAN = 50_000  # files looked at under the dataset folder (a network share can be big)
MAX_TEST = 40  # images one test runs on (newest first; OK and NG alike)


# ------------------------------------------------------------------------------------------------
# Templates
# ------------------------------------------------------------------------------------------------
class TemplateEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.yaml$")
    label: LocalizedText
    help: LocalizedText | None = None


class TemplateIndex(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: Literal[1] = Field(1, alias="schema")
    templates: dict[str, TemplateEntry] = {}


def templates_dir(paths: AppPaths) -> Path:
    return paths.config_dir / "part_templates"


def load_templates(paths: AppPaths) -> dict[str, TemplateEntry]:
    """The templates in their order (none when the folder is missing)."""
    f = templates_dir(paths) / TEMPLATES_INDEX
    if not f.is_file():
        return {}
    return TemplateIndex.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {}).templates


def template_body(paths: AppPaths, template_id: str) -> str:
    """The template's text after its ``schema: 1`` line (comments before it are about the template)."""
    entry = load_templates(paths).get(template_id)
    if entry is None:
        raise KeyError(f"template '{template_id}' not found")
    text = (templates_dir(paths) / entry.file).read_text(encoding="utf-8").replace("\r\n", "\n")
    _head, sep, body = text.partition("\nschema: 1\n")
    if not sep:
        if not text.startswith("schema: 1\n"):
            raise ValueError(f"template {entry.file}: no 'schema: 1' line")
        body = text[len("schema: 1\n") :]
    return body


# ------------------------------------------------------------------------------------------------
# Creating
# ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class NewPart:
    file_id: str
    part_number: str
    name_ja: str
    customer: str
    vehicle: str
    name_en: str = ""
    side: Literal["LH", "RH"] | None = None
    source: str | None = None  # recipe id to copy
    template: str | None = None  # template id
    models: Literal["own", "share"] = "own"


def _q(v: str) -> str:
    """A YAML double-quoted scalar (JSON strings are valid YAML)."""
    return json.dumps(v, ensure_ascii=False)


def identity_text(req: NewPart) -> str:
    en = req.name_en.strip()
    name = f"{{ ja: {_q(req.name_ja.strip())}" + (f", en: {_q(en)}" if en else "")
    lines = [
        f"part_number: {_q(req.part_number.strip())}",
        f"name: {name} }}",
        *([f"side: {req.side}"] if req.side else []),
        f"customer: {_q(req.customer)}",
        f"vehicle: {_q(req.vehicle)}",
        "status: draft                                     # 下書き: 公開 on 品番・レシピ管理 removes it",
    ]
    return "\n".join(lines) + "\n"


def _check_request(req: NewPart, files: dict[str, PartFile], paths: AppPaths) -> Path:
    if not FILE_ID.match(req.file_id):
        raise PartEditError(f"file name '{req.file_id}': letters, digits, _ and - only (up to 64)")
    for what, v in (("customer", req.customer), ("vehicle", req.vehicle)):
        if not FOLDER.match(v):
            raise PartEditError(f"{what} '{v}': letters, digits, _ . and - only (it is a folder name)")
    pn = req.part_number.strip()
    if not pn or len(pn) > 64 or any(c in pn for c in "\r\n\t"):
        raise PartEditError("part number: 1 to 64 characters, one line")
    if not req.name_ja.strip():
        raise PartEditError("the Japanese name is required")
    if (req.source is None) == (req.template is None):
        raise PartEditError("start from a part (copy) or from a template")
    if req.file_id in files:
        raise PartEditError(f"a part file '{req.file_id}' already exists ({files[req.file_id].path})")
    for other in files.values():
        for v in other.variants or [None]:
            try:
                r = other.resolve(v)
            except Exception:
                continue
            if r.part_number == pn:
                raise PartEditError(f"part number {pn} is already used by {r.id}")
    dest = paths.parts_dir / req.customer / req.vehicle / f"{req.file_id}.yaml"
    if dest.exists():
        raise PartEditError(f"{dest} already exists")
    return dest


class _Dumper(yaml.SafeDumper):
    """Like hand-written part files: lists of numbers and small maps of plain values on one line, list items
    indented under their key (``pipeline:`` / ``  - id: …``)."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        super().increase_indent(flow, False)


class _Top(dict):  # type: ignore[type-arg]
    """The top level of a part file: always one key per line."""


def _inline(v: Any, depth: int = 0) -> bool:
    if isinstance(v, list):
        return depth < 2 and all(_inline(x, depth + 1) for x in v)
    if isinstance(v, dict):
        return depth < 2 and all(_inline(x, depth + 1) for x in v.values())
    return True


def _width(v: Any) -> int:
    if isinstance(v, list):
        return 2 + sum(_width(x) + 2 for x in v)
    if isinstance(v, dict):
        return 2 + sum(len(str(k)) + 2 + _width(x) + 2 for k, x in v.items())
    return len(str(v))


def _repr_list(d: yaml.SafeDumper, data: list[Any]) -> yaml.Node:
    flow = all(not isinstance(x, dict) for x in data) and _inline(data) and _width(data) <= 100
    return d.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


def _repr_dict(d: yaml.SafeDumper, data: dict[str, Any]) -> yaml.Node:
    flow = _inline(data) and _width(data) <= 100
    return d.represent_mapping("tag:yaml.org,2002:map", data, flow_style=flow)


def _repr_top(d: yaml.SafeDumper, data: _Top) -> yaml.Node:
    return d.represent_mapping("tag:yaml.org,2002:map", dict(data), flow_style=False)


_Dumper.add_representer(list, _repr_list)
_Dumper.add_representer(dict, _repr_dict)
_Dumper.add_representer(_Top, _repr_top)


def dump(raw: dict[str, Any]) -> str:
    """The part file text of a mapping, in the style of the hand-written files."""
    text: str = yaml.dump(_Top(raw), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)
    return text


def _own_aliases(raw: dict[str, Any], file_id: str) -> dict[str, str]:
    """The copy's model aliases become its own: new alias -> the source's alias (same role names)."""
    out: dict[str, str] = {}
    for slot, ref in (raw.get("models") or {}).items():
        alias = ref.get("alias") if isinstance(ref, dict) else None
        if not alias:
            continue  # a model given as a file stays as it is
        role = alias.split("@")[0].rsplit("/", 1)[-1]
        new = f"{file_id}/{role}@current"
        if out.get(new, alias) != alias:  # two source aliases with the same role: use the slot names
            new = f"{file_id}/{slot}@current"
        out[new] = alias
        ref["alias"] = new
    return out


def _from_copy(files: dict[str, PartFile], req: NewPart) -> tuple[str, dict[str, str]]:
    assert req.source is not None
    fid, _, vid = req.source.partition("/")
    src = files.get(fid)
    if src is None:
        raise KeyError(f"part '{fid}' not found")
    if src.variants and not vid:
        raise PartEditError(f"{fid}: choose one of its parts ({', '.join(src.variants)})")
    src.resolve(vid or None)  # an unknown variant fails here
    raw = split_raw(src, vid) if vid else {k: v for k, v in src.raw.items() if k != "variants"}
    raw = json.loads(json.dumps(raw))  # a plain copy (no YAML anchors shared with the source)
    for k in (*NOT_COPIED, "schema"):
        raw.pop(k, None)
    links = _own_aliases(raw, req.file_id) if req.models == "own" else {}
    when = datetime.now().strftime("%Y-%m-%d")
    head = (
        f"# 新規品番 (下書き) {when}: a copy of {req.source} made on 品番・レシピ管理 → 新規"
        f" (models: {'own aliases' if req.models == 'own' else 'shared with ' + fid}).\n"
    )
    body = dump(raw)
    return head + "schema: 1\n" + identity_text(req) + body, links


def _from_template(paths: AppPaths, req: NewPart) -> str:
    assert req.template is not None
    entry = load_templates(paths).get(req.template)
    if entry is None:
        raise KeyError(f"template '{req.template}' not found")
    body = template_body(paths, req.template).replace(PART_TOKEN, req.file_id)
    when = datetime.now().strftime("%Y-%m-%d")
    head = (
        f"# 新規品番 (下書き) {when}: from the template {req.template}"
        f" (config/part_templates/{entry.file}).\n"
        "# The values are placeholders: set the crop, the clip chain and the models, then test and publish.\n"
    )
    return head + "schema: 1\n" + identity_text(req) + body


def _fresh_history(paths: AppPaths, file_id: str) -> None:
    """An old history of a part file with the same name (removed earlier) must not be undone into this one."""
    d = history_dir(paths, file_id)
    if d.exists():
        d.rename(d.with_name(f"{file_id}.before-{datetime.now().strftime('%Y%m%d-%H%M%S')}"))


def created_dir(paths: AppPaths, file_id: str) -> Path:
    return history_dir(paths, file_id) / "created"


def create(
    paths: AppPaths, library: PartLibrary, registry: ModelRegistry, req: NewPart, reasons: Any
) -> tuple[Path, list[str]]:
    """Write the new part file (a draft). Returns it and the model aliases linked for it (``own`` copies)."""
    files = library.files()
    dest = _check_request(req, files, paths)
    if req.template is not None:
        text, links = _from_template(paths, req), {}
    else:
        text, links = _from_copy(files, req)
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise PartEditError("internal error: the new part file is not a mapping")
    recipe = PartFile(raw=raw, file_id=req.file_id, path=dest).resolve(None)
    compile_recipe(recipe, reasons)
    assert recipe.status == "draft"
    _fresh_history(paths, req.file_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".yaml.tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, dest)
    snap = created_dir(paths, req.file_id)
    snap.mkdir(parents=True, exist_ok=True)
    (snap / "created.yaml").write_bytes(text.encode("utf-8"))
    meta = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "source": req.source,
        "template": req.template,
        "models": req.models if req.source else None,
    }
    (snap / "created.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    linked = []
    for new, old in links.items():
        try:
            sha = registry.resolve_alias(old).sha256
        except KeyError:
            continue  # the source's model is not on this PC: link one on モデル管理
        registry.set_alias(new, sha, note=f"新規品番 {req.file_id}: the model of {old}")
        linked.append(new)
    log.info("new part %s (draft) written to %s; models linked: %s", req.file_id, dest, linked or "none")
    return dest, linked


# ------------------------------------------------------------------------------------------------
# The draft's checklist, test, 公開, removal
# ------------------------------------------------------------------------------------------------
def is_draft(pf: PartFile) -> bool:
    return pf.raw.get("status") == "draft"


def _safe(recipe_id: str) -> str:
    """The name データ収集 gives a part's images (acquisition.py)."""
    return re.sub(r"[^0-9A-Za-z_.-]+", "-", recipe_id).strip("-")


def dataset_images(root: Path, recipe_ids: list[str]) -> list[dict[str, Any]]:
    """Part images saved by データ収集 for these parts under ``root`` (any sub-folder), newest first:
    path, recipe id, expected verdict (file name starts with OK / NG; else None)."""
    want = {_safe(r): r for r in recipe_ids}
    out: list[dict[str, Any]] = []
    if not root.is_dir():
        return out
    seen = 0
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            seen += 1
            if seen > MAX_SCAN:
                break
            stem, ext = os.path.splitext(name)
            m = CAPTURE.match(stem) if ext.lower() in IMAGE_EXT else None
            if m is None or m["suffix"] not in want:
                continue
            p = Path(dirpath) / name
            head = m["prefix"].upper()
            expected = "OK" if head.startswith("OK") else "NG" if head.startswith("NG") else None
            rid = want[m["suffix"]]
            out.append({"path": p, "recipe_id": rid, "expected": expected, "mtime": p.stat().st_mtime})
        if seen > MAX_SCAN:
            break
    out.sort(key=lambda d: d["mtime"], reverse=True)
    return out


def _snapshot(paths: AppPaths, file_id: str) -> tuple[Recipe | None, dict[str, Any] | None]:
    d = created_dir(paths, file_id)
    try:
        raw = yaml.safe_load((d / "created.yaml").read_text(encoding="utf-8"))
        recipe = PartFile(raw=raw, file_id=file_id).resolve(None)
    except Exception:
        recipe = None
    try:
        meta = json.loads((d / "created.json").read_text(encoding="utf-8"))
    except Exception:
        meta = None
    return recipe, meta


def _test_file(paths: AppPaths, file_id: str) -> Path:
    return created_dir(paths, file_id) / "test.json"


def checklist(insp: Inspector, file_id: str, dataset_root: Path) -> dict[str, Any]:
    """What is set and what is still as created; ``blockers`` stop 公開 (models not ready, part not valid)."""
    paths = insp.paths
    pf = insp.library.files().get(file_id)
    if pf is None:
        raise KeyError(f"part '{file_id}' not found")
    rids = pf.recipe_ids()
    items: list[dict[str, Any]] = []
    blockers: list[str] = []

    recipes: dict[str, Recipe] = {}
    bad = []
    for rid in rids:
        try:
            recipes[rid] = insp.library.recipe(rid)
            compile_recipe(recipes[rid], insp.library.reasons)
        except Exception as exc:
            bad.append(f"{rid}: {exc}")
    numbers = ", ".join(sorted({r.part_number for r in recipes.values()}))
    items.append({"key": "identity", "status": "todo" if bad else "ok", "detail": "; ".join(bad) or numbers})
    if bad:
        blockers.append("invalid")

    found = dataset_images(dataset_root, rids)
    n_ok = sum(1 for f in found if f["expected"] == "OK")
    n_ng = sum(1 for f in found if f["expected"] == "NG")
    images = {"folder": str(dataset_root), "ok": n_ok, "ng": n_ng, "other": len(found) - n_ok - n_ng}
    items.append({"key": "images", "status": "ok" if n_ok + n_ng else "warn", "detail": None})

    snap, meta = _snapshot(paths, file_id)

    def changed(get: Any) -> str:
        if snap is None:
            return "info"  # made by hand / imported: nothing to compare with
        return "ok" if any(get(r) != get(snap) for r in recipes.values()) else "warn"

    items.append({"key": "crop", "status": changed(lambda r: r.image.model_dump()), "detail": None})
    items.append({"key": "scale", "status": changed(lambda r: r.mm_per_px), "detail": None})
    items.append({"key": "clips", "status": changed(lambda r: r.spec), "detail": None})

    problems: list[str] = []
    cache: dict[str, Any] = {}
    for rid in recipes:
        try:
            reports, checks = part_model_report(insp.registry, insp.compiled(rid), cache)
        except Exception as exc:
            problems.append(f"{rid}: {exc}")
            continue
        for r in reports:
            if r.status != "ok":
                problems.append(f"{r.name}: {r.problem or r.status}")
        asked: dict[str, list[str]] = {}  # model -> the classes the part asks for that it does not have
        for c in checks:
            if c.status == "unknown_class":  # (a model that is not there is already in the list)
                asked.setdefault(c.model or "?", []).append(str(c.key))
        have = {r.name: ", ".join((r.info or {}).get("names", {}).values()) for r in reports}
        for m, keys in asked.items():
            want = ", ".join(dict.fromkeys(keys))
            problems.append(f"{rid}: model '{m}' has no class {want} (it has: {have.get(m) or '-'})")
    problems = list(dict.fromkeys(problems))
    detail = "; ".join(problems) or None
    items.append({"key": "models", "status": "todo" if problems else "ok", "detail": detail})
    if problems:
        blockers.append("models")

    test = None
    tf = _test_file(paths, file_id)
    if tf.is_file():
        try:
            test = json.loads(tf.read_text(encoding="utf-8"))
        except Exception:
            test = None
    if test is None:
        t_status = "warn"
    else:
        t_status = "ok" if test["total"] and test["passed"] == test["total"] else "warn"
        if test.get("stamp") != _stamp(pf):  # the part changed since the test
            t_status = "warn"
            test["stale"] = True
    items.append({"key": "test", "status": t_status, "detail": None})

    return {
        "file_id": file_id,
        "draft": is_draft(pf),
        "created": meta,
        "items": items,
        "images": images,
        "test": test,
        "publishable": not blockers,
        "blockers": blockers,
    }


def _stamp(pf: PartFile) -> float:
    return pf.path.stat().st_mtime if pf.path and pf.path.is_file() else 0.0


def run_test(insp: Inspector, file_id: str, dataset_root: Path, limit: int = MAX_TEST) -> dict[str, Any]:
    """Run every part of the file on its collected images (newest first, up to ``limit``): an ``OK_`` image
    must give OK, an ``NG_`` image NG (any reason). Nothing is stored in the results, no PLC output.
    The result is kept for the checklist."""
    pf = insp.library.files().get(file_id)
    if pf is None:
        raise KeyError(f"part '{file_id}' not found")
    found = [f for f in dataset_images(dataset_root, pf.recipe_ids()) if f["expected"]][:limit]
    if not found:
        raise PartEditError(
            f"no OK_ / NG_ images of this part under {dataset_root}"
            " (データ収集: part region, file name prefix OK_ / NG_)"
        )
    rows = []
    t0 = time.monotonic()
    for f in found:
        row: dict[str, Any] = {"file": f["path"].name, "recipe_id": f["recipe_id"], "expected": f["expected"]}
        img = imread(f["path"])
        if img is None:
            row.update(status=None, reason=None, error="cannot read the image", passed=False)
        else:
            try:
                recipe = insp.localize(insp.library.recipe(f["recipe_id"]), f["recipe_id"])
                _, res = insp.trial(recipe, img)
                got = "OK" if res.status == "OK" else "NG"  # RECHECK counts as not OK
                row.update(status=res.status, reason=res.reason, error=None, passed=got == f["expected"])
            except Exception as exc:
                row.update(status=None, reason=None, error=f"{type(exc).__name__}: {exc}", passed=False)
        rows.append(row)
    out = {
        "at": datetime.now().isoformat(timespec="seconds"),
        "stamp": _stamp(pf),
        "total": len(rows),
        "passed": sum(1 for r in rows if r["passed"]),
        "seconds": round(time.monotonic() - t0, 1),
        "rows": rows,
    }
    tf = _test_file(insp.paths, file_id)
    tf.parent.mkdir(parents=True, exist_ok=True)
    tf.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("draft %s tested on %d image(s): %d as expected", file_id, out["total"], out["passed"])
    return out


def publish(insp: Inspector, pf: PartFile, dataset_root: Path) -> Path | None:
    """公開: the draft status goes (backup: 元に戻す makes it a draft again). Refused while a blocker is
    open."""
    if not is_draft(pf):
        raise PartEditError(f"{pf.file_id} is not a draft")
    check = checklist(insp, pf.file_id, dataset_root)
    if check["blockers"]:
        raise PartEditError(f"{pf.file_id} cannot be published yet: {', '.join(check['blockers'])} not ready")
    variant = pf.variants[0] if pf.variants else None
    return set_values(pf, variant, {("status",): None}, insp.library.reasons, insp.paths)


def remove_draft(paths: AppPaths, pf: PartFile) -> Path:
    """下書きを削除: the draft file and its pictures go to ``part_history/<file>/deleted/`` (put back by
    hand)."""
    if pf.path is None or not is_draft(pf):
        raise PartEditError(f"{pf.file_id}: only a draft can be removed here")
    d = history_dir(paths, pf.file_id) / "deleted"
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = d / f"{stamp}-{pf.path.name}"
    head = f"{pf.file_id}."
    for p in pf.path.parent.iterdir():  # its pictures: <file>.jpg, <file>.<variant>.jpg
        mine = p.stem == pf.file_id or p.name.startswith(head)
        if p.is_file() and p != pf.path and mine and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            shutil.move(str(p), d / f"{stamp}-{p.name}")
    os.replace(pf.path, dest)
    return dest
