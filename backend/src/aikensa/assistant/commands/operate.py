"""O commands: what a worker does on the screen. Each returns a :class:`Plan`: the sentence of the
はい / いいえ card and the function that does it, which is the one behind the screen's own button."""

from __future__ import annotations

import time
from typing import Any, Literal
from urllib.parse import urlencode

from pydantic import Field

from aikensa.api.routes.daily_check import daily_check
from aikensa.assistant.commands.common import (
    find_part,
    infos,
    labels,
    need_counted_part,
    need_idle,
    need_part,
    production,
)
from aikensa.assistant.commands.read import result_view
from aikensa.assistant.core import CommandError, Ctx, Inputs, NoInputs, Plan, command
from aikensa.domain.results import OperatorEntry

WAIT_S = 30.0  # for the result of an inspection; after it the agent asks get_last_result
_ENTRY = r"^[A-Za-z0-9][A-Za-z0-9 ._/-]*$"

REFUSED = {
    "no_part": "no part is selected",
    "busy": "an inspection is running",
    "draft": "the part is a draft (下書き)",
    "no_inspector": "no employee number is entered; every result must say who inspected it",
    "interlock": "the PLC does not allow it now (its 検査許可 input is off)",
    "part_refused": "the PLC asked for a part that could not be selected: select the part again first",
    "cameras": "a camera this part needs is missing or not calibrated: an engineer looks at セットアップ",
    "layout_invalid": "the inspection layout cannot be used: an engineer corrects it in the 検査ビルダー",
    "daily_check": "the 日常点検 (daily check with the gauge) is too old or not OK: do it on 日常点検 first",
}


# -- C. select part ------------------------------------------------------------------------------
class SelectPart(Inputs):
    part: str = Field(min_length=1, description="Part id from list_parts (or the exact part number)")


@command("select", "O")
def select_part(ctx: Ctx, p: SelectPart) -> Plan:
    """Select the part to inspect (品番選択). When several parts match, ask the person which one."""
    need_idle(ctx)
    i = find_part(ctx, p.part, kind="part")
    prod = production(ctx)
    prod.check_part(i.id)  # enabled here, valid, not a draft: refused before the question is asked
    old = prod.selected
    if old == i.id:
        raise CommandError("no_change", f"{i.id} is already selected")

    def run() -> dict[str, Any]:
        # before the change: an open 日常点検 page would otherwise select its gauge position again
        ctx.state.bus.publish("assistant.select_part", part=i.id)
        prod.select_part(i.id)
        return {"selected": i.id, "before": old}

    name = labels(ctx, i)
    return Plan(
        {
            "ja": f"品番を {name['ja']} に変更します。",
            "en": f"Change the part to {name['en']}.",
            "id": f"Ganti part ke {name['id']}.",
        },
        run,
        old,
        i.id,
    )


# -- D. inspection -------------------------------------------------------------------------------
def _ready_to_inspect(ctx: Ctx) -> str:
    """The refusals of the 検査 button, before the question is asked."""
    part = need_part(ctx)
    why = production(ctx).why_not()
    if why:
        raise CommandError(why, f"not done: {REFUSED.get(why, why)}")
    return part


def _inspect(ctx: Ctx) -> dict[str, Any]:
    """Press the 検査 button and wait for the result."""
    prod = production(ctx)
    before = prod.last["id"] if prod.last else None
    t0 = time.time()
    _, accepted, why = ctx.state.runtime.trigger("assistant")
    if not accepted:
        raise CommandError(why or "refused", f"not done: {REFUSED.get(why or '', why)}")
    if not prod.wait_idle(WAIT_S):
        return {"accepted": True, "result": None, "note": "still running; ask get_last_result later"}
    last = prod.last
    if last is None or last["id"] == before:  # e.g. a camera gave no picture: the part was not inspected
        errors = [
            str(e.data.get("message"))
            for e in ctx.state.bus.recent(50)
            if e.type == "production.error" and e.ts >= t0
        ]
        if any(e.type == "production.empty" and e.ts >= t0 for e in ctx.state.bus.recent(50)):
            raise CommandError(
                "empty", "no part was found at any position of the layout: nothing was counted"
            )
        raise CommandError("failed", f"the inspection gave no result: {errors[-1] if errors else 'unknown'}")
    return {
        "accepted": True,
        "result": result_view(ctx, last),
        "counts": last["counters"],
        "prompt": last["prompt"],
    }


@command("inspection", "O")
def press_inspect(ctx: Ctx, p: NoInputs) -> Plan:
    """Press the 検査 button: one real inspection of the part on the machine (with an inspection layout: of
    every position). It is counted and stored. Returns the result."""
    part = _ready_to_inspect(ctx)
    layout = production(ctx).layout
    if layout is not None:
        n = layout.name
        name = {
            "ja": f"レイアウト「{n.ja}」",
            "en": f'the layout "{n.en or n.ja}"',
            "id": f'tata letak "{n.id or n.en or n.ja}"',
        }
    else:
        i = infos(ctx).get(part)
        name = labels(ctx, i) if i else {"ja": part, "en": part, "id": part}
    return Plan(
        {
            "ja": f"{name['ja']} を検査します（検査ボタン）。",
            "en": f"Inspect {name['en']} now (the inspect button).",
            "id": f"Periksa {name['id']} sekarang (tombol inspeksi).",
        },
        lambda: _inspect(ctx),
    )


def _entry(
    ctx: Ctx, field: Literal["inspector_id", "ppms"], names: dict[str, str], value: str | None
) -> Plan:
    need_idle(ctx)
    prod = production(ctx)

    def entries() -> dict[str, Any]:
        return prod.operator.model_dump(include={"inspector_id", "ppms"})

    old_v = entries()[field]
    new_v = getattr(OperatorEntry.model_validate({field: value}), field)
    if value and new_v is None:
        raise CommandError("bad_value", f"'{value}' is not a valid number")
    if old_v == new_v:
        raise CommandError("no_change", f"it is already {new_v or 'empty'}")

    def run() -> dict[str, Any]:
        # the other entry stays as it is now (the screen saves both together)
        prod.set_operator(OperatorEntry.model_validate({**entries(), field: new_v}))
        return {"old": old_v, "new": new_v}

    old = old_v or "—"
    if new_v is None:
        text = {
            "ja": f"{names['ja']} を空にします（今: {old}）。",
            "en": f"Clear the {names['en']} (now: {old}).",
            "id": f"Kosongkan {names['id']} (sekarang: {old}).",
        }
    else:
        text = {
            "ja": f"{names['ja']} を {new_v} に変更します（今: {old}）。",
            "en": f"Change the {names['en']} to {new_v} (now: {old}).",
            "id": f"Ubah {names['id']} menjadi {new_v} (sekarang: {old}).",
        }
    return Plan(text, run, old_v, new_v)


class EmployeeNumber(Inputs):
    value: str = Field(min_length=1, max_length=32, pattern=_ENTRY, description="社員番号, e.g. 1064")


@command("inspection", "O")
def set_employee_number(ctx: Ctx, p: EmployeeNumber) -> Plan:
    """Set the employee number (社員番号 / 検査員) stored with every result. The PPMS stays as it is."""
    names = {"ja": "社員番号", "en": "employee number", "id": "nomor karyawan"}
    return _entry(ctx, "inspector_id", names, p.value)


class Ppms(Inputs):
    value: str | None = Field(max_length=32, pattern=_ENTRY, description="PPMS number; null = empty")


@command("inspection", "O")
def set_ppms(ctx: Ctx, p: Ppms) -> Plan:
    """Set or clear the PPMS number stored with every result. The employee number stays as it is.
    Refused for a layout with several part numbers: each has its own PPMS on the inspection screen."""
    if len(production(ctx).parts()) > 1:
        raise CommandError(
            "refused",
            "not done: the selected layout inspects several part numbers, each with its own PPMS: "
            "enter it in the table on the inspection screen",
        )
    return _entry(ctx, "ppms", {"ja": "PPMS", "en": "PPMS", "id": "PPMS"}, p.value)


class AdjustCount(Inputs):
    ok: int = Field(0, ge=-1000, le=1000, description="Change of the OK count, e.g. 5 or -1")
    ng: int = Field(0, ge=-1000, le=1000, description="Change of the NG count")
    note: str | None = Field(None, max_length=120)


def _note(ctx: Ctx, note: str | None) -> str:
    return f"{note + ' ' if note else ''}(assistant: {ctx.caller.name})"


def _adjust(ctx: Ctx, ok: int, ng: int, note: str | None) -> Plan:
    prod = production(ctx)
    lot = prod.store.counters(need_counted_part(ctx)).lot
    if lot.ok + ok < 0 or lot.ng + ng < 0:
        raise CommandError("bad_value", f"not done: a count cannot go below 0 (now OK {lot.ok}, NG {lot.ng})")
    if ok == 0 and ng == 0:
        raise CommandError("no_change", f"nothing to change (now OK {lot.ok}, NG {lot.ng})")

    def run() -> dict[str, Any]:
        return {"counts": prod.adjust(ok, ng, _note(ctx, note)).to_json()}

    old = f"OK {lot.ok} / NG {lot.ng}"
    new = f"OK {lot.ok + ok} / NG {lot.ng + ng}"
    return Plan(
        {
            "ja": f"完成数を {old} から {new} に変更します。",
            "en": f"Change the finished count from {old} to {new}.",
            "id": f"Ubah jumlah selesai dari {old} menjadi {new}.",
        },
        run,
        old,
        new,
    )


@command("inspection", "O")
def adjust_finished_count(ctx: Ctx, p: AdjustCount) -> Plan:
    """Correct the finished count on the inspection screen by a difference. No inspection is added."""
    need_idle(ctx)
    return _adjust(ctx, p.ok, p.ng, p.note)


class SetCount(Inputs):
    ok: int | None = Field(None, ge=0, le=99999, description="New OK count; null = unchanged")
    ng: int | None = Field(None, ge=0, le=99999, description="New NG count; null = unchanged")
    note: str | None = Field(None, max_length=120)


@command("inspection", "O")
def set_finished_count(ctx: Ctx, p: SetCount) -> Plan:
    """Set the finished count on the inspection screen to these numbers. No inspection is added."""
    need_idle(ctx)
    lot = production(ctx).store.counters(need_counted_part(ctx)).lot
    ok = 0 if p.ok is None else p.ok - lot.ok
    ng = 0 if p.ng is None else p.ng - lot.ng
    return _adjust(ctx, ok, ng, p.note)


class ResetCount(Inputs):
    note: str | None = Field(None, max_length=120)


@command("inspection", "O")
def reset_finished_count(ctx: Ctx, p: ResetCount) -> Plan:
    """Set the finished count of the selected part back to 0. Today's count keeps counting."""
    need_idle(ctx)
    prod = production(ctx)
    lot = prod.store.counters(need_counted_part(ctx)).lot
    old = f"OK {lot.ok} / NG {lot.ng}"

    def run() -> dict[str, Any]:
        return {"counts": prod.reset_lot(_note(ctx, p.note)).to_json()}

    return Plan(
        {
            "ja": f"完成数を 0 に戻します（今: {old}）。",
            "en": f"Reset the finished count to 0 (now: {old}).",
            "id": f"Kembalikan jumlah selesai ke 0 (sekarang: {old}).",
        },
        run,
        old,
        "OK 0 / NG 0",
    )


@command("inspection", "O")
def confirm_prompt(ctx: Ctx, p: NoInputs) -> Plan:
    """Confirm the bundle (拘束) or packing (梱包) prompt that is open on the screen: the window closes and
    the part timer goes on (with a layout the next one may open). Only after the person really did it."""
    need_idle(ctx)
    prod = production(ctx)
    if not prod.prompts:
        raise CommandError("no_prompt", "not done: no bundle or packing prompt is open")
    rid, kind = prod.prompts[0]["result_id"], prod.prompts[0]["prompt"]["kind"]
    pack = kind == "pack"

    def run() -> dict[str, Any]:
        prod.prompt_done(rid)
        return {"confirmed": kind, "result_id": rid}

    return Plan(
        {
            "ja": f"{'梱包' if pack else '拘束'}を確認済みにします。",
            "en": f"Confirm the {'packing' if pack else 'bundle'} prompt as done.",
            "id": f"Konfirmasi {'pengepakan' if pack else 'pengikatan'} sudah selesai.",
        },
        run,
    )


# -- E. daily check ------------------------------------------------------------------------------
class Position(Inputs):
    position: int = Field(ge=1, le=20, description="1, 2, 3 ... as in get_daily_check")


@command("daily", "O")
def start_daily_check(ctx: Ctx, p: Position) -> Plan:
    """Open 日常点検 on the screen and select a gauge position. Then the person puts the gauge there."""
    need_idle(ctx)
    d = daily_check(ctx.state)
    if d.problem or not d.positions:
        raise CommandError("refused", f"not done: {d.problem or 'no daily check on this station'}")
    if p.position > len(d.positions):
        raise CommandError("bad_value", f"there are {len(d.positions)} positions")
    pos = d.positions[p.position - 1]
    if not pos.valid:
        raise CommandError("refused", f"not done: position {p.position} has a problem: {pos.error}")
    prod = production(ctx)
    old = prod.selected
    ids = [x.recipe_id for x in d.positions]

    def run() -> dict[str, Any]:
        prod.select_part(pos.recipe_id)
        # before: the production part, which the page selects again when it is left
        q = {"position": pos.recipe_id, **({"before": old} if old and old not in ids else {})}
        ctx.state.bus.publish("assistant.show_page", path=f"/daily-check?{urlencode(q)}")
        return {"position": p.position, "recipe_id": pos.recipe_id, "part_before": old}

    return Plan(
        {
            "ja": f"日常点検の位置 {p.position} を開きます。",
            "en": f"Open the daily check at position {p.position}.",
            "id": f"Buka pemeriksaan harian di posisi {p.position}.",
        },
        run,
        old,
        pos.recipe_id,
    )


@command("daily", "O")
def measure_gauge(ctx: Ctx, p: NoInputs) -> Plan:
    """Measure the gauge at the selected daily check position. Returns the length and OK / NG."""
    i = infos(ctx).get(need_part(ctx))
    if i is None or i.kind != "daily_check":
        raise CommandError("refused", "not done: no daily check position is selected (start_daily_check)")
    _ready_to_inspect(ctx)
    ids = [x.recipe_id for x in daily_check(ctx.state).positions]
    n = ids.index(i.id) + 1 if i.id in ids else i.id
    return Plan(
        {
            "ja": f"日常点検の位置 {n} でゲージを測定します。",
            "en": f"Measure the gauge at daily check position {n}.",
            "id": f"Ukur gauge di posisi pemeriksaan harian {n}.",
        },
        lambda: _inspect(ctx),
    )


# -- K. data acquisition -------------------------------------------------------------------------
@command("acquisition", "O")
def capture_image(ctx: Ctx, p: NoInputs) -> Plan:
    """Save one picture for training with the settings of the データ収集 page. No inspection."""
    need_idle(ctx)
    acq = ctx.state.runtime.acquisition
    folder = acq.settings().folder
    return Plan(
        {
            "ja": f"学習用の画像を 1 回撮影して保存します（フォルダー: {folder}）。",
            "en": f"Take and save one training picture (folder: {folder}).",
            "id": f"Ambil dan simpan satu gambar latihan (folder: {folder}).",
        },
        lambda: acq.capture("assistant"),
    )


# -- N. the screen -------------------------------------------------------------------------------
class Language(Inputs):
    language: Literal["ja", "en", "id"]


@command("screen", "O", confirm=False)
def set_language(ctx: Ctx, p: Language) -> Plan:
    """Change the language of the open AIKENSA screen (Japanese, English or Indonesian)."""

    def run() -> dict[str, Any]:
        ctx.state.bus.publish("assistant.language", language=p.language)
        return {"language": p.language}

    old = (ctx.service.screen or {}).get("language")
    return Plan({}, run, old, p.language)
