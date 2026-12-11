"""SiO Ethernet I/O driver against a fake unit on localhost (no real PLC is ever touched)."""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import pytest

from aikensa.hardware.io.base import IoError
from aikensa.hardware.io.monitor import IoMonitor
from aikensa.hardware.io.sio import SioIo, decode_bits, encode_bits, parse_read_reply, write_command


# -- the legacy conversion (7GO sio_thread.py), reimplemented to compare bit orders -----------------
def _legacy_write(flags: list[int]) -> str:
    digits = []
    for i in range(0, len(flags), 4):
        s = flags[i : i + 4]
        s.reverse()
        digits.append(hex(int("".join(str(b) for b in s), 2))[2:].upper())
    return f"@W04{''.join(digits)}000000000000\r\n"


def _legacy_parse(response: str) -> tuple[list[int], list[int]]:
    hex_data = response[4:-2]
    binary = "".join(bin(int(h, 16))[2:].zfill(4) for h in hex_data)
    ins = "".join(binary[i : i + 4][::-1] for i in range(0, 16, 4))
    outs = "".join(binary[i : i + 4][::-1] for i in range(16, 32, 4))
    return [int(b) for b in ins], [int(b) for b in outs]


@pytest.mark.parametrize("pattern", [0x0001, 0x8000, 0x00F0, 0x1234, 0xA5C3, 0xFFFF])
def test_bit_order_matches_legacy(pattern: int) -> None:
    bits = [bool((pattern >> i) & 1) for i in range(16)]
    assert write_command(bits) == _legacy_write([int(b) for b in bits])
    reply = f"@R01{encode_bits(bits)}{encode_bits(bits[::-1])}\r\n"
    ins, outs = _legacy_parse(reply)
    got_in, got_out = parse_read_reply(reply.strip())
    assert [int(b) for b in got_in] == ins and [int(b) for b in got_out] == outs
    assert decode_bits(encode_bits(bits)) == tuple(bits)


def test_input0_is_the_lowest_bit_of_the_first_digit() -> None:
    assert parse_read_reply("@R0110000000")[0][0] is True
    assert parse_read_reply("@R0180000000")[0][3] is True
    with pytest.raises(IoError):
        parse_read_reply("@R01XYZ")
    with pytest.raises(IoError):
        parse_read_reply("?")


class FakeSio:
    """Minimal SiO unit: answers @R01 with its inputs / outputs, stores @W04 outputs, logs commands."""

    def __init__(self) -> None:
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        self.inputs = [False] * 16
        self.outputs = [False] * 16
        self.commands: list[str] = []
        self.drop = threading.Event()  # close the current connection
        self.connections = 0
        self._stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        self.srv.settimeout(0.2)
        while not self._stop:
            try:
                conn, _ = self.srv.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.connections += 1
            self._handle(conn)

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(0.1)
        buf = b""
        with conn:
            while not self._stop and not self.drop.is_set():
                try:
                    data = conn.recv(1024)
                except TimeoutError:
                    continue
                except OSError:
                    return
                if not data:
                    return
                buf += data
                while b"\r\n" in buf:
                    line, _, buf = buf.partition(b"\r\n")
                    cmd = line.decode()
                    self.commands.append(cmd)
                    if cmd == "@R01":
                        reply = f"@R01{encode_bits(self.inputs)}{encode_bits(self.outputs)}"
                    elif cmd.startswith("@W04"):
                        self.outputs = list(decode_bits(cmd[4:8]))
                        reply = "@W04OK"
                    else:
                        reply = "@ERR"
                    conn.sendall(reply.encode() + b"\r\n")
        self.drop.clear()

    def close(self) -> None:
        self._stop = True
        self.srv.close()


@pytest.fixture
def unit() -> Any:
    u = FakeSio()
    yield u
    u.close()


def test_read_and_write(unit: FakeSio) -> None:
    io = SioIo("127.0.0.1", unit.port, timeout_s=1.0)
    io.connect()
    unit.inputs[0] = unit.inputs[5] = True
    ins = io.read_inputs()
    assert ins[0] and ins[5] and sum(ins) == 2
    io.write_outputs([False, True] + [False] * 14)
    assert unit.outputs[1] and sum(unit.outputs) == 1
    io.read_inputs()
    assert io.last_outputs is not None and io.last_outputs[1]
    io.close()


def test_errors_raise_ioerror(unit: FakeSio) -> None:
    io = SioIo("127.0.0.1", unit.port, timeout_s=0.5)
    with pytest.raises(IoError, match="not connected"):
        io.read_inputs()
    io.connect()
    unit.drop.set()  # the unit closes the connection
    with pytest.raises(IoError):
        for _ in range(20):
            io.read_inputs()
            time.sleep(0.05)
    closed = socket.create_server(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    with pytest.raises(IoError):
        SioIo("127.0.0.1", port, timeout_s=0.5).connect()


def test_monitor_triggers_reconnects_and_never_writes_unasked(unit: FakeSio) -> None:
    fired: list[int] = []
    mon = IoMonitor(
        SioIo("127.0.0.1", unit.port, timeout_s=0.5),
        "sio",
        poll_interval_ms=10,
        trigger_bit=0,
        debounce_ms=20,
        on_trigger=lambda: fired.append(1),
    )
    mon.start()
    try:
        _wait(lambda: mon.status.connected)
        unit.inputs[0] = True  # operator presses the button
        _wait(lambda: len(fired) == 1)
        unit.inputs[0] = False
        time.sleep(0.1)
        unit.drop.set()  # cable pulled: the monitor reconnects
        _wait(lambda: unit.connections >= 2 and mon.status.connected)
        unit.inputs[0] = True
        _wait(lambda: len(fired) == 2)
        assert all(c == "@R01" for c in unit.commands)  # no output was ever written
    finally:
        mon.stop()


def _wait(cond: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        time.sleep(0.01)


SIO_STATION = """\
id: siotest
name: SiO test
cameras:
  - {{ id: cam1, driver: synthetic, resolution: [320, 240], fps: 20 }}
io:
  driver: sio
  host: 127.0.0.1
  port: {port}
  timeout_s: 0.5
  poll_interval_ms: 10
  trigger: {{ input: 0, debounce_ms: 10 }}
mysql: {{ enabled: false }}
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_address_from_the_settings_page(home: Any, unit: FakeSio) -> None:
    """設定 → PLC入力: the SiO address is saved on this PC, the I/O reconnects, 接続テスト only reads."""
    from fastapi.testclient import TestClient

    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    dead = _free_port()  # nothing listens here: the station file's address is wrong
    station = home / "config" / "stations" / "siotest.yaml"
    station.write_text(SIO_STATION.format(port=dead), encoding="utf-8")
    app = create_app(Settings(station="siotest", home=home), configure_logging=False)
    with TestClient(app) as c:
        t = c.get("/api/settings/io").json()
        assert (t["driver"], t["host"], t["port"], t["address_local"]) == ("sio", "127.0.0.1", dead, False)
        assert t["station_port"] == dead and not t["connected"]

        # 接続テスト: the right unit answers with its inputs; nothing is saved, no output is written
        unit.inputs[2] = True
        r = c.post("/api/settings/io/test", json={"host": "127.0.0.1", "port": unit.port}).json()
        assert r["ok"] and not r["in_use"] and r["inputs"][2] == 1
        assert not any(cmd.startswith("@W") for cmd in unit.commands)
        bad = c.post("/api/settings/io/test", json={"host": "127.0.0.1", "port": _free_port()}).json()
        assert not bad["ok"] and bad["error"]
        assert c.post("/api/settings/io/test", json={"host": "bad host!", "port": 1}).status_code == 422
        assert c.get("/api/settings/io").json()["port"] == dead

        # save the timing first: the address must not undo it, and the other way round
        c.put("/api/settings/io", json={"poll_interval_ms": 20, "debounce_ms": 30})
        t = c.put("/api/settings/io/address", json={"host": "127.0.0.1", "port": unit.port}).json()
        got = (t["port"], t["address_local"], t["poll_interval_ms"], t["debounce_ms"])
        assert got == (unit.port, True, 20, 30)
        rt = app.state.aikensa.runtime
        deadline = time.monotonic() + 5
        while not rt.io.status.connected and time.monotonic() < deadline:
            time.sleep(0.05)
        assert rt.io.status.connected  # the new monitor reached the unit
        assert c.post("/api/settings/io/test", json={"host": "127.0.0.1", "port": unit.port}).json()["in_use"]
        t = c.put("/api/settings/io", json={}).json()
        assert (t["port"], t["poll_interval_ms"]) == (unit.port, 10)
    # kept after a restart; null goes back to the station file
    app2 = create_app(Settings(station="siotest", home=home), configure_logging=False)
    with TestClient(app2) as c:
        assert c.get("/api/settings/io").json()["port"] == unit.port
        t = c.put("/api/settings/io/address", json={}).json()
        assert (t["port"], t["address_local"]) == (dead, False)


def test_address_refused_without_a_sio_unit(home: Any) -> None:
    from fastapi.testclient import TestClient

    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="test", home=home), configure_logging=False)
    with TestClient(app) as c:
        t = c.get("/api/settings/io").json()
        assert t["driver"] == "sim" and t["host"] is None
        assert c.put("/api/settings/io/address", json={"host": "192.168.0.100"}).status_code == 422
