"""Read the header of a GGUF model file: what it is, whether it is whole, how much GPU memory it needs.

Only the header is read (names, numbers, the tensor table). Nothing in the file is executed.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

MAGIC = b"GGUF"
MAX_STRING = 64 * 1024 * 1024
MAX_ITEMS = 50_000_000
_SCALAR = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
_STRING, _ARRAY = 8, 9
# ggml type -> (values per block, bytes per block); types that are missing here are not checked for size
_TYPES = {
    0: (1, 4), 1: (1, 2), 2: (32, 18), 3: (32, 20), 6: (32, 22), 7: (32, 24), 8: (32, 34), 9: (32, 36),
    10: (256, 84), 11: (256, 110), 12: (256, 144), 13: (256, 176), 14: (256, 210), 15: (256, 292),
    16: (256, 66), 17: (256, 74), 18: (256, 98), 19: (256, 50), 20: (32, 18), 21: (256, 110), 22: (256, 82),
    23: (256, 136), 24: (1, 1), 25: (1, 2), 26: (1, 4), 27: (1, 8), 28: (1, 8), 29: (256, 56), 30: (1, 2),
}  # fmt: skip


class GgufError(ValueError):
    pass


@dataclass
class Gguf:
    path: Path
    size: int
    meta: dict[str, Any] = field(default_factory=dict)  # arrays longer than 4096 entries only as their length

    @property
    def arch(self) -> str:
        return str(self.meta.get("general.architecture") or "?")

    @property
    def is_picture_module(self) -> bool:
        return self.arch == "clip" or self.meta.get("general.type") == "mmproj"

    @property
    def is_chat_model(self) -> bool:
        return not self.is_picture_module and bool(self.meta.get("tokenizer.chat_template"))

    @property
    def name(self) -> str:
        return str(self.meta.get("general.name") or self.path.stem)

    @property
    def split_count(self) -> int:
        return int(self.meta.get("split.count") or 1)

    def _arch(self, key: str) -> Any:
        return self.meta.get(f"{self.arch}.{key}")

    @property
    def context_length(self) -> int | None:
        v = self._arch("context_length")
        return int(v) if v else None

    def context_bytes(self, ctx: int) -> int:
        """Memory of the reading memory (KV cache, 16 bit). Models that keep it in only some layers (Qwen3.5)
        say so in the header; for others this is the plain upper value."""
        layers = int(self._arch("block_count") or 0)
        heads = self._arch("attention.head_count") or 0
        kv = self._arch("attention.head_count_kv") or heads
        emb = int(self._arch("embedding_length") or 0)
        head = max(heads) if isinstance(heads, list) else int(heads)
        size = emb // head if head else 0
        k = int(self._arch("attention.key_length") or size)
        v = int(self._arch("attention.value_length") or size)
        if isinstance(kv, list):
            total = sum(int(x) for x in kv)
        else:
            every = int(self._arch("full_attention_interval") or 1)
            total = int(kv) * (layers // every if every > 1 else layers)
        return total * (k + v) * 2 * ctx


def _read(f: BinaryIO, n: int) -> bytes:
    b = f.read(n)
    if len(b) != n:
        raise GgufError("the file ends in its header: it is damaged or not complete")
    return b


def _num(f: BinaryIO, fmt: str) -> Any:
    return struct.unpack("<" + fmt, _read(f, struct.calcsize(fmt)))[0]


def _str(f: BinaryIO) -> str:
    n = _num(f, "Q")
    if n > MAX_STRING:
        raise GgufError("damaged header")
    return _read(f, n).decode("utf-8", "replace")


def _value(f: BinaryIO, kind: int) -> Any:
    if kind == _STRING:
        return _str(f)
    if kind == _ARRAY:
        of, n = _num(f, "I"), _num(f, "Q")
        if n > MAX_ITEMS:
            raise GgufError("damaged header")
        if of in _SCALAR:
            data = _read(f, n * struct.calcsize(_SCALAR[of]))
            return list(struct.unpack(f"<{n}{_SCALAR[of]}", data)) if n <= 4096 else n
        if of != _STRING:
            raise GgufError("damaged header")
        items = [_str(f) for _ in range(n)]
        return items if n <= 4096 else n
    if kind not in _SCALAR:
        raise GgufError("damaged header")
    return _num(f, _SCALAR[kind])


def read_gguf(path: Path) -> Gguf:
    """Raises :class:`GgufError` when the file is not a GGUF model or is not complete."""
    size = path.stat().st_size
    with path.open("rb") as f:
        if f.read(4) != MAGIC:
            raise GgufError("this is not a GGUF model file")
        version = _num(f, "I")
        if version not in (2, 3):
            raise GgufError(f"GGUF version {version} is not supported")
        tensors, n_meta = _num(f, "Q"), _num(f, "Q")
        if tensors > 100_000 or n_meta > 100_000:
            raise GgufError("damaged header")
        out = Gguf(path, size)
        for _ in range(n_meta):
            key = _str(f)
            out.meta[key] = _value(f, _num(f, "I"))
        end = 0
        for _ in range(tensors):
            _str(f)
            dims = [_num(f, "Q") for _ in range(_num(f, "I"))]
            kind, offset = _num(f, "I"), _num(f, "Q")
            n = 1
            for d in dims:
                n *= d
            if kind in _TYPES:
                per, width = _TYPES[kind]
                end = max(end, offset + n // per * width)
        align = int(out.meta.get("general.alignment") or 32)
        start = (f.tell() + align - 1) // align * align
    if tensors and size < start + end:
        raise GgufError(f"the file is not complete: {size} of {start + end} bytes")
    return out
