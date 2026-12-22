"""TCP request / reply with exact lengths, shared by the PLC protocols (modbus.py, slmp.py).

One request is open at a time. After any error the connection is closed, so a late reply can never be read as
the answer to the next request; the I/O monitor then connects again.
"""

from __future__ import annotations

import contextlib
import socket
import time
from typing import Any

from aikensa.hardware.io.base import IoError


class TcpClient:
    def __init__(self, name: str, host: str, port: int, timeout_s: float) -> None:
        self.name, self.host, self.port, self.timeout_s = name, host, port, timeout_s
        self._sock: socket.socket | None = None
        self._last_reply = 0.0

    @property
    def where(self) -> str:
        return f"{self.name} {self.host}:{self.port}"

    def connect(self) -> None:
        self.close()
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
            self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._sock.settimeout(self.timeout_s)
        except OSError as exc:
            self.close()
            raise IoError(f"{self.where}: {exc or 'timeout'}") from None

    def close(self) -> None:
        s, self._sock = self._sock, None
        if s is not None:
            with contextlib.suppress(OSError):
                s.close()

    def send(self, data: bytes) -> None:
        if self._sock is None:
            raise IoError(f"{self.where}: not connected")
        try:
            self._sock.sendall(data)
        except OSError as exc:
            self.close()
            raise IoError(f"{self.where}: {exc or 'timeout'}") from None

    def receive(self, n: int) -> bytes:
        """Exactly ``n`` bytes."""
        if self._sock is None:
            raise IoError(f"{self.where}: not connected")
        buf = b""
        end = time.monotonic() + self.timeout_s
        try:
            while len(buf) < n:
                if time.monotonic() > end:
                    raise TimeoutError("timed out")
                chunk = self._sock.recv(n - len(buf))
                if not chunk:
                    raise ConnectionError("the PLC closed the connection")
                buf += chunk
        except OSError as exc:
            self.close()
            raise IoError(f"{self.where}: {exc or 'timeout'}") from None
        self._last_reply = time.monotonic()
        return buf

    def bad(self, what: str) -> IoError:
        """A reply that does not fit the request: close, and the error to raise."""
        self.close()
        return IoError(f"{self.where}: {what}")

    def describe(self) -> dict[str, Any]:
        age = time.monotonic() - self._last_reply if self._last_reply else None
        return {
            "host": self.host,
            "port": self.port,
            "connected": self._sock is not None,
            "last_reply_s": None if age is None else round(age, 2),
        }


def bits_to_words(bits: list[bool]) -> list[int]:
    """Bit 0 = lowest bit of the first word."""
    words = [0] * ((len(bits) + 15) // 16)
    for i, b in enumerate(bits):
        if b:
            words[i // 16] |= 1 << (i % 16)
    return words


def words_to_bits(words: list[int], count: int) -> tuple[bool, ...]:
    return tuple(bool((words[i // 16] >> (i % 16)) & 1) for i in range(count))
