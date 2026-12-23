"""The AGC machine inside a running station (``StationRuntime.agc``, only when the station file has ``agc:``).

Owns the register bank, the Modbus TCP server, the cycle controller, the AGC results and the AGC MySQL sender,
and applies 設定 → AGC (``data/settings/<station>/agc.yaml``) live: a new address restarts the server (refused
while a tray is being inspected), everything else applies to the next instruction.
"""

from __future__ import annotations

import base64
import logging
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from aikensa.agc.class_names import by_id, linked_names, name_classes, named, unknown_classes, uses_ids
from aikensa.agc.controller import AgcController, AgcHooks
from aikensa.agc.modbus import ModbusServer, RegisterBank
from aikensa.agc.mysql import AgcMySql
from aikensa.agc.parts import CHECK_PHASES, AgcPart, AgcParts, Phase, load_part, save_part
from aikensa.agc.registers import RegisterMap, decode, encode_ascii, load_register_map, split_number
from aikensa.agc.store import AgcStore
from aikensa.agc.summary import production_summary
from aikensa.agc.tray import inspect_tray, tray_marker_images
from aikensa.domain.station import AgcSettingsFile, AgcStationConfig
from aikensa.imageio import encode_jpeg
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
    "no_part_wait_ms",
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
        self._model_info: dict[str, tuple[str, dict[int, str]]] = {}  # SHA-256 -> (task, class id -> name)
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
            no_part_wait_ms=self.cfg.no_part_wait_ms,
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
        name_classes(self.rt.paths.agc_parts_dir, self.rt.inspector.registry)  # older files list class ids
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
        """The models of the checks that run. Refused (the tray is NG with this reason): a model without a
        class the part names or of another kind, and a part that knows its classes only by id, because the
        Δx could be measured the wrong way round."""
        reg = self.rt.inspector.registry
        out = {name: reg.handle(name, ref) for name, ref in part.models.items() if self._used(part, name)}
        if ids := by_id(part):
            raise ValueError(f"the part file does not name the classes of: {', '.join(ids)}")
        for name, h in out.items():
            try:
                missing, kind = self._check_model(part, name, h.sha256)
            except Exception:  # a file that cannot be read: loading it says why
                continue
            if kind:
                raise ValueError(f"model {part.models[name].alias} is a {kind} model, not {h.task}")
            if missing:
                raise ValueError(f"model {part.models[name].alias} has no class {', '.join(missing)}")
        return out

    def _check_model(self, part: AgcPart, name: str, sha256: str) -> tuple[list[str], str | None]:
        """(the classes the part needs and the model does not have, its kind when it is not the one the part
        needs). Raises when the file cannot be read."""
        have = self._model_info.get(sha256)
        if have is None:
            info = self.rt.inspector.registry.info(sha256)
            names = {int(k): str(n) for k, n in info["names"].items()}
            have = self._model_info[sha256] = (str(info["task"]), names)
        task, names = have
        return unknown_classes(part, name, names), None if task == part.models[name].task else task

    @staticmethod
    def _used(part: AgcPart, name: str) -> bool:
        """Only the models of checks that run (a switched-off check's model need not be there)."""
        if name in (part.presence_model,) or (name == part.tray.model and part.tray.check):
            return True
        for ph in CHECK_PHASES:
            c = part.phase(ph)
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
        self.controller.no_part_wait_s = new_cfg.no_part_wait_ms / 1000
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
                {"id": p.id, "name": p.name.model_dump(), "plc_code": p.plc_code} for p in self.parts.all()
            ],
            "virtual_plc": self.cfg.virtual_plc,
        }

    def production_summary(
        self,
        day: str,
        now: datetime,
        idle_gap_s: float,
        reason_text: Callable[[str], Mapping[str, str | None]],
    ) -> dict[str, Any]:
        """The dashboard's numbers of a day (agc/summary.py)."""
        return production_summary(self.store, self.parts.all(), day, now, idle_gap_s, reason_text)

    def setup_steps(self) -> list[dict[str, Any]]:
        """セットアップ on an AGC station: the PLC (Modbus server), the AGC part files and their models,
        MySQL. Same shape as :func:`aikensa.runtime.setup_status.setup_status` steps."""

        def worst(items: list[dict[str, Any]]) -> str:
            sts = [i["status"] for i in items] or ["todo"]
            return "todo" if "todo" in sts else "warn" if "warn" in sts else "ok"

        def item(label: str, status: str, detail: str | None = None) -> dict[str, Any]:
            return {"label": label, "status": status, "detail": detail}

        srv = self.server.status()
        where = f"{srv['host']}:{srv['port']}"
        plc = [
            item(where, "ok" if srv["listening"] else "todo", srv["error"]),
            item("PLC", "ok" if srv["connected"] else "warn"),  # connects when the PLC runs
        ]
        parts: list[dict[str, Any]] = []
        files, bad = self.parts.read()
        parts += [item(f, "todo", why) for f, why in bad.items()]  # not used: the PLC gets NG for them
        reg = self.rt.inspector.registry
        for p in files:
            missing, broken, classes = [], [], len(by_id(p))
            for name, ref in p.models.items():
                if not self._used(p, name):
                    continue
                try:
                    sha = reg.handle(name, ref).sha256
                except Exception:
                    missing.append(name)
                    continue
                try:
                    unknown, kind = self._check_model(p, name, sha)
                    classes += len(unknown)
                    broken += [name] if kind else []
                except Exception:  # not a checkpoint, or damaged
                    broken.append(name)
            problem = bool(missing or broken or classes)
            it = item(p.id, "todo" if problem else "ok", f"PLC {p.plc_code}")
            if problem:  # shown as "未登録のモデル: …" in the screen's language
                it.update(code="models", missing=missing, broken=broken, classes=classes)
            parts.append(it)
        ms = self.mysql.status()
        db = f"{ms['database']}.{ms['table']}"
        my_state = {"ok": "ok", "disabled": "warn"}.get(ms["state"], "todo")
        mysql = [item(db, my_state, ms["last_error"] or ms["state"])]
        return [
            {"key": "plc", "status": worst(plc), "items": plc},
            {"key": "agc_parts", "status": worst(parts), "items": parts, "counts": None},
            {"key": "agc_mysql", "status": worst(mysql), "items": mysql},
        ]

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

    # -- part editor (品番・レシピ管理 on an AGC station) --------------------------------------------------
    def _part_file(self, part_id: str) -> Path:
        own = self.parts.folder / f"{part_id}.yaml"  # before a copy of it with another name
        for f in sorted(self.parts.files(), key=lambda f: f != own):
            try:
                if load_part(f).id == part_id:
                    return f
            except Exception:  # a broken file is not this part
                continue
        raise KeyError(f"AGC part {part_id!r} not found")

    def part_json(self, part_id: str) -> dict[str, Any]:
        return load_part(self._part_file(part_id)).model_dump(mode="json", by_alias=True)

    def save_part(self, part_id: str, body: dict[str, Any], note: str = "") -> dict[str, Any]:
        """Replace a part file after checking it; the old file is kept in data/agc/part_history/<id>/. The id
        cannot change; the PLC number must stay unique. The next tray uses the new file."""
        part = AgcPart.model_validate(body)
        if part.id != part_id:
            raise ValueError("the part id cannot be changed here")
        for ph in CHECK_PHASES:
            c = part.phase(ph).center
            if c is not None and c.enabled and part.models[c.model].task != "classify":
                kind = part.models[c.model].task
                raise ValueError(f"the centre check needs a classifier, '{c.model}' is a {kind} model")
        others = [p for p in self.parts.all() if p.id != part_id]
        if any(p.plc_code == part.plc_code for p in others):
            raise ValueError(f"PLC part number {part.plc_code} is used by another part")
        f = self._part_file(part_id)
        hist = self.rt.paths.agc_parts_dir.parent / "part_history" / part_id
        hist.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")  # two saves in one second keep both
        shutil.copy2(f, hist / f"{stamp}.yaml")
        save_part(f, part)
        log.info("AGC part %s saved (backup %s)%s", part_id, stamp, f": {note}" if note else "")
        self.controller.poke()  # the selected part is read again
        self.rt.bus.publish("agc.part_saved", part=part_id)
        return self.part_json(part_id)

    def part_history(self, part_id: str) -> list[str]:
        hist = self.rt.paths.agc_parts_dir.parent / "part_history" / part_id
        return sorted((p.stem for p in hist.glob("*.yaml")), reverse=True) if hist.is_dir() else []

    def restore_part(self, part_id: str, stamp: str) -> dict[str, Any]:
        f = self.rt.paths.agc_parts_dir.parent / "part_history" / part_id / f"{stamp}.yaml"
        if not f.is_file() or not stamp.replace("_", "").isdigit():
            raise KeyError(f"no saved version {stamp} of {part_id}")
        old = load_part(f)
        if uses_ids(old):  # a version from before the classes had names: of the models linked then
            when = datetime.fromtimestamp(f.stat().st_mtime)
            old = named(old, linked_names(self.rt.inspector.registry, when))
        return self.save_part(part_id, old.model_dump(mode="json", by_alias=True), note=f"back to {stamp}")

    def frame_jpeg(self, width: int = 1536) -> tuple[bytes, tuple[int, int]]:
        """A fresh frame of the inspection camera (the editor draws the positions on it) and its full size."""
        img = self._grab()
        h, w = img.shape[:2]
        return encode_jpeg(img, 85, width), (w, h)

    def test_part(self, body: dict[str, Any], phase: Phase) -> dict[str, Any]:
        """Inspect a fresh frame with the part as edited (not saved): result + pictures. Nothing is stored,
        nothing is written to the PLC; refused while a tray is inspected."""
        part = AgcPart.model_validate(body)
        if self.controller.busy:
            raise AgcBusy("a tray is being inspected; try again when it has finished")
        frame = self._grab()
        models = self._models(part)
        code = {"set": 1, "tape": 2, "reinspection": 3}[phase]
        t0 = time.monotonic()
        with self.rt.gpu.inspection():
            tray = inspect_tray(frame, part, phase, code, models, self.rt.inspector.backend)
        b64 = lambda img, w: base64.b64encode(encode_jpeg(img, 85, w)).decode()  # noqa: E731
        return {
            "result": tray.to_json(),
            "duration_ms": round((time.monotonic() - t0) * 1000, 1),
            "strips": [b64(a, 1701) for a in tray.annotated],
            "markers": [b64(m, 256) for m in tray_marker_images(frame, part)],
        }

    def write_plc_fields(self, fields: dict[str, Any]) -> None:
        """Virtual PLC by meaning (the I/O page): part number, lot / serial as shown on the screens, IV4
        words, instruction. Only the keys given are written."""
        r = self.map.read
        words: dict[int, int] = {}
        if fields.get("part_number") is not None:
            words[r.part_number] = int(fields["part_number"])
        if fields.get("lot") is not None:
            prefix, back, front = split_number(fields["lot"])
            for i, w in enumerate(encode_ascii(prefix, r.lot_ascii[1])):
                words[r.lot_ascii[0] + i] = w
            words[r.lot_back], words[r.lot_front] = back, front
        if fields.get("serial") is not None:
            _, back, front = split_number(fields["serial"])
            words[r.serial_back], words[r.serial_front] = back, front
        for key, addr in (("iv4_ok", r.iv4_ok), ("iv4_ng", r.iv4_ng), ("instruction", r.instruction)):
            if fields.get(key) is not None:
                words[addr] = int(fields[key])
        self.write_plc(words)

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
