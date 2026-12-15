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


def infos(ctx: Ctx) -> dict[str, RecipeInfo]:
    return {i.id: i for i in ctx.state.runtime.inspector.library.infos()}


def norm(text: str) -> str:
    """For comparing what a person typed: full / half width, case and spaces do not matter."""
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def side_of(i: RecipeInfo) -> str | None:
    """LH / RH: the recipe's ``side:``, else the variant's name ("RH", "KATABU_NASHI_RH")."""
    m = re.search(r"(?:^|[_\-. ])(RH|LH)$", i.id.partition("/")[2], re.IGNORECASE)
    return i.side or (m.group(1).upper() if m else None)


def part_brief(i: RecipeInfo) -> dict[str, Any]:
    d = i.to_json()
    return {k: d.get(k) for k in ("id", "part_number", "vehicle_code", "name")} | {"side": side_of(i)}


def find_part(ctx: Ctx, text: str, *, kind: str | None = None) -> RecipeInfo:
    """The one part with this id or part number. Never guesses: several = ``ambiguous`` with the list, only
    similar ones = ``not_found`` with them."""
    want = norm(text)
    rows = [i for i in infos(ctx).values() if kind is None or i.kind == kind]
    hits = [i for i in rows if norm(i.id) == want]
    if not hits:
        hits = [i for i in rows if want in (norm(i.part_number), norm(str(i.to_json()["display_number"])))]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise CommandError(
            "ambiguous",
            f"{len(hits)} parts have the number '{text}': ask which one, then use its id",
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
