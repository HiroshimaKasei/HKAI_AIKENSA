"""DIO functions: what every PLC input does and what every output tells (設定 → PLC入力).

Kept in the ``io`` section (``functions:``) of the station file or of this PC's ``dio.yaml``. Without it the
station works as before: one inspect button (``trigger``) and the bits of ``outputs``.
Design and the meaning of each function: docs/UNIVERSAL_PLAN.md §4.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aikensa.domain.layout import MAX_POSITIONS

InputFunction = Literal[
    "inspect",  # start an inspection (データ収集 page open: take a picture)
    "inspect_enable",  # level: inspections only while it is on (part clamped, door closed)
    "ok_plus",  # counters of the lot and the day
    "ok_minus",
    "ng_plus",
    "ng_minus",
    "ng_to_ok",  # a person judged the part again: one NG less, one OK more
    "ok_to_ng",
    "lot_reset",  # lot counter to 0; must be held
    "prompt_confirm",  # 確認 on the 拘束 / 梱包 prompt
    "part_select",  # this input = this part
    "part_bit",  # one bit of the part number code
    "part_set",  # take over the code of the part bits
    "part_next",  # next / previous part of the code table
    "part_prev",
    "capture",  # save a picture (データ収集) for training
    "result_ack",  # the PLC has read the result: result outputs off
    "position_present",  # level: a part lies at this position of the inspection layout (sensor)
]
OutputFunction = Literal[
    "ok",
    "ng",  # everything that is not OK (RECHECK too)
    "recheck",
    "done",  # a result is there (OK, NG or RECHECK)
    "error",  # the inspection failed: no result
    "busy",
    "ready",  # an inspection would start now
    "prompt",  # a 拘束 / 梱包 prompt waits
    "part_bit",  # code of the selected part, to compare with the one asked for
    "refused",  # an input could not be carried out
    "heartbeat",  # changes every heartbeat_s: AIKENSA is alive
    "fault",  # a camera does not run
    "position_ok",  # result of one position of the inspection layout, until its part is taken away
    "position_ng",  # everything that is not OK
    "position_wait",  # a part lies there (sensor) and has no result yet
    "position_signal",  # one lamp for both: blinks while the part waits, on when it is not OK
]
RESULT_OUTPUTS = ("ok", "ng", "recheck", "done", "error")
PULSE_OUTPUTS = (*RESULT_OUTPUTS, "refused")
POSITION_OUTPUTS = ("position_ok", "position_ng", "position_wait", "position_signal")
COUNT_INPUTS = ("ok_plus", "ok_minus", "ng_plus", "ng_minus", "ng_to_ok", "ok_to_ng", "lot_reset")
BLINK_S = 0.5
MIN_HOLD_RESET_MS = 500
REFUSED_MS = 500


Position = Annotated[int, Field(ge=1, le=MAX_POSITIONS)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DioInput(_Strict):
    bit: int = Field(ge=0, le=31)
    function: InputFunction
    hold_ms: int = Field(0, ge=0, le=10000, description="Must stay on this long before it counts")
    part: str | None = Field(
        None,
        description="part_select: the part (recipe id) or layout:<id>. Counters: the part they belong to; "
        "needed only while a layout with several parts is inspected",
    )
    index: int | None = Field(None, ge=0, le=9, description="part_bit: 0 = value 1, 1 = 2, 2 = 4 ...")
    position: Position | None = Field(None, description="position_present: 1 = P1 of the layout")

    @model_validator(mode="after")
    def _args(self) -> DioInput:
        if self.function == "part_select" and not self.part:
            raise ValueError(f"input {self.bit}: choose the part it selects")
        if self.function == "position_present" and self.position is None:
            raise ValueError(f"input {self.bit}: which position of the layout?")
        if self.function == "part_bit" and self.index is None:
            raise ValueError(f"input {self.bit}: which bit of the part code?")
        if self.function == "lot_reset" and self.hold_ms < MIN_HOLD_RESET_MS:
            raise ValueError(f"input {self.bit}: the lot reset must be held at least {MIN_HOLD_RESET_MS} ms")
        return self


class DioOutput(_Strict):
    bit: int = Field(ge=0, le=31)
    function: OutputFunction
    pulse_ms: int | None = Field(
        None, ge=50, le=10000, description="Results: on for this long; None = until the next inspection"
    )
    index: int | None = Field(None, ge=0, le=9, description="part_bit: 0 = value 1, 1 = 2, 2 = 4 ...")
    position: Position | None = Field(None, description="position_*: 1 = P1 of the layout")

    @model_validator(mode="after")
    def _args(self) -> DioOutput:
        if self.function in POSITION_OUTPUTS and self.position is None:
            raise ValueError(f"output {self.bit}: which position of the layout?")
        if self.function == "part_bit" and self.index is None:
            raise ValueError(f"output {self.bit}: which bit of the part code?")
        if self.pulse_ms is not None and self.function not in PULSE_OUTPUTS:
            raise ValueError(f"output {self.bit}: '{self.function}' cannot be a pulse")
        return self


class PartCode(_Strict):
    code: int = Field(ge=1, le=1023, description="0 = no code (all bits off)")
    part: str = Field(min_length=1, description="Recipe id, or layout:<id>")


class DioFunctions(_Strict):
    inputs: list[DioInput] = []
    outputs: list[DioOutput] = []
    part_codes: list[PartCode] = Field([], description="Part number code of the PLC -> part")
    heartbeat_s: float = Field(1.0, ge=0.2, le=60)

    @model_validator(mode="after")
    def _check(self) -> DioFunctions:
        for what, rows in (("input", self.inputs), ("output", self.outputs)):
            bits = [r.bit for r in rows]
            twice = sorted({b for b in bits if bits.count(b) > 1})
            if twice:
                raise ValueError(f"{what} {twice[0]} has two functions")
            idx = [r.index for r in rows if r.function == "part_bit"]
            if len(set(idx)) != len(idx):
                raise ValueError(f"two {what}s are the same bit of the part code")
        sensors = [r.position for r in self.inputs if r.function == "position_present"]
        if len(set(sensors)) != len(sensors):
            raise ValueError("two inputs are the part sensor of the same position")
        codes = [c.code for c in self.part_codes]
        if len(set(codes)) != len(codes):
            raise ValueError("two parts have the same code")
        used = {r.function for r in self.inputs}
        if ("part_bit" in used) != ("part_set" in used):
            raise ValueError("choosing a part by code needs the code bits and the 'take over' input")
        if used & {"part_set", "part_next", "part_prev"} and not self.part_codes:
            raise ValueError("the table of part codes is empty")
        if "part_set" in used:
            most = sum(1 << r.index for r in self.inputs if r.function == "part_bit" and r.index is not None)
            unreachable = [c for c in codes if c & ~most]
            if unreachable:
                raise ValueError(f"part code {unreachable[0]} needs more code bits")
        return self

    def input_bit(self, function: InputFunction) -> int | None:
        return next((r.bit for r in self.inputs if r.function == function), None)
