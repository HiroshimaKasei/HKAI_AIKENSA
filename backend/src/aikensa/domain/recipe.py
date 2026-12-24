"""Part files (recipes): ``data/parts/<CUSTOMER>/<VEHICLE>/<PART>.yaml`` (this PC; filled from part packages).

A part file describes one product (or a family of variants, e.g. RH / LH): how its image is cut from the
merged canvas, the models it uses, its spec tables, an ordered **pipeline** of steps and the ordered
**verdict** rules. Step parameters are validated by the step registry (``aikensa.engine.registry``) when the
recipe is compiled, so this module only checks the structure.

```yaml
schema: 1
part_number: 82833W090PKENGEN
name: { ja: ..., en: ... }
side: LH                               # optional: LH / RH (colour + LH-RH pairs on the part selection screen)
thumbnail: 82833W090PKENGEN.jpg        # optional picture on the part selection screen (next to this file)
image: { rect: [x, y, w, h] }          # or warp: 3x3 canvas->part matrix + size: [w, h]
mm_per_px: 0.1598
models:
  clip: { alias: 828XXW0X0P/clip@current, task: detect }
spec:
  pitch: [85, 87, 98]
  tolerance: [2.0, 1.8, 1.8]
pipeline:
  - { id: clips, step: detect_sahi, model: clip, slice: [1920, 1920], overlap: [0, 0.2], conf: 0.5 }
verdict:
  - { when: "empty(clips)", reason: PART_NOT_FOUND, msg: { ja: 製品認識不良, en: Part not found } }
variants:
  080P:
    part_number: 82832W080PKENGEN
    spec: { pitch: [...] }
    steps: { katabu: { mark_point: right_edge } }
```
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

STEP_ID = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
REASON = re.compile(r"^[A-Z][A-Z0-9_]{0,47}$")
_RESERVED_KEYS = {"id", "step", "enabled", "label", "note"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LocalizedText(_Strict):
    ja: str
    en: str | None = None
    id: str | None = Field(None, description="Indonesian (None: English, then Japanese)")

    def get(self, lang: str) -> str:
        if lang == "id":
            return self.id or self.en or self.ja
        return (self.en if lang == "en" else None) or self.ja


class ModelRef(_Strict):
    """A model the recipe uses: ``alias`` (model registry) or ``file`` (a path under data/models)."""

    alias: str | None = None
    file: str | None = None
    task: Literal["detect", "pose", "segment", "classify", "sam"] = Field(
        description="sam = Segment Anything (SAM 2 tiny / base …): outlines what a box points at "
        "(step sam_refine)"
    )
    swap_rb: bool = Field(
        False,
        description="Feed the model R/B-swapped images. Only for legacy checkpoints that were used (and "
        "trained) that way; new models get correct BGR input.",
    )

    @model_validator(mode="after")
    def _one_source(self) -> ModelRef:
        if (self.alias is None) == (self.file is None):
            raise ValueError("give exactly one of alias / file")
        return self


class ImageSource(_Strict):
    """How the part image is made from the merged canvas of a calibration profile."""

    calibration_profile: Literal["default"] = Field(
        "default",
        description="Always the one merged canvas (the default homography) since 2026-12-14; a part at "
        "another distance to the cameras gets its own offset (手動補正, 品番毎). An older value (legacy "
        "'high') is read as 'default'.",
    )
    rect: tuple[int, int, int, int] | None = Field(None, description="Canvas crop [x, y, w, h]")
    warp: list[list[float]] | None = Field(None, description="3x3 canvas -> part image (legacy planarize)")
    size: tuple[int, int] | None = Field(None, description="Part image size [w, h] for warp")
    rotation: float = Field(
        0.0,
        ge=-45,
        le=45,
        description="Degrees (+ = clockwise on screen) the crop frame is turned around its centre: a "
        "template board that is not perfectly level. Size and mm per px stay.",
    )

    @field_validator("calibration_profile", mode="before")
    @classmethod
    def _one_canvas(cls, v: Any) -> str:
        return "default"  # part files from before 2026-12-14 may name 'high': every part uses one canvas

    @model_validator(mode="after")
    def _one_mode(self) -> ImageSource:
        if (self.rect is None) == (self.warp is None):
            raise ValueError("give exactly one of rect / warp")
        if self.warp is not None and (
            self.size is None or len(self.warp) != 3 or any(len(r) != 3 for r in self.warp)
        ):
            raise ValueError("warp needs a 3x3 matrix and size [w, h]")
        if self.rect is not None and (self.rect[2] <= 0 or self.rect[3] <= 0):
            raise ValueError("rect width / height must be > 0")
        return self


class StepConfig(BaseModel):
    """One pipeline entry. Everything except id / step / enabled / label is a step parameter."""

    model_config = ConfigDict(extra="allow")

    id: str
    step: str
    enabled: bool = True
    label: LocalizedText | None = None
    note: str | None = Field(None, max_length=500, description="備考: the engineer's note on this step")

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not STEP_ID.match(v):
            raise ValueError(f"step id '{v}': lower-case letters, digits and _ (start with a letter)")
        return v

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


class VerdictRule(_Strict):
    """``when`` is evaluated in order; the first rule that matches decides the result."""

    when: str = Field(description="e.g. 'missing(l_end) or missing(r_end)', 'fail(pitch_ok)', 'ng(hanire)'")
    reason: str = Field(description="Code from config/reasons.yaml (the operator text comes from there)")
    msg: LocalizedText | None = Field(None, description="Only without a reason catalogue (tests)")
    status: Literal["NG", "RECHECK"] = "NG"

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str) -> str:
        if not REASON.match(v):
            raise ValueError(f"reason code '{v}': upper-case letters, digits and _")
        return v


class AnnotateConfig(_Strict):
    """Size knobs only: colours and styles are the same for every part (engine/annotate_style.py)."""

    scale: float = Field(1.0, ge=0.5, le=3, description="Lines and labels (1 = standard for the image size)")
    labels: bool = Field(True, description="Show the pitch values on the image")
    result_scale: float = Field(0.5, gt=0, le=1, description="Size of the saved annotated image")


class LegacyInfo(_Strict):
    """Where this recipe came from (for parity checks against legacy results)."""

    app: str | None = None
    module: str | None = None
    widget: int | None = None
    result_dir: str | None = Field(
        None,
        description="Legacy partName / result folder, e.g. 82833W090PKENGEN (a variant with a part number of "
        "its own and no name here: its part number)",
    )
    reasons: dict[str, str] = Field({}, description="Legacy NG reason text -> reason code (parity reports)")
    notes: list[str] = []


THUMBNAIL_FILE = re.compile(r"^[^/\:*?\"<>|]{1,120}\.(jpg|jpeg|png|webp)$", re.IGNORECASE)
SOUND_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.(wav|mp3|ogg)$")


def _sound_name(v: str | None) -> str | None:
    if v is not None and not SOUND_FILE.match(v):
        raise ValueError(f"sound '{v}': a file name in config/sounds/ (.wav / .mp3 / .ogg, no folders)")
    return v


class CountPrompt(_Strict):
    """A prompt every ``every`` OK parts of the current lot (see ``aikensa.domain.sounds.due_prompt``)."""

    every: int = Field(
        ge=0, le=100_000, description="Every N OK parts (lot OK counter); 0 = off (text and sound kept)"
    )
    sound: str | None = Field(None, description="File in config/sounds/ (None = default in sounds.yaml)")
    text: LocalizedText | None = Field(None, description="Operator message (None = the UI's default text)")
    reset_count: bool = Field(False, description="Reset the lot OK counter to 0 after this prompt")

    @field_validator("sound")
    @classmethod
    def _sound(cls, v: str | None) -> str | None:
        return _sound_name(v)

    @property
    def on(self) -> bool:
        return self.every > 0


def prompt_every(p: CountPrompt | None) -> int | None:
    """The interval of a prompt; None = no prompt (missing or ``every: 0``)."""
    return p.every if p is not None and p.on else None


class SoundSettings(_Strict):
    """Per-part OK / NG sounds (None = default in config/sounds/sounds.yaml)."""

    ok: str | None = None
    ng: str | None = None

    @field_validator("ok", "ng")
    @classmethod
    def _sound(cls, v: str | None) -> str | None:
        return _sound_name(v)


class PartTimerConfig(_Strict):
    """Timer per part on the 検査 page (``aikensa.runtime.part_timer``): a bar that counts down to 0 and
    then below. Display only: it never changes a verdict."""

    enabled: bool = Field(False, description="Show the timer on the 検査 page (the seconds stay when off)")
    seconds: float = Field(60, ge=1, le=3600, description="Time for one part, from one result to the next")


class OperatorConfig(_Strict):
    """Operator prompts and sounds. Pack wins when both prompts are due on the same part (legacy)."""

    bundle: CountPrompt | None = Field(None, description="拘束 / 束ねる: bundle the parts")
    pack: CountPrompt | None = Field(None, description="梱包: put the parts into the box")
    result_hold_s: float | None = Field(
        None,
        ge=0,
        le=600,
        description="検査 page: seconds the result stays on screen before the live view comes back "
        "(0 = until switched); None = this PC's default (Settings)",
    )
    timer: PartTimerConfig | None = Field(None, description="Timer per part on the 検査 page; None = off")
    sounds: SoundSettings = SoundSettings()


class Recipe(_Strict):
    """A resolved recipe (one variant). ``id`` is ``<file id>`` or ``<file id>/<variant>``."""

    schema_: Literal[1] = Field(1, alias="schema")
    id: str = ""
    part_number: str
    name: LocalizedText
    customer: str | None = None
    vehicle: str | None = None
    kind: Literal["part", "daily_check"] = Field(
        "part",
        description="part = a product (品番選択); daily_check = a 日常点検 gauge position "
        "(日常点検 page only; the variants are the positions, measured in their order)",
    )
    status: Literal["draft", "released"] = Field(
        "released",
        description="draft = a new part being set up (品番・レシピ管理 → 新規): not on 品番選択, cannot be "
        "inspected, writes no results; 公開 (publish) removes it. File-level: written in the base only.",
    )
    side: Literal["LH", "RH"] | None = Field(
        None,
        description="Left / right part. The part selection screen colours it and shows an LH and an RH "
        "variant of the same file side by side. Without it a variant named ...LH / ...RH counts.",
    )
    thumbnail: str | None = Field(
        None,
        description="Picture on the part selection screen: a file name next to the part file (.jpg / .png / "
        ".webp). Without it the file <part file>.<variant>.jpg or <part file>.jpg next to it is used, if any "
        "(that is where a picture uploaded on the 品番・レシピ管理 page goes).",
    )
    image: ImageSource
    mm_per_px: float = Field(
        gt=0,
        le=10,
        description="Real length of one part-image pixel. Differs a little per part: a part that lies closer "
        "to the cameras looks bigger (fewer mm per pixel). Can be adjusted per PC on 品番・レシピ管理.",
    )
    models: dict[str, ModelRef] = {}
    spec: dict[str, list[Any]] = {}
    pipeline: list[StepConfig] = Field(min_length=1)
    verdict: list[VerdictRule] = []
    annotate: AnnotateConfig = AnnotateConfig()
    operator: OperatorConfig = OperatorConfig()
    legacy: LegacyInfo | None = None

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @field_validator("thumbnail")
    @classmethod
    def _thumbnail(cls, v: str | None) -> str | None:
        if v is not None and not THUMBNAIL_FILE.match(v):
            raise ValueError(f"thumbnail '{v}': a picture file name next to the part file (.jpg/.png/.webp)")
        return v

    @field_validator("pipeline")
    @classmethod
    def _unique_ids(cls, steps: list[StepConfig]) -> list[StepConfig]:
        ids = [s.id for s in steps]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate step ids: {dupes}")
        return steps


class PartFile(_Strict):
    """A part file as stored: a base recipe plus optional variants (deep-merged overrides)."""

    raw: dict[str, Any]
    file_id: str
    path: Path | None = None
    builtin: bool = (
        False  # comes with the program (config/builtin_parts): never edited, PC values in settings
    )

    @property
    def variants(self) -> list[str]:
        return list((self.raw.get("variants") or {}).keys())

    def recipe_ids(self) -> list[str]:
        return [f"{self.file_id}/{v}" for v in self.variants] if self.variants else [self.file_id]

    def resolve(self, variant: str | None = None) -> Recipe:
        base = {k: v for k, v in self.raw.items() if k != "variants"}
        variants = self.raw.get("variants") or {}
        rid = self.file_id
        if variants:
            if variant is None:
                raise KeyError(f"{self.file_id}: choose a variant ({', '.join(variants)})")
            if variant not in variants:
                raise KeyError(f"{self.file_id}: unknown variant '{variant}'")
            base = apply_variant(base, variants[variant] or {})
            rid = f"{self.file_id}/{variant}"
        elif variant is not None:
            raise KeyError(f"{self.file_id} has no variants")
        return Recipe.model_validate({**base, "id": rid})


def deep_merge(base: Any, over: Any) -> Any:
    """Dicts merge recursively; anything else (lists included) is replaced."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = deep_merge(base[k], v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(over)


def apply_variant(base: dict[str, Any], variant: dict[str, Any]) -> dict[str, Any]:
    """Merge a variant. ``steps: {<step id>: {param: value}}`` patches single pipeline steps."""
    variant = dict(variant)
    patches = variant.pop("steps", None) or {}
    out = deep_merge(base, variant)
    if patches:
        pipeline = [dict(s) for s in out.get("pipeline") or []]
        known = {s.get("id") for s in pipeline}
        unknown = sorted(set(patches) - known)
        if unknown:
            raise ValueError(f"variant patches unknown steps: {unknown}")
        out["pipeline"] = [deep_merge(s, patches[s["id"]]) if s.get("id") in patches else s for s in pipeline]
    # another part number never reports under the file's name: its MySQL rows would mix with the other part's
    number, of_file = out.get("part_number"), base.get("legacy") or {}
    own_name = (variant.get("legacy") or {}).get("result_dir")
    if of_file.get("result_dir") and not own_name and number != base.get("part_number"):
        out["legacy"] = {**(out.get("legacy") or {}), "result_dir": str(number)}
    return out


def load_part_file(path: Path, file_id: str | None = None) -> PartFile:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: a part file must be a mapping")
    return PartFile(raw=raw, file_id=file_id or path.stem, path=path)
