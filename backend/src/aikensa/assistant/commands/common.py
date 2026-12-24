"""What several commands share."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Literal

import cv2
import numpy as np

from aikensa.assistant.core import CommandError, Ctx
from aikensa.engine.library import RecipeInfo
from aikensa.imageio import encode_jpeg
from aikensa.runtime.production import ProductionController

Lang = Literal["ja", "en", "id"]
IMAGE_WIDTH = 1600  # pictures for an agent: enough to see clips, small enough to send


def production(ctx: Ctx) -> ProductionController:
    return ctx.state.runtime.production


def need_idle(ctx: Ctx) -> None:
    if production(ctx).state == "busy":
        raise CommandError("busy", "not done: an inspection is running; try again when it has finished")


def need_part(ctx: Ctx) -> str:
    part = production(ctx).part
    if part is None:
        raise CommandError("no_part", "not done: no part is selected")
    return part


def need_counted_part(ctx: Ctx) -> str:
    """The part whose count is on the screen; a layout with several parts has one count each."""
    part = need_part(ctx)
    if len(production(ctx).parts()) > 1:
        raise CommandError(
            "refused",
            "not done: the selected layout inspects several parts, each with its own count: "
            "change them on the inspection screen",
        )
    return part


def infos(ctx: Ctx) -> dict[str, RecipeInfo]:
    return {i.id: i for i in ctx.state.runtime.inspector.library.infos()}


def norm(text: str) -> str:
    """For comparing what a person typed: full / half width, case and spaces do not matter."""
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def file_id(i: RecipeInfo) -> str:
    """The part file's id, the same for all its variants."""
    return i.id.partition("/")[0]


def side_of(i: RecipeInfo) -> str | None:
    """LH / RH: the recipe's ``side:``, else the variant's name ("RH", "KATABU_NASHI_RH")."""
    m = re.search(r"(?:^|[_\-. ])(RH|LH)$", i.id.partition("/")[2], re.IGNORECASE)
    return i.side or (m.group(1).upper() if m else None)


def part_brief(i: RecipeInfo) -> dict[str, Any]:
    d = i.to_json()
    return {k: d.get(k) for k in ("id", "part_number", "vehicle_code", "name")} | {"side": side_of(i)}


def no_paths(ctx: Ctx, v: Any) -> Any:
    """Without the folder of AIKENSA on this PC (it holds the Windows user name): what stays is relative."""
    paths = ctx.state.runtime.paths
    roots = sorted({str(paths.data_dir), str(paths.home)}, key=len, reverse=True)
    pat = re.compile("|".join(re.escape(r).replace(r"\\", r"[\\/]") + r"[\\/]?" for r in roots), re.I)

    def walk(x: Any) -> Any:
        if isinstance(x, str):
            return pat.sub("", x)
        if isinstance(x, dict):
            return {k: walk(y) for k, y in x.items()}
        return [walk(y) for y in x] if isinstance(x, (list, tuple)) else x

    return walk(v)


MODELS_PAGE = "モデル管理 (Models) page"


def part_ok(row: dict[str, Any]) -> bool:
    """A row of ``part_status``: models ready and seen by its cameras."""
    return bool(row["ready"]) and row["camera_problem"] is None


def part_problems(row: dict[str, Any]) -> list[str]:
    """Why a part is not ready, from a row of ``part_status``; what is missing and where to put it right."""
    if not row["valid"]:
        return [f"the part file has an error: {row['error']}"]
    out = []
    none = [m["name"] for m in row["models"] if m["status"] == "not_registered"]
    if none:
        out.append(f"no AI model linked to: {', '.join(none)} (link one on the {MODELS_PAGE})")
    out += [f"AI model {m['name']}: {m['problem']}" for m in row["models"] if m["status"] == "error"]
    if row["camera_problem"]:
        out.append(f"cameras: {row['camera_problem']['text']}")
    return out + row["class_messages"]


def find_part(ctx: Ctx, text: str, *, kind: str | None = None) -> RecipeInfo:
    """The one part with this id or part number. Never guesses: several = ``ambiguous`` with the list, only
    similar ones = ``not_found`` with them. A file name (``GAUGE_100MM``) means all its variants."""
    want = norm(text)
    rows = [i for i in infos(ctx).values() if kind is None or i.kind == kind]
    hits = [i for i in rows if norm(i.id) == want]
    if not hits:
        hits = [i for i in rows if want in (norm(i.part_number), norm(str(i.to_json()["display_number"])))]
    if not hits:
        hits = [i for i in rows if norm(file_id(i)) == want]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise CommandError(
            "ambiguous",
            f"{len(hits)} parts or positions belong to '{text}': ask which one, then use its id",
            parts=[part_brief(i) for i in hits],
        )
    near = [i for i in rows if want and (want in norm(i.id) or want in norm(i.part_number))]
    raise CommandError(
        "not_found",
        f"no part has the id or number '{text}'" + (": ask which of these is meant" if near else ""),
        parts=[part_brief(i) for i in near[:12]],
    )


def labels(ctx: Ctx, i: RecipeInfo) -> dict[str, str]:
    """Part number + side per language, the way the confirmation cards name a part. When another part shows
    the same number (the same seal on two machines), the part's name is added: a person must see which one."""

    def short(x: RecipeInfo) -> str:
        name = str(x.to_json().get("display_number") or x.part_number)
        side = side_of(x)
        return f"{name} ({side})" if side else name

    me = short(i)
    if not any(x.id != i.id and short(x) == me for x in infos(ctx).values()):
        return {"ja": me, "en": me, "id": me}
    ja, en = i.name.get("ja") or i.id, i.name.get("en") or i.name.get("ja") or i.id
    return {"ja": f"{me} {ja}", "en": f"{me} {en}", "id": f"{me} {i.name.get('id') or en}"}


def labels_of(i: RecipeInfo, lang: str) -> str:
    """Number, side and name: to tell parts with the same number apart."""
    side = side_of(i)
    name = i.name.get(lang) or i.name.get("en") or i.name.get("ja") or ""
    return f"{i.part_number}{f' {side}' if side else ''} ({name})"


TOLERANCE_NOTE = (
    "allowed_plus_mm / allowed_minus_mm: the tolerance used for OK / NG; screen_plus_mm / screen_minus_mm: "
    "the tolerance shown on the screen, only where it is another one"
)


def pitch_table(spec: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Nominal values and tolerances, one row per pitch (``engine.runner.pitch_spec``)."""
    if not spec:
        return []
    spans = spec.get("spans") or []
    rows = []
    for i, label in enumerate(spec["labels"]):
        plus, minus = spec["judge_tol"][i], spec["judge_tol_minus"][i]
        row = {
            "pitch": label,
            "nominal_mm": spec["spec"][i],
            "allowed_plus_mm": plus,
            "allowed_minus_mm": minus,
        }
        if i < len(spans) and spans[i][1]:  # C1 = the leftmost clip, L / R = the ends of the part
            row["from"], row["to"] = spans[i]
        elif i < len(spans) and spans[i][0] != "TOTAL":  # not between two clips, e.g. the katabu mark
            row["measured_by_step"] = spans[i][0]
        shown = spec["tol"][i], spec["tol_minus"][i]
        if shown != (plus, minus):
            row["screen_plus_mm"], row["screen_minus_mm"] = shown
        rows.append(row)
    return rows


def find_reason(ctx: Ctx, text: str) -> str | None:
    """The code of an NG / RECHECK reason given as its code or as its text in any language."""
    cat = ctx.state.runtime.inspector.library.reasons
    want = norm(text)
    for c, d in (cat.reasons if cat else {}).items():
        if want in (norm(c), norm(d.ja), norm(d.en), norm(d.id or "")):
            return c
    return None


def need_reason(ctx: Ctx, text: str) -> str:
    code = find_reason(ctx, text)
    if code is None:
        cat = ctx.state.runtime.inspector.library.reasons
        raise CommandError("not_found", f"no NG reason '{text}'", reasons=sorted(cat.reasons) if cat else [])
    return code


def reason(ctx: Ctx, code: str | None) -> dict[str, Any] | None:
    if not code:
        return None
    cat = ctx.state.runtime.inspector.library.reasons
    return {"code": code, **(cat.text(code) if cat else {})}


def small_jpeg(data: bytes | np.ndarray) -> bytes:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if isinstance(data, bytes) else data
    if img is None:
        raise CommandError("failed", "the picture cannot be read")
    return encode_jpeg(img, 82, IMAGE_WIDTH)
