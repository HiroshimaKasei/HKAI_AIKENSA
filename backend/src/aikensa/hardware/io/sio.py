"""SiO Ethernet I/O unit: ASCII over TCP (legacy 7GO ``sio_thread.py``).

Protocol (one request, one ``\\r\\n``-terminated reply):

* read:  ``@R01\\r\\n`` -> ``@R01`` + 8 hex digits: 4 digits = 16 inputs, then 4 = 16 outputs (readback).
* write: ``@W04`` + 4 hex digits (16 outputs) + ``000000000000`` + ``\\r\\n``; the unit answers one line.

Each hex digit carries 4 bits, **least significant bit first**: digit ``"1"`` = bit 0 on, ``"8"`` = bit 3 on
(legacy reverses each nibble's binary string). Input 0 is the inspect button.

Differences to legacy: legacy wrote all-zero outputs every cycle; this driver writes only when the monitor
asks (it never drives an output on its own). A timeout or a malformed reply raises :class:`IoError` and the
monitor reconnects with backoff (legacy: up to 32 s; monitor: up to 30 s).
"""

from __future__ import annotations

import contextlib
import socket
import string
import time
from collections.abc import Sequence
from typing import Any

from aikensa.hardware.io.base import IoDriver, IoError

_HEX = set(string.hexdigits)
BITS = 16


def decode_bits(hex4: str) -> tuple[bool, ...]:
    """4 hex digits -> 16 bits (each digit LSB first)."""
    if len(hex4) != 4 or not set(hex4) <= _HEX:
        raise ValueError(f"expected 4 hex digits, got {hex4!r}")
    return tuple(bool((int(hex4[i // 4], 16) >> (i % 4)) & 1) for i in range(BITS))


def encode_bits(bits: Sequence[bool]) -> str:
    """16 bits -> 4 hex digits (each digit LSB first); missing bits are off."""
    b = [bool(x) for x in bits[:BITS]] + [False] * max(0, BITS - len(bits))
    return "".join(format(sum(1 << k for k in range(4) if b[d * 4 + k]), "X") for d in range(4))


def write_command(bits: Sequence[bool]) -> str:
    return f"@W04{encode_bits(bits)}000000000000\r\n"


def parse_read_reply(line: str) -> tuple[tuple[bool, ...], tuple[bool, ...]]:
    """``@R01IIIIOOOO`` -> (inputs, outputs)."""
    if not line.startswith("@R01") or len(line) < 12:
        raise IoError(f"unexpected SiO reply {line!r}")
    try:
        return decode_bits(line[4:8]), decode_bits(line[8:12])
    except ValueError as exc:
        raise IoError(f"unexpected SiO reply {line!r}: {exc}") from None


class SioIo(IoDriver):
    input_count = BITS
    output_count = BITS

    def __init__(self, host: str, port: int, timeout_s: float = 3.0) -> None:
        self.host, self.port, self.timeout_s = host, port, timeout_s
        self._sock: socket.socket | None = None
        self._buf = b""
        self.last_outputs: tuple[bool, ...] | None = None  # readback from the unit
        self._last_reply = 0.0

    def connect(self) -> None:
        self.close()
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
        except OSError as exc:
            raise IoError(f"SiO {self.host}:{self.port}: {exc}") from None
        self._sock.settimeout(self.timeout_s)
        self._buf = b""

    def close(self) -> None:
        s, self._sock = self._sock, None
        if s is not None:
            with contextlib.suppress(OSError):
                s.close()

    def _transact(self, command: str) -> str:
        if self._sock is None:
            raise IoError("SiO not connected")
        try:
            self._sock.sendall(command.encode("ascii"))
            while b"\r\n" not in self._buf:
                chunk = self._sock.recv(1024)
                if not chunk:
                    raise IoError("SiO closed the connection")
                self._buf += chunk
                if len(self._buf) > 4096:
                    raise IoError("SiO reply too long")
        except (TimeoutError, OSError) as exc:
            self.close()
            raise IoError(f"SiO {self.host}:{self.port}: {exc or 'timeout'}") from None
        except IoError:
            self.close()
            raise
        line, _, self._buf = self._buf.partition(b"\r\n")
        self._last_reply = time.monotonic()
        return line.decode("ascii", errors="replace").strip()

    def read_inputs(self) -> tuple[bool, ...]:
        try:
            inputs, outputs = parse_read_reply(self._transact("@R01\r\n"))
        except IoError:
            self.close()
            raise
        self.last_outputs = outputs
        return inputs

    def write_outputs(self, bits: Sequence[bool]) -> None:
        self._transact(write_command(bits))

    def describe(self) -> dict[str, Any]:
        age = time.monotonic() - self._last_reply if self._last_reply else None
        return {
            "host": self.host,
            "port": self.port,
            "connected": self._sock is not None,
            "last_reply_s": None if age is None else round(age, 2),
            "outputs_readback": list(self.last_outputs) if self.last_outputs is not None else None,
        }
