"""The AGC machine inside a running station (``StationRuntime.agc``, only when the station file has ``agc:``).

Owns the register bank, the Modbus TCP server, the cycle controller, the AGC results and the AGC MySQL sender,
and applies 設定 → AGC (``data/settings/<station>/agc.yaml``) live: a new address restarts the server (refused
while a tray is being inspected), everything else applies to the next instruction.
"""

from __future__ import annotations

import logging
import subprocess
import threading
from datetime import datetime
from typing import TYPE_CHECKING, Any

import numpy as np

from aikensa.agc.controller import AgcController, AgcHooks
from aikensa.agc.modbus import ModbusServer, RegisterBank
from aikensa.agc.mysql import AgcMySql
from aikensa.agc.parts import AgcPart, AgcParts
from aikensa.agc.registers import RegisterMap, decode, load_register_map
from aikensa.agc.store import AgcStore
from aikensa.agc.tray import inspect_tray
from aikensa.domain.station import AgcSettingsFile, AgcStationConfig
from aikensa.inference.backend import ModelHandle
from aikensa.runtime.local_settings import load_agc_settings, save_agc_settings
from aikensa.runtime.pc_station import base_station

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

SETTING_FIELDS = (
    "camera",
    "tape_camera",
    "plc_host",
    "plc_port",
    "allow_shutdown",
    "pause_ms",
    "mysql_database",
    "mysql_table",
)


class AgcBusy(RuntimeError):
    pass


def shutdown_pc() -> None:
    """PLC instruction 5 (legacy ``os.system("shutdown /s /t 1")``)."""
    subprocess.run(["shutdown", "/s", "/t", "1"], check=False)


class AgcMachine:
    def __init__(self, rt: StationRuntime) -> None:
        assert rt.config.agc is not None
        self.rt = rt
        self.cfg: AgcStationConfig = rt.config.agc
        self.map: RegisterMap = load_register_map(rt.paths.agc_registers_file)
        self.bank = RegisterBank(self.map.size)
        self.parts = AgcParts(rt.paths.agc_parts_dir)
        self.store = AgcStore(rt.paths.resolve_data(rt.config.storage.db_file))
        self.hooks = AgcHooks(
            grab=self._grab,
            models=self._models,
            backend=lambda: rt.inspector.backend,
            inspector=lambda: rt.production.operator.inspector_id,
            on_shutdown=shutdown_pc if self.cfg.allow_shutdown else None,
            gpu=rt.gpu.inspection,
            signal=self._outputs,
        )
        self.controller = AgcController(
            self.bank,
            self.map,
            self.parts,
            self.store,
            self.hooks,
            rt.bus,
            rt.images_root,
            station=rt.config.id,
            pause_ms=self.cfg.pause_ms,
            on_part=self._warm_up,
        )
        self.server = self._server()
        self.mysql = AgcMySql(
            self.store, rt.config.mysql.enabled, rt.mysql.creds, self.cfg.mysql_database, self.cfg.mysql_table
        )
        self._lock = threading.Lock()

    def _server(self) -> ModbusServer:
        return ModbusServer(self.bank, self.cfg.plc_host, self.cfg.plc_port, on_connection=self._connection)

    # -- lifecycle ------------------------------------------------------------------------------------
    def start(self) -> None:
        self.server.start()
        self.controller.start()
        self.mysql.start()
        log.info(
            "AGC machine started: Modbus %s:%s, %d part file(s)",
            self.cfg.plc_host,
            self.cfg.plc_port,
            len(self.parts.files()),
        )

    def stop(self) -> None:
        self.controller.stop()
        self.server.stop()
        self.mysql.stop()
        self.store.close()

    # -- hooks ----------------------------------------------------------------------------------------
    def _grab(self) -> np.ndarray:
        img = self.rt.frame(self.cfg.camera, fresh=True)
        if img is None:
            raise RuntimeError(f"no frame from {self.cfg.camera}")
        return img

    def _models(self, part: AgcPart) -> dict[str, ModelHandle]:
        reg = self.rt.inspector.registry
        return {name: reg.handle(name, ref) for name, ref in part.models.items() if self._used(part, name)}

    @staticmethod
    def _used(part: AgcPart, name: str) -> bool:
        """Only the models of checks that run (a switched-off check's model need not be there)."""
        if name in (part.presence_model,) or (name == part.tray.model and part.tray.check):
            return True
        for ph in ("set", "tape", "reinspection"):
            c = part.phase(ph)  # type: ignore[arg-type]
            if (c.left.enabled and c.left.model == name) or (c.right.enabled and c.right.model == name):
                return True
            if c.center is not None and c.center.enabled and c.center.model == name:
                return True
        return False

    def _warm_up(self, part: AgcPart | None) -> None:
        """Load the part's models and run them once in the background (the first tray is not slowed down by
        model loading, ~10 s on a cold GPU)."""
        if part is None:
            return

        def run() -> None:
            try:
                blank = np.zeros((2048, 3072, 3), np.uint8)
                models = self._models(part)
                part_ = part.model_copy(update={"absent_class": -1})  # a black frame has no part: run all
                with self.rt.gpu.inspection():
                    for phase, code in (("set", 1), ("tape", 2)):
                        inspect_tray(blank, part_, phase, code, models, self.rt.inspector.backend)  # type: ignore[arg-type]
                self.rt.bus.publish("agc.warmed", part=part.id)
            except Exception as exc:  # the real inspection reports the problem
                log.warning("AGC warm-up of %s failed: %s", part.id, exc)

        threading.Thread(target=run, name="agc-warm-up", daemon=True).start()

    def _outputs(self, kind: str, value: object) -> None:
        """DIO outputs on the bits set on 設定 → DIO only (none by default). A new tray clears the last
        verdict and error; OK = every part there passed, NG = at least one failed, nothing = no part."""
        io, bits = self.rt.io, self.rt.config.io.outputs
        if io is None:
            return

        def put(bit: int | None, on: bool) -> None:
            if bit is not None:
                io.set_output(bit, on)

        if kind == "busy":
            put(bits.busy, bool(value))
            if value:
                for b in (bits.ok, bits.ng, bits.error):
                    put(b, False)
        elif kind == "result":
            put(bits.ok, value == "OK")
            put(bits.ng, value == "NG")
        elif kind == "error":
            put(bits.error, bool(value))

    def _connection(self, clients: int) -> None:
        self.rt.bus.publish("agc.plc", connected=clients > 0, clients=clients)

    # -- 設定 → AGC -------------------------------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        base = base_station(self.rt.paths, self.rt.config.id).agc or AgcStationConfig()
        local = load_agc_settings(self.rt.paths, self.rt.config.id) or AgcSettingsFile()
        mine = {f: getattr(local, f) for f in SETTING_FIELDS}
        if local.no_tape_camera:
            mine["tape_camera"] = None
        return {
            "values": {f: getattr(self.cfg, f) for f in SETTING_FIELDS},
            "station": {f: getattr(base, f) for f in SETTING_FIELDS},
            "local": [
                f
                for f in SETTING_FIELDS
                if mine[f] is not None or (f == "tape_camera" and local.no_tape_camera)
            ],
            "cameras": [{"id": c.id, "driver": c.driver} for c in self.rt.config.cameras],
            "virtual_plc": self.cfg.virtual_plc,
            "server": self.server.status(),
            "mysql": self.mysql.status(),
        }

    def set_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        """Save this PC's values (a key with None = back to the station file) and apply them."""
        cur = load_agc_settings(self.rt.paths, self.rt.config.id) or AgcSettingsFile()
        upd: dict[str, Any] = {}
        for k, v in values.items():
            if k not in SETTING_FIELDS:
                raise ValueError(f"unknown AGC setting '{k}'")
            upd[k] = v.strip() or None if isinstance(v, str) else v
        if "tape_camera" in values:
            none = values["tape_camera"] == ""  # "" = no tape camera on this PC
            upd["tape_camera"] = None if none else upd["tape_camera"]
            upd["no_tape_camera"] = none
        new_local = AgcSettingsFile.model_validate({**cur.model_dump(), **upd})
        base = base_station(self.rt.paths, self.rt.config.id).agc or AgcStationConfig()
        new_cfg = new_local.apply(base)
        known = {c.id for c in self.rt.config.cameras}
        for cid in (new_cfg.camera, new_cfg.tape_camera):
            if cid is not None and cid not in known:
                raise ValueError(f"unknown camera '{cid}'")
        if new_cfg.camera == new_cfg.tape_camera:
            raise ValueError("the tape camera cannot be the inspection camera")
        moved = (new_cfg.plc_host, new_cfg.plc_port) != (self.cfg.plc_host, self.cfg.plc_port)
        if moved and self.controller.busy:
            raise AgcBusy("a tray is being inspected; try again when it has finished")
        save_agc_settings(self.rt.paths, self.rt.config.id, new_local)
        self.apply(new_cfg)
        return self.settings()

    def apply(self, new_cfg: AgcStationConfig) -> None:
        old, self.cfg = self.cfg, new_cfg
        self.rt.config = self.rt.config.model_copy(update={"agc": new_cfg})
        self.controller.pause_s = new_cfg.pause_ms / 1000
        self.hooks.on_shutdown = shutdown_pc if new_cfg.allow_shutdown else None
        if (new_cfg.plc_host, new_cfg.plc_port) != (old.plc_host, old.plc_port):
            self.server.stop()
            self.server = self._server()
            self.server.start()
            log.info("AGC Modbus server moved to %s:%s", new_cfg.plc_host, new_cfg.plc_port)
        if (new_cfg.mysql_database, new_cfg.mysql_table) != (old.mysql_database, old.mysql_table):
            self.reconfigure_mysql()
        self.rt.bus.publish("agc.settings")

    def reconfigure_mysql(self) -> None:
        """設定 → MySQL changed (login, on / off) or the database / table on 設定 → AGC."""
        self.mysql.reconfigure(
            self.rt.config.mysql.enabled, self.rt.mysql.creds, self.cfg.mysql_database, self.cfg.mysql_table
        )

    # -- the screens ----------------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        st = self.controller.status()
        return {
            **st,
            "camera": self.cfg.camera,
            "tape_camera": self.cfg.tape_camera,
            "server": self.server.status(),
            "mysql": self.mysql.status(),
            "parts": [
                {"id": p.id, "name": p.name.model_dump(), "plc_code": p.plc_code} for p in self._parts()
            ],
            "virtual_plc": self.cfg.virtual_plc,
        }

    def _parts(self) -> list[AgcPart]:
        try:
            return self.parts.all()
        except Exception as exc:  # a broken part file: shown, the rest still works
            log.warning("AGC part files: %s", exc)
            return []

    def adjust(self, ok_delta: int, ng_delta: int) -> dict[str, Any] | None:
        """+1 / -1 / +10 / -10 on the lot and today counters of the selected part (stored)."""
        part, lot = self._part_and_lot()
        self.store.adjust(part.result_part, lot, ok_delta, ng_delta, note="screen")
        return self._counters_changed()

    def reset_lot(self) -> dict[str, Any] | None:
        part, lot = self._part_and_lot()
        self.store.reset_lot(part.result_part, lot, note="screen")
        return self._counters_changed()

    def _part_and_lot(self) -> tuple[AgcPart, str]:
        part, lot = self.controller.part, self.controller.lot_serial.lot
        if part is None:
            raise LookupError("no part selected")
        if not lot:
            raise LookupError("no lot from the PLC yet")
        return part, lot

    def _counters_changed(self) -> dict[str, Any] | None:
        c = self.controller.counters()
        self.rt.bus.publish("agc.counters", counters=c)
        return c

    def registers(self) -> dict[str, Any]:
        """The PLC's words decoded and AIKENSA's answers (I/O page)."""
        snap = self.bank.snapshot()
        w = decode(snap, self.map)
        read = {}
        for name, v in self.map.read.model_dump().items():
            if v is None:
                continue
            read[name] = (
                snap.get(v, 0) if isinstance(v, int) else [snap.get(a, 0) for a in range(v[0], v[0] + v[1])]
            )
        return {
            "read": read,
            "write": {name: snap.get(a, 0) for name, a in self.map.write.model_dump().items()},
            "decoded": {
                "part_number": w.part_number,
                "lot": w.lot,
                "serial": w.serial,
                "instruction": w.instruction,
                "iv4_lot": w.iv4_lot,
            },
            "map": self.map.model_dump(),
            "ts": datetime.now().isoformat(timespec="milliseconds"),
        }

    def write_plc(self, words: dict[int, int]) -> None:
        """Virtual PLC (development stations with ``virtual_plc: true`` only): write words as the PLC
        would."""
        if not self.cfg.virtual_plc:
            raise PermissionError("only a station with agc.virtual_plc may write the PLC's words")
        writable = {a for a in range(self.map.size)} - set(self.map.write.model_dump().values())
        for a, v in words.items():
            if a not in writable:
                raise ValueError(f"register {a} is written by AIKENSA, not by the PLC")
            if not 0 <= v <= 0xFFFF:
                raise ValueError(f"register {a}: {v} is not a 16-bit word")
            self.bank.write(a, [v], source="sim")
