"""Holding registers shared with the PLC, and the Modbus TCP server that serves them.

:class:`RegisterBank` is the one copy of the words (thread-safe). The PLC changes it through the server; the
controller reads snapshots and writes its answers with :meth:`RegisterBank.write`. Every change (from either
side) calls the bank's listeners with a snapshot, in the thread that made the change: listeners must be quick
(the controller only queues work).

:class:`ModbusServer` runs a pymodbus TCP server on its own thread and asyncio loop (``pymodbus`` is imported
only there). Addresses are the PLC's (pymodbus' device context adds 1 internally; the data block takes it off
again), so ``registers.yaml`` uses the numbers of the PLC program, as the legacy map did.

Legacy: AIKENSA_AGC ``thread/modbus_thread.py`` (server on 192.168.3.11:502; the address is per PC here).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable, Sequence
from typing import Any

log = logging.getLogger(__name__)

Listener = Callable[[dict[int, int], str], None]  # (snapshot, who changed it: "plc" / "aikensa" / "sim")


class RegisterBank:
    def __init__(self, size: int = 1000) -> None:
        self.size = size
        self._values = [0] * size
        self._lock = threading.Lock()
        self._listeners: list[Listener] = []

    def subscribe(self, fn: Listener) -> None:
        self._listeners.append(fn)

    def read(self, address: int, count: int = 1) -> list[int]:
        self._check(address, count)
        with self._lock:
            return self._values[address : address + count]

    def snapshot(self) -> dict[int, int]:
        with self._lock:
            return dict(enumerate(self._values))

    def write(self, address: int, values: Sequence[int], source: str = "aikensa") -> None:
        vals = [int(v) & 0xFFFF for v in values]
        self._check(address, len(vals))
        with self._lock:
            changed = self._values[address : address + len(vals)] != vals
            self._values[address : address + len(vals)] = vals
            snap = dict(enumerate(self._values)) if changed else None
        if snap is not None:
            for fn in list(self._listeners):
                try:
                    fn(snap, source)
                except Exception:
                    log.exception("register listener failed")

    def _check(self, address: int, count: int) -> None:
        if address < 0 or count < 0 or address + count > self.size:
            raise IndexError(f"registers {address}..{address + count - 1} outside 0..{self.size - 1}")


def _data_block(bank: RegisterBank) -> Any:
    """A pymodbus data block over the bank (protocol address = bank index)."""
    from pymodbus.constants import ExcCodes
    from pymodbus.datastore.store import BaseModbusDataBlock

    class BankBlock(BaseModbusDataBlock[list[int]]):
        def __init__(self) -> None:
            self.address = 0
            self.default_value = 0
            self.values = []  # never used: the bank holds the words

        def getValues(self, address: int, count: int = 1) -> list[int] | Any:
            try:
                return bank.read(address - 1, count)
            except IndexError:
                return ExcCodes.ILLEGAL_ADDRESS

        def setValues(self, address: int, values: Any) -> Any:
            vals = values if isinstance(values, list) else [values]
            try:
                bank.write(address - 1, vals, source="plc")
            except IndexError:
                return ExcCodes.ILLEGAL_ADDRESS
            return None

        def reset(self) -> None:
            pass

    return BankBlock()


class ModbusServer:
    """Modbus TCP server (holding registers only) on ``host:port`` serving ``bank``.

    ``status()`` tells whether it listens, how many PLC connections are open and the last error (a port that
    is taken, an address this PC does not have). A failed start is retried every ``retry_s`` until
    :meth:`stop`.
    """

    def __init__(
        self,
        bank: RegisterBank,
        host: str,
        port: int,
        on_connection: Callable[[int], None] | None = None,
        retry_s: float = 5.0,
    ) -> None:
        self.bank = bank
        self.host = host
        self.port = port
        self.retry_s = retry_s
        self._on_connection = on_connection
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.listening = False
        self.clients = 0
        self.last_error: str | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="modbus-server", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(lambda: None)  # wake the loop: the serve task sees _stop
            if self._server is not None:
                with contextlib.suppress(Exception):
                    asyncio.run_coroutine_threadsafe(self._server.shutdown(), loop).result(timeout)
        if self._thread:
            self._thread.join(timeout)
        self._thread = None

    def status(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "port": self.port,
            "listening": self.listening,
            "clients": self.clients,
            "connected": self.clients > 0,
            "error": self.last_error,
        }

    # -- server thread ----------------------------------------------------------------------------
    def _trace_connect(self, connected: bool) -> None:
        self.clients = max(0, self.clients + (1 if connected else -1))
        log.info("PLC %s (%d open)", "connected" if connected else "disconnected", self.clients)
        if self._on_connection:
            try:
                self._on_connection(self.clients)
            except Exception:
                log.exception("connection listener failed")

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            while not self._stop.is_set():
                try:
                    loop.run_until_complete(self._serve())
                except Exception as exc:  # bind failure, unexpected stop
                    self.last_error = f"{type(exc).__name__}: {exc}"
                    log.warning("Modbus server on %s:%s: %s", self.host, self.port, exc)
                self.listening = False
                if self.clients:
                    self.clients = 0
                    if self._on_connection:
                        with contextlib.suppress(Exception):
                            self._on_connection(0)
                self._stop.wait(self.retry_s)
        finally:
            with contextlib.suppress(Exception):
                loop.close()
            self._loop = None

    async def _serve(self) -> None:
        from pymodbus.datastore import (
            ModbusDeviceContext,
            ModbusSequentialDataBlock,
            ModbusServerContext,
        )
        from pymodbus.server import ModbusTcpServer

        store = ModbusDeviceContext(
            di=ModbusSequentialDataBlock(0, [0] * 10),
            co=ModbusSequentialDataBlock(0, [0] * 10),
            ir=ModbusSequentialDataBlock(0, [0] * 10),
            hr=_data_block(self.bank),
        )
        context = ModbusServerContext(devices=store, single=True)  # every device id maps to this one
        server = ModbusTcpServer(context, address=(self.host, self.port), trace_connect=self._trace_connect)
        self._server = server
        try:
            if not await server.listen():  # pymodbus logs a bind failure and returns False
                raise OSError(f"cannot listen on {self.host}:{self.port} (address in use or not on this PC)")
            self.listening, self.last_error = True, None
            log.info("Modbus server listening on %s:%s", self.host, self.port)
            while not self._stop.is_set():
                await asyncio.sleep(0.2)
        finally:
            self._server = None
            with contextlib.suppress(Exception):
                await server.shutdown()
