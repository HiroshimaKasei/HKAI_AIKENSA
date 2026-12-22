"""Modbus TCP client: inputs and outputs of a PLC or a remote I/O unit (docs/UNIVERSAL_PLAN.md §4).

AIKENSA connects (client / "master"); the PLC answers (server / "slave"). Bits are read from discrete inputs
(function 2), coils (1), or packed into input registers (4) / holding registers (3), and written to coils (15)
or holding registers (16). Bit 0 of a register range is the lowest bit of its first register. Addresses are
the protocol's own, counted from 0 (a PLC manual's 40001 is address 0 of the holding registers).

The whole output range is written at once and belongs to AIKENSA. Without an output range nothing is written.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from typing import Any

from aikensa.domain.station import ModbusIoConfig, ModbusRange
from aikensa.hardware.io.base import IoDriver, IoError
from aikensa.hardware.io.tcp import TcpClient, bits_to_words, words_to_bits

READ = {"coil": 1, "discrete_input": 2, "holding_register": 3, "input_register": 4}
WRITE = {"coil": 15, "holding_register": 16}
EXCEPTIONS = {
    1: "function not supported",
    2: "address not available",
    3: "value not accepted",
    4: "device failure",
    6: "device busy",
    10: "gateway: no path",
    11: "gateway: device does not answer",
}


class ModbusIo(IoDriver):
    def __init__(self, cfg: ModbusIoConfig) -> None:
        self.cfg = cfg
        self.input_count = cfg.input_range.count
        self.output_count = cfg.output_range.count if cfg.output_range else 0
        self._tcp = TcpClient("Modbus", cfg.host, cfg.port, cfg.timeout_s)
        self._tid = 0

    def connect(self) -> None:
        self._tcp.connect()

    def close(self) -> None:
        self._tcp.close()

    def _request(self, function: int, body: bytes) -> bytes:
        """One request; the data of the reply after the function code."""
        self._tid = (self._tid + 1) & 0xFFFF
        pdu = bytes([function]) + body
        self._tcp.send(struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, self.cfg.unit_id) + pdu)
        tid, proto, length, unit = struct.unpack(">HHHB", self._tcp.receive(7))
        if tid != self._tid or proto != 0 or not 3 <= length <= 254:
            raise self._tcp.bad("unexpected reply (not Modbus TCP?)")
        reply = self._tcp.receive(length - 1)
        if unit != self.cfg.unit_id:
            raise self._tcp.bad(f"answer of unit {unit}, asked unit {self.cfg.unit_id}")
        if reply[0] == function | 0x80:
            code = reply[1]
            raise IoError(f"{self._tcp.where}: {EXCEPTIONS.get(code, 'error')} (Modbus exception {code})")
        if reply[0] != function:
            raise self._tcp.bad(f"answer to function {reply[0]}, asked {function}")
        return reply[1:]

    @staticmethod
    def _is_words(r: ModbusRange) -> bool:
        return r.area in ("holding_register", "input_register")

    def read_inputs(self) -> tuple[bool, ...]:
        r = self.cfg.input_range
        n = (r.count + 15) // 16 if self._is_words(r) else r.count
        data = self._request(READ[r.area], struct.pack(">HH", r.address, n))
        size = 2 * n if self._is_words(r) else (n + 7) // 8
        if len(data) != size + 1 or data[0] != size:
            raise self._tcp.bad(f"{len(data) - 1} bytes of inputs, expected {size}")
        if self._is_words(r):
            return words_to_bits(list(struct.unpack(f">{n}H", data[1:])), r.count)
        return tuple(bool((data[1 + i // 8] >> (i % 8)) & 1) for i in range(r.count))

    def write_outputs(self, bits: Sequence[bool]) -> None:
        r = self.cfg.output_range
        if r is None:
            raise IoError(f"{self._tcp.where}: no output range is set")
        b = [bool(x) for x in bits[: r.count]] + [False] * max(0, r.count - len(bits))
        if self._is_words(r):
            words = bits_to_words(b)
            n = len(words)
            payload = struct.pack(f">{n}H", *words)
        else:
            n = r.count
            payload = bytes(sum(1 << k for k, v in enumerate(b[i : i + 8]) if v) for i in range(0, n, 8))
        data = self._request(WRITE[r.area], struct.pack(">HHB", r.address, n, len(payload)) + payload)
        if data != struct.pack(">HH", r.address, n):
            raise self._tcp.bad("the outputs were not confirmed")

    def describe(self) -> dict[str, Any]:
        out = self.cfg.output_range
        return {
            **self._tcp.describe(),
            "unit_id": self.cfg.unit_id,
            "inputs_at": f"{self.cfg.input_range.area} {self.cfg.input_range.address}",
            "outputs_at": f"{out.area} {out.address}" if out else None,
        }
