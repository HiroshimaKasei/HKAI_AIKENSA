"""Modbus TCP and SLMP drivers against small fake PLCs on this PC (never a real one), and the monitor's rules
for outputs that are memory of a PLC."""

from __future__ import annotations

import contextlib
import socket
import struct
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any, ClassVar

import pytest
from pydantic import TypeAdapter, ValidationError

from aikensa.domain.station import IoConfig, ModbusIoConfig, SlmpIoConfig
from aikensa.hardware.io.base import IoError
from aikensa.hardware.io.factory import create_io
from aikensa.hardware.io.monitor import IoMonitor


class FakePlc:
    """One TCP server; ``answer(request reader)`` gives the reply to each request."""

    def __init__(self) -> None:
        self.bits: dict[tuple[str, int], bool] = {}
        self.words: dict[tuple[str, int], int] = {}
        self.writes: list[tuple[str, int, list[int]]] = []
        self.requests: list[bytes] = []
        self.error = 0
        self.clients = 0
        self.garble: Callable[[bytes], bytes] | None = None
        self._srv = socket.create_server(("127.0.0.1", 0))
        self.port = self._srv.getsockname()[1]
        self._conns: list[socket.socket] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                c, _ = self._srv.accept()
                self.clients += 1
                self._conns.append(c)
                threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c: socket.socket) -> None:
        with contextlib.suppress(OSError, ConnectionError):
            while True:
                reply = self.handle(c)
                c.sendall(self.garble(reply) if self.garble else reply)

    @staticmethod
    def read(c: socket.socket, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = c.recv(n - len(buf))
            if not chunk:
                raise ConnectionError
            buf += chunk
        return buf

    def handle(self, c: socket.socket) -> bytes:
        raise NotImplementedError

    def drop(self) -> None:
        for c in self._conns:
            with contextlib.suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)
                c.close()
        self._conns.clear()

    def close(self) -> None:
        self._srv.close()
        self.drop()


class FakeModbus(FakePlc):
    AREA: ClassVar = {1: "coil", 2: "discrete_input", 3: "holding_register", 4: "input_register"}
    AREA_W: ClassVar = {15: "coil", 16: "holding_register"}

    def handle(self, c: socket.socket) -> bytes:
        head = self.read(c, 7)
        tid, _, length, unit = struct.unpack(">HHHB", head)
        pdu = self.read(c, length - 1)
        self.requests.append(head + pdu)
        fn = pdu[0]
        if self.error:
            body = bytes([fn | 0x80, self.error])
        elif fn in (1, 2):
            a, n = struct.unpack(">HH", pdu[1:5])
            on = [self.bits.get((self.AREA[fn], a + i), False) for i in range(n)]
            data = bytes(sum(1 << k for k, v in enumerate(on[i : i + 8]) if v) for i in range(0, n, 8))
            body = bytes([fn, len(data)]) + data
        elif fn in (3, 4):
            a, n = struct.unpack(">HH", pdu[1:5])
            regs = [self.words.get((self.AREA[fn], a + i), 0) for i in range(n)]
            body = bytes([fn, 2 * n]) + struct.pack(f">{n}H", *regs)
        else:
            a, n, size = struct.unpack(">HHB", pdu[1:6])
            data = pdu[6:]
            assert len(data) == size
            if fn == 15:
                vals = [data[i // 8] >> (i % 8) & 1 for i in range(n)]
            else:
                vals = list(struct.unpack(f">{n}H", data))
            self.writes.append((self.AREA_W[fn], a, vals))
            body = pdu[:5]
        return struct.pack(">HHHB", tid, 0, len(body) + 1, unit) + body


class FakeSlmp(FakePlc):
    NAMES: ClassVar = {0x90: "M", 0x92: "L", 0xA0: "B", 0xA8: "D", 0xB4: "W"}

    def handle(self, c: socket.socket) -> bytes:
        head = self.read(c, 9)
        assert head[:2] == b"\x50\x00"
        body = self.read(c, struct.unpack("<H", head[7:9])[0])
        self.requests.append(head + body)
        _, cmd, sub = struct.unpack("<HHH", body[:6])
        number, dev = int.from_bytes(body[6:9], "little"), self.NAMES[body[9]]
        n = struct.unpack("<H", body[10:12])[0]
        data = body[12:]
        out = b""
        if self.error:
            pass
        elif cmd == 0x0401 and sub == 1:
            on = [self.bits.get((dev, number + i), False) for i in range(n)] + [False]
            out = bytes(on[i] << 4 | on[i + 1] for i in range(0, n, 2))
        elif cmd == 0x0401:
            out = struct.pack(f"<{n}H", *[self.words.get((dev, number + i), 0) for i in range(n)])
        elif cmd == 0x1401 and sub == 1:
            assert len(data) == (n + 1) // 2
            self.writes.append((dev, number, [data[i // 2] >> (0 if i % 2 else 4) & 1 for i in range(n)]))
        else:
            self.writes.append((dev, number, list(struct.unpack(f"<{n}H", data))))
        tail = struct.pack("<H", self.error) + out
        return b"\xd0\x00" + head[2:7] + struct.pack("<H", len(tail)) + tail


@pytest.fixture
def modbus() -> Iterator[FakeModbus]:
    plc = FakeModbus()
    yield plc
    plc.close()


@pytest.fixture
def slmp() -> Iterator[FakeSlmp]:
    plc = FakeSlmp()
    yield plc
    plc.close()


def cfg(**values: Any) -> Any:
    return TypeAdapter(IoConfig).validate_python({"host": "127.0.0.1", "timeout_s": 1.0, **values})


# -- Modbus TCP --------------------------------------------------------------------------------
def test_modbus_bits(modbus: FakeModbus) -> None:
    c = cfg(
        driver="modbus",
        port=modbus.port,
        unit_id=3,
        input_range={"area": "discrete_input", "address": 100, "count": 10},
        output_range={"area": "coil", "address": 7, "count": 9},
    )
    assert isinstance(c, ModbusIoConfig)
    io = create_io(c)
    assert (io.input_count, io.output_count) == (10, 9)
    modbus.bits[("discrete_input", 100)] = modbus.bits[("discrete_input", 109)] = True
    io.connect()
    assert io.read_inputs() == (True, *[False] * 8, True)
    # function 2, address 100, 10 bits, unit 3: the exact bytes of the protocol
    assert modbus.requests[0][4:] == bytes([0, 6, 3, 2, 0, 100, 0, 10])
    io.write_outputs([True, False, False, False, False, False, False, False, True])
    assert modbus.writes == [("coil", 7, [1, 0, 0, 0, 0, 0, 0, 0, 1])]
    io.close()


def test_modbus_registers(modbus: FakeModbus) -> None:
    io = create_io(
        cfg(
            driver="modbus",
            port=modbus.port,
            input_range={"area": "input_register", "address": 0, "count": 20},
            output_range={"area": "holding_register", "address": 0, "count": 17},
        )
    )
    modbus.words[("input_register", 0)] = 0b1000_0000_0000_0001
    modbus.words[("input_register", 1)] = 0b1000
    io.connect()
    got = io.read_inputs()
    assert [i for i, v in enumerate(got) if v] == [0, 15, 19] and len(got) == 20
    io.write_outputs([True] + [False] * 15 + [True])
    assert modbus.writes == [("holding_register", 0, [1, 1])]
    io.close()


def test_modbus_errors_are_named(modbus: FakeModbus) -> None:
    io = create_io(cfg(driver="modbus", port=modbus.port))  # no output range
    io.connect()
    modbus.error = 2
    with pytest.raises(IoError, match="address not available"):
        io.read_inputs()
    modbus.error = 0
    with pytest.raises(IoError, match="no output range"):
        io.write_outputs([])
    assert modbus.writes == []
    modbus.garble = lambda r: b"\x00\x63" + r[2:]  # the answer to another request
    with pytest.raises(IoError, match="unexpected reply"):
        io.read_inputs()
    with pytest.raises(IoError, match="not connected"):  # closed: a late reply is never read as the next one
        io.read_inputs()
    modbus.close()
    with pytest.raises(IoError):
        io.connect()


# -- SLMP --------------------------------------------------------------------------------------
def test_slmp_bits(slmp: FakeSlmp) -> None:
    c = cfg(
        driver="slmp",
        port=slmp.port,
        input_range={"start": "M100", "count": 5},
        output_range={"start": "B1F", "count": 3},
    )
    assert isinstance(c, SlmpIoConfig)
    io = create_io(c)
    slmp.bits[("M", 100)] = slmp.bits[("M", 103)] = slmp.bits[("M", 104)] = True
    io.connect()
    assert io.read_inputs() == (True, False, False, True, True)
    want = bytes.fromhex("500000ffff03000c00") + bytes.fromhex("0300 0104 0100 640000 90 0500")
    assert slmp.requests[0] == want  # 3E frame, batch read in bits, M100, 5 points
    io.write_outputs([True, False, True])
    assert slmp.writes == [("B", 0x1F, [1, 0, 1])]
    io.close()


def test_slmp_words(slmp: FakeSlmp) -> None:
    io = create_io(
        cfg(
            driver="slmp",
            port=slmp.port,
            input_range={"start": "D200", "count": 16},
            output_range={"start": "W1A", "count": 18},
        )
    )
    slmp.words[("D", 200)] = 0x8002
    io.connect()
    assert [i for i, v in enumerate(io.read_inputs()) if v] == [1, 15]
    io.write_outputs([True] + [False] * 16 + [True])
    assert slmp.writes == [("W", 0x1A, [1, 2])]
    slmp.error = 0xC05B
    with pytest.raises(IoError, match=r"cannot be accessed.*C05B"):
        io.read_inputs()
    io.close()


@pytest.mark.parametrize("start", ["X0", "Y10", "M", "D1F", "m100"])
def test_slmp_devices_that_are_refused(start: str) -> None:
    with pytest.raises(ValidationError):
        cfg(driver="slmp", port=5000, input_range={"start": start})


def test_ranges_must_not_overlap() -> None:
    with pytest.raises(ValidationError, match="same devices"):
        cfg(driver="slmp", port=5000, input_range={"start": "M100"}, output_range={"start": "M110"})
    with pytest.raises(ValidationError, match="same addresses"):
        cfg(
            driver="modbus",
            input_range={"area": "holding_register", "address": 5, "count": 32},
            output_range={"area": "holding_register", "address": 6},
        )
    with pytest.raises(ValidationError, match="coils or holding"):
        cfg(driver="modbus", output_range={"area": "input_register"})


# -- the monitor with a PLC --------------------------------------------------------------------
def wait_for(cond: Callable[[], Any], timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_outputs_in_plc_memory_are_never_left_on(modbus: FakeModbus) -> None:
    """Written after every connection (an old OK goes away), off when AIKENSA stops; an input that is already
    on when the connection comes is no press."""
    c = cfg(
        driver="modbus",
        port=modbus.port,
        input_range={"area": "coil", "address": 0, "count": 2},
        output_range={"area": "coil", "address": 10, "count": 2},
    )
    modbus.bits[("coil", 0)] = True
    presses: list[int] = []
    mon = IoMonitor(
        create_io(c),
        "modbus",
        poll_interval_ms=5,
        trigger_bit=0,
        debounce_ms=5,
        on_trigger=lambda: presses.append(1),
        owns_outputs=True,
        prime_inputs=True,
    )
    mon.start()
    try:
        wait_for(lambda: mon.status.connected)
        assert modbus.writes == [("coil", 10, [0, 0])]  # at once, before the first change
        mon.set_output(1, True)
        wait_for(lambda: modbus.writes[-1] == ("coil", 10, [0, 1]))
        n = len(modbus.writes)
        modbus.drop()  # cable
        wait_for(lambda: len(modbus.writes) > n)
        assert modbus.writes[n] == ("coil", 10, [0, 1]) and modbus.clients == 2
        assert presses == []
        modbus.bits[("coil", 0)] = False
        wait_for(lambda: not mon.status.inputs[0])
        modbus.bits[("coil", 0)] = True
        wait_for(lambda: presses == [1])
    finally:
        mon.stop()
    assert modbus.writes[-1] == ("coil", 10, [0, 0])
