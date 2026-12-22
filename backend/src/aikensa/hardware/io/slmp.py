"""SLMP client (Mitsubishi; MC protocol 3E frame, binary code, TCP): docs/UNIVERSAL_PLAN.md §4.

For MELSEC iQ-R, iQ-F (FX5), Q and L with an SLMP / MC protocol connection (binary) opened in the PLC's
Ethernet settings. Batch read 0401 and batch write 1401, in bits for M / L / B and in words for D / W (bit 0 =
lowest bit of the first word). Device numbers: M, L, D decimal; B, W hexadecimal, as in the ladder.

X and Y are refused on purpose: their numbers are octal on iQ-F and hexadecimal on the others, and a wrong Y
would switch a real output. The ladder copies M to Y.

The whole output range is written at once and belongs to AIKENSA. Without an output range nothing is written.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from typing import Any

from aikensa.domain.station import SlmpIoConfig, SlmpRange
from aikensa.hardware.io.base import IoDriver, IoError
from aikensa.hardware.io.tcp import TcpClient, bits_to_words, words_to_bits

CODES = {"M": 0x90, "L": 0x92, "B": 0xA0, "D": 0xA8, "W": 0xB4}
END_CODES = {
    0x4031: "device number outside the range of this PLC",
    0xC051: "too many points",
    0xC056: "device number too large",
    0xC059: "command not supported by this PLC",
    0xC05B: "this device cannot be accessed",
    0xC05C: "request not accepted (bit access to a word device?)",
    0xC061: "wrong request length",
    0x0055: "writing while RUN is not allowed in the PLC's Ethernet settings",
}


class SlmpIo(IoDriver):
    def __init__(self, cfg: SlmpIoConfig) -> None:
        self.cfg = cfg
        self.input_count = cfg.input_range.count
        self.output_count = cfg.output_range.count if cfg.output_range else 0
        self._tcp = TcpClient("SLMP", cfg.host, cfg.port, cfg.timeout_s)

    def connect(self) -> None:
        self._tcp.connect()

    def close(self) -> None:
        self._tcp.close()

    @property
    def _route(self) -> bytes:
        # network, station (PC no.), module I/O 03FF = the CPU itself, multidrop station 0
        return struct.pack("<BBHB", self.cfg.network_no, self.cfg.station_no, 0x03FF, 0)

    def _request(self, command: int, r: SlmpRange, points: int, payload: bytes = b"") -> bytes:
        body = struct.pack("<HHH", self._timer, command, 0 if r.is_word else 1)
        body += (
            r.number.to_bytes(3, "little") + bytes([CODES[r.device]]) + struct.pack("<H", points) + payload
        )
        self._tcp.send(b"\x50\x00" + self._route + struct.pack("<H", len(body)) + body)
        head = self._tcp.receive(9)
        if head[:2] != b"\xd0\x00":
            raise self._tcp.bad("unexpected reply (is the PLC's connection set to binary code?)")
        (length,) = struct.unpack("<H", head[7:9])
        if not 2 <= length <= 2048:
            raise self._tcp.bad(f"unexpected reply length {length}")
        data = self._tcp.receive(length)
        (end,) = struct.unpack("<H", data[:2])
        if end != 0:
            raise IoError(f"{self._tcp.where}: {END_CODES.get(end, 'refused')} (end code {end:04X}h)")
        return data[2:]

    @property
    def _timer(self) -> int:
        """How long the PLC may wait, in 250 ms: less than our own timeout."""
        return max(1, int(self.cfg.timeout_s * 4) - 1)

    def read_inputs(self) -> tuple[bool, ...]:
        r = self.cfg.input_range
        n = (r.count + 15) // 16 if r.is_word else r.count
        data = self._request(0x0401, r, n)
        size = 2 * n if r.is_word else (n + 1) // 2
        if len(data) != size:
            raise self._tcp.bad(f"{len(data)} bytes of inputs, expected {size}")
        if r.is_word:
            return words_to_bits(list(struct.unpack(f"<{n}H", data)), r.count)
        # bit units: two points per byte, the first in the upper half
        return tuple(bool((data[i // 2] >> (0 if i % 2 else 4)) & 1) for i in range(r.count))

    def write_outputs(self, bits: Sequence[bool]) -> None:
        r = self.cfg.output_range
        if r is None:
            raise IoError(f"{self._tcp.where}: no output range is set")
        b = [bool(x) for x in bits[: r.count]] + [False] * max(0, r.count - len(bits))
        if r.is_word:
            words = bits_to_words(b)
            self._request(0x1401, r, len(words), struct.pack(f"<{len(words)}H", *words))
            return
        pairs = [*b, False] if len(b) % 2 else b
        payload = bytes((pairs[i] << 4) | pairs[i + 1] for i in range(0, len(pairs), 2))
        self._request(0x1401, r, r.count, payload)

    def describe(self) -> dict[str, Any]:
        out = self.cfg.output_range
        return {
            **self._tcp.describe(),
            "inputs_at": self.cfg.input_range.start,
            "outputs_at": out.start if out else None,
        }
