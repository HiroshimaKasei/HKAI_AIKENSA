"""画像を書き出す: the saved pictures of a part's inspections as one .zip (検査 and データ収集)."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import ImageExportOut
from aikensa.results.export import ExportPlan, Kind, plan_export, safe_name, stream_zip
from aikensa.results.store import Status

router = APIRouter(tags=["image-export"])
_DAY = r"^\d{4}-\d{2}-\d{2}$"


class _Export:
    """What to export; the defaults are the dialog's: OK and NG, raw pictures only."""

    def __init__(
        self,
        recipe_id: str = Query(max_length=200, description="Part (recipe id)"),
        variants: bool = Query(False, description="Also the other variants of the same part file"),
        day_from: str | None = Query(None, pattern=_DAY, description="First day (YYYY-MM-DD), inclusive"),
        day_to: str | None = Query(None, pattern=_DAY, description="Last day (YYYY-MM-DD), inclusive"),
        ok: bool = Query(True, description="OK inspections"),
        ng: bool = Query(True, description="NG inspections"),
        recheck: bool = Query(False, description="RECHECK (要確認) inspections"),
        raw: bool = Query(True, description="Raw pictures (nama)"),
        result: bool = Query(False, description="Result pictures with the drawing (kekka)"),
        state: AppState = Depends(get_state),
    ) -> None:
        self.state = state
        self.recipe_id, self.variants = recipe_id, variants
        self.day_from, self.day_to = day_from, day_to
        choices: list[tuple[Status, bool]] = [("OK", ok), ("NG", ng), ("RECHECK", recheck)]
        self.verdicts: list[Status] = [v for v, on in choices if on]
        pictures: list[tuple[Kind, bool]] = [("nama", raw), ("kekka", result)]
        self.kinds: list[Kind] = [k for k, on in pictures if on]
        if not self.verdicts or not self.kinds:
            raise HTTPException(422, "choose at least one verdict and one kind of picture")

    def recipes(self) -> list[str]:
        """The part (one that was deleted counts as long as it has results), with its variants if asked."""
        rt = self.state.runtime
        known = [i.id for i in rt.inspector.library.infos()]
        if self.recipe_id not in known and not rt.results.count(recipe_id=self.recipe_id):
            raise HTTPException(404, f"unknown part: {self.recipe_id}")
        file = self.recipe_id.partition("/")[0]
        others = [i for i in known if self.variants and i.partition("/")[0] == file]
        return sorted({self.recipe_id, *others})

    def plan(self) -> tuple[list[str], ExportPlan]:
        rt = self.state.runtime
        recipes = self.recipes()
        return recipes, plan_export(
            rt.results, rt.images_root, recipes,
            verdicts=self.verdicts, kinds=self.kinds, day_from=self.day_from, day_to=self.day_to,
        )  # fmt: skip

    def file_name(self) -> str:
        part = self.recipe_id.partition("/")[0] if self.variants else self.recipe_id
        if self.day_from and self.day_from == self.day_to:
            days = self.day_from
        else:
            days = "_".join(d for d in (self.day_from, self.day_to) if d) or "all"
        station = self.state.runtime.config.id
        return safe_name(f"aikensa_{station}_{part}_{days.replace('-', '')}.zip")


@router.get("/api/image-export", response_model=ImageExportOut)
async def image_export_contents(e: _Export = Depends()) -> ImageExportOut:
    """What the .zip would contain: shown before the download (nothing is read from the pictures)."""
    recipes, plan = await run_in_threadpool(e.plan)
    return ImageExportOut(
        recipes=recipes,
        inspections=plan.inspections,
        pictures=len(plan.pictures),
        bytes=plan.bytes,
        missing=plan.missing,
        by_verdict=plan.by_verdict,
        file_name=e.file_name(),
    )


@router.get("/api/image-export.zip", response_class=StreamingResponse)
async def image_export(
    e: _Export = Depends(), lang: str = Query("ja", pattern="^(ja|en|id)$")
) -> StreamingResponse:
    """The pictures and ``results.csv`` as one .zip, made while it is sent. It waits while an inspection
    runs."""
    _, plan = await run_in_threadpool(e.plan)
    if not plan.pictures:
        raise HTTPException(404, "no saved picture matches")
    rt = e.state.runtime
    name = e.file_name()
    ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
    return StreamingResponse(
        stream_zip(
            plan.pictures, rt.images_root, rt.results,
            busy=lambda: rt.gpu.busy, reasons=rt.inspector.library.reasons, lang=lang,
        ),
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "no-store",
        },
    )  # fmt: skip
