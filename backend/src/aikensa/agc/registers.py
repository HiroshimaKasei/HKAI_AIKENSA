"""The AGC PLC's holding registers: the map (config/agc/registers.yaml) and the meaning of the words.

Pure functions, no I/O: the Modbus server (:mod:`aikensa.agc.modbus`) holds the words, the controller decodes
them with :func:`decode` and encodes its answers with :func:`position_word`.

Legacy parity (AIKENSA_AGC ``thread/inspection_thread.py``):

- lot  = ASCII of 8 words (low byte first, NUL ends it) + ``back`` (5 digits) + ``front`` (5 digits);
- serial = ``back`` (5 digits) + ``front`` (5 digits);
- an all-zero lot / serial (the PLC clears them between trays) keeps the last valid one;
- part number 0 keeps the last valid part; another unknown number means "no part".
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

POSITIONS = 5  # parts on one tray (bit 0 = position 1)


class Instruction(IntEnum):
    IDLE = 0
    SET = 1
    TAPE = 2
    REINSPECT = 3
    SHUTDOWN = 5


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Span = tuple[int, int]  # (first address, number of words)


class ReadMap(_Strict):
    part_number: int
    lot_ascii: Span
    lot_front: int
    lot_back: int
    serial_front: int
    serial_back: int
    iv4_ok: int
    iv4_ng: int
    instruction: int
    # written by the PLC but unused here (shown on the I/O page)
    part_ascii: Span | None = None
    iv4_kensa_number: int | None = None
    drying_temperature: int | None = None
    drying_temperature_upper: int | None = None
    drying_temperature_lower: int | None = None
    drying_time: int | None = None
    set_partexist_in: int | None = None
    set_ok_in: int | None = None
    set_ng_in: int | None = None
    iv4_details: Span | None = None


class WriteMap(_Strict):
    serial_front: int
    serial_back: int
    set_partexist: int
    set_ok: int
    set_ng: int
    pallet_error: int
    tape_partexist: int
    tape_ok: int
    tape_ng: int
    state: int


class RegisterMap(_Strict):
    read: ReadMap
    write: WriteMap
    size: int = Field(1000, ge=200, description="holding registers served (addresses 0 .. size-1)")

    def check(self) -> RegisterMap:
        """Every address inside the bank; no address written by AIKENSA that the PLC also writes."""
        reads: set[int] = set()
        for name, v in self.read.model_dump().items():
            if v is None:
                continue
            addrs = range(v[0], v[0] + v[1]) if isinstance(v, (list, tuple)) else [v]
            for a in addrs:
                if not 0 <= a < self.size:
                    raise ValueError(f"read.{name}: address {a} outside 0..{self.size - 1}")
                reads.add(a)
        for name, a in self.write.model_dump().items():
            if not 0 <= a < self.size:
                raise ValueError(f"write.{name}: address {a} outside 0..{self.size - 1}")
            if a in reads:
                raise ValueError(f"write.{name}: address {a} is also written by the PLC")
        return self


def load_register_map(path: Path) -> RegisterMap:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return RegisterMap.model_validate(raw).check()


# -- decoding -----------------------------------------------------------------------------------------
def ascii_words(words: Sequence[int]) -> str:
    """16-bit words with two ASCII bytes each, low byte first; the first NUL ends the text.

    21321 = 0x5349 -> "IS" (legacy ``convert_lotASCII_to_chars``)."""
    out = bytearray()
    for w in words:
        w = int(w) & 0xFFFF
        for b in (w & 0xFF, (w >> 8) & 0xFF):
            if b == 0:
                return out.decode("ascii", errors="ignore")
            out.append(b)
    return out.decode("ascii", errors="ignore")


def encode_ascii(text: str, count: int) -> list[int]:
    """The reverse of :func:`ascii_words`: ``count`` words, two ASCII bytes each (low byte first),
    NUL-padded."""
    raw = text.encode("ascii")
    if len(raw) > count * 2:
        raise ValueError(f"'{text}' is longer than {count * 2} characters")
    raw = raw.ljust(count * 2, b"\0")
    return [raw[i] | (raw[i + 1] << 8) for i in range(0, count * 2, 2)]


def split_number(text: str) -> tuple[str, int, int]:
    """A lot / serial as the screens show it -> (text before the number, back 5 digits, front 5 digits);
    "ISSKG,0000033937" -> ("ISSKG,", 0, 33937). Without 10 digits at the end: (text, 0, 0)."""
    t = text.strip()
    tail = t[-10:]
    if len(tail) == 10 and tail.isdigit():
        return t[:-10], int(tail[:5]), int(tail[5:])
    return t, 0, 0


def _words(regs: Mapping[int, int], span: Span) -> list[int]:
    return [int(regs.get(a, 0)) for a in range(span[0], span[0] + span[1])]


@dataclass(frozen=True)
class PlcWords:
    """What the PLC wrote, decoded (before the "keep the last valid one" rules)."""

    part_number: int
    lot_prefix: str
    lot_front: int
    lot_back: int
    serial_front: int
    serial_back: int
    iv4_ok: int
    iv4_ng: int
    instruction: int

    @property
    def lot(self) -> str:
        return f"{self.lot_prefix}{self.lot_back:05d}{self.lot_front:05d}"

    @property
    def serial(self) -> str:
        return f"{self.serial_back:05d}{self.serial_front:05d}"

    @property
    def lot_empty(self) -> bool:
        return not self.lot_prefix and self.lot_front == 0 and self.lot_back == 0

    @property
    def serial_empty(self) -> bool:
        return self.serial_front == 0 and self.serial_back == 0

    @property
    def iv4_lot(self) -> bool:
        """The lot is "IV4": the tape was checked by the Keyence IV4 sensor, not by AIKENSA
        (legacy: lot words 1 and 2 == 22089, 52, i.e. exactly "IV4" before the NUL)."""
        return self.lot_prefix == "IV4"


def decode(regs: Mapping[int, int], m: RegisterMap) -> PlcWords:
    r = m.read

    def g(a: int) -> int:
        return int(regs.get(a, 0))

    return PlcWords(
        part_number=g(r.part_number),
        lot_prefix=ascii_words(_words(regs, r.lot_ascii)),
        lot_front=g(r.lot_front),
        lot_back=g(r.lot_back),
        serial_front=g(r.serial_front),
        serial_back=g(r.serial_back),
        iv4_ok=g(r.iv4_ok),
        iv4_ng=g(r.iv4_ng),
        instruction=g(r.instruction),
    )


class LotSerial:
    """Lot and serial as the screens / results see them: the PLC clears its words between trays, so an empty
    lot / serial keeps the last valid one (legacy ``last_valid_lot_number``)."""

    def __init__(self) -> None:
        self.lot: str | None = None
        self.serial: str | None = None
        self._sent = [False, False]  # did the PLC ever send a lot / a serial

    def update(self, w: PlcWords) -> bool:
        """Take the PLC's words; True when lot or serial changed."""
        before = (self.lot, self.serial)
        if not w.lot_empty or self.lot is None:
            self.lot = w.lot
        if not w.serial_empty or self.serial is None:
            self.serial = w.serial
        self._sent = [self._sent[0] or not w.lot_empty, self._sent[1] or not w.serial_empty]
        return (self.lot, self.serial) != before

    @property
    def known(self) -> bool:
        """Both come from the PLC (before that the screens show zeros, as the legacy did)."""
        return all(self._sent)


# -- encoding -----------------------------------------------------------------------------------------
def position_word(bits: Sequence[bool | int]) -> int:
    """Per-position flags -> one word: position 1 = bit 0 (legacy: reversed list, MSB first, zero padded)."""
    if len(bits) > 16:
        raise ValueError("at most 16 positions fit in one word")
    return sum(1 << i for i, b in enumerate(bits) if b)


def word_positions(word: int, n: int = POSITIONS) -> list[bool]:
    return [bool((int(word) >> i) & 1) for i in range(n)]
