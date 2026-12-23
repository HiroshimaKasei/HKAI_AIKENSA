"""AGC machine (branch agc): PLC registers, Modbus server, the position check, trays, results, the cycle."""

from __future__ import annotations

import itertools
import os
import socket
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

from aikensa.agc.check import (
    best_points,
    check_strip,
    crop_vertical,
    end_tiles,
    sliding_windows,
)
from aikensa.agc.class_names import by_id, name_classes, unknown_classes
from aikensa.agc.controller import AgcController, AgcHooks
from aikensa.agc.legacy import legacy_models, legacy_parts
from aikensa.agc.modbus import ModbusServer, RegisterBank
from aikensa.agc.parts import AgcPart, AgcParts, load_part, save_part
from aikensa.agc.registers import (
    LotSerial,
    ascii_words,
    decode,
    load_register_map,
    position_word,
    word_positions,
)
from aikensa.agc.store import AgcStore, parts_per_hour
from aikensa.agc.tray import inspect_tray, position_strips
from aikensa.engine.types import Detection
from aikensa.inference.backend import ClassProbs, FakeBackend, ModelHandle, PoseInstance

REPO = Path(__file__).resolve().parents[2]
LEGACY = Path(__file__).parent / "fixtures" / "agc_legacy"
REGMAP = load_register_map(REPO / "config" / "agc" / "registers.yaml")
R, W = REGMAP.read, REGMAP.write


# -- helpers ---------------------------------------------------------------------------------------------
def words_of(text: str) -> list[int]:
    """ASCII text -> PLC words, low byte first (the inverse of ascii_words)."""
    b = text.encode("ascii") + b"\0"
    b += b"\0" * (len(b) % 2)
    return [b[i] | (b[i + 1] << 8) for i in range(0, len(b), 2)]


def legacy_word(bits: list[int]) -> int:
    """The legacy encoding: list_to_16bit_int(list(reversed(bits)))."""
    full = [0] * (16 - len(bits)) + list(reversed(bits))
    return int("".join(str(b) for b in full), 2)


def pose(cls: int, x: float, y: float = 50.0, conf: float = 0.9) -> PoseInstance:
    det = Detection(x - 5, y - 5, x + 5, y + 5, cls, str(cls), conf, x, y)
    return PoseInstance(det, np.array([[x, y, conf]], dtype=float))


def probs(cls: int, n: int = 2) -> ClassProbs:
    p = [0.05] * n
    p[cls] = 0.95
    return ClassProbs([str(i) for i in range(n)], p)


def handles(part: AgcPart) -> dict[str, ModelHandle]:
    return {
        k: ModelHandle(k, Path(f"{k}.pt"), "0" * 64, ref.task if k != "tape_center" else "classify")
        for k, ref in part.models.items()
    }


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def parts() -> list[AgcPart]:
    return legacy_parts(LEGACY)


@pytest.fixture
def j30lh(parts: list[AgcPart]) -> AgcPart:
    return next(p for p in parts if p.id == "AGC_J30LH")


# -- registers -------------------------------------------------------------------------------------------
def test_register_map_loads_and_no_address_is_written_by_both() -> None:
    assert R.part_number == 50 and R.instruction == 100 and W.state == 164
    assert R.lot_ascii == (52, 8)


def test_ascii_words_like_the_legacy() -> None:
    assert ascii_words([21321]) == "IS"  # the legacy docstring's example (0x5349)
    assert ascii_words(words_of("ISSKG,")) == "ISSKG,"
    assert ascii_words([0x4241, 0x0043, 0x4545]) == "ABC"  # NUL ends the text


def test_lot_and_serial_in_the_legacy_db_format() -> None:
    regs = {a: v for a, v in zip(range(52, 60), words_of("ISSKG,"), strict=False)}
    regs |= {R.lot_front: 33937, R.lot_back: 0, R.serial_front: 41065, R.serial_back: 1, R.part_number: 1}
    w = decode(regs, REGMAP)
    assert w.lot == "ISSKG,0000033937"  # a row of the legacy agc_database_results.db
    assert w.serial == "0000141065"
    ls = LotSerial()
    assert ls.update(w)
    empty = decode({R.part_number: 1}, REGMAP)  # the PLC cleared lot and serial: the last valid ones stay
    assert empty.lot_empty and empty.serial_empty
    assert not ls.update(empty)
    assert (ls.lot, ls.serial) == ("ISSKG,0000033937", "0000141065")


def test_iv4_lot_is_exactly_the_legacy_words() -> None:
    w = decode({52: 22089, 53: 52}, REGMAP)
    assert w.lot_prefix == "IV4" and w.iv4_lot
    assert not decode({52: 22089, 53: 0x3534}, REGMAP).iv4_lot  # "IV45": not the legacy words


def test_position_words_match_the_legacy_encoding() -> None:
    for bits in itertools.product([0, 1], repeat=5):
        assert position_word(list(bits)) == legacy_word(list(bits))
        assert word_positions(position_word(list(bits))) == [bool(b) for b in bits]
    assert position_word([1, 0, 0, 0, 0]) == 1  # position 1 = bit 0


# -- Modbus ------------------------------------------------------------------------------------------------
def test_modbus_server_serves_the_bank_at_the_plcs_addresses() -> None:
    from pymodbus.client import ModbusTcpClient

    bank = RegisterBank()
    seen: list[tuple[int, str]] = []
    bank.subscribe(lambda snap, src: seen.append((snap[R.instruction], src)))
    port = free_port()
    srv = ModbusServer(bank, "127.0.0.1", port, retry_s=0.2)
    srv.start()
    try:
        for _ in range(100):
            if srv.listening:
                break
            time.sleep(0.05)
        assert srv.listening
        c = ModbusTcpClient("127.0.0.1", port=port)
        assert c.connect()
        c.write_registers(R.part_number, [4])
        c.write_register(R.instruction, 2)
        assert bank.read(R.part_number) == [4] and bank.read(R.instruction) == [2]
        bank.write(W.state, [2])
        assert c.read_holding_registers(W.state, count=1).registers == [2]
        assert c.read_holding_registers(bank.size - 1, count=5).isError()  # outside the bank
        assert srv.status()["connected"]
        c.close()
        assert (2, "plc") in seen and (2, "aikensa") in seen
    finally:
        srv.stop()
    assert not srv.listening


def test_a_taken_port_is_reported_and_retried() -> None:
    port = free_port()
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
        s.listen()
        srv = ModbusServer(RegisterBank(), "127.0.0.1", port, retry_s=0.1)
        srv.start()
        try:
            for _ in range(100):
                if srv.last_error:
                    break
                time.sleep(0.05)
            assert srv.last_error and not srv.listening
        finally:
            srv.stop()


# -- geometry of the check (legacy helpers) ----------------------------------------------------------------
def test_vertical_band_is_not_cut_from_a_legacy_strip() -> None:
    img = np.zeros((109, 1701, 3), np.uint8)
    assert crop_vertical(img, False, True, 128, True)[0].shape[0] == 109  # 128 >= 109: legacy never cut
    band, y0 = crop_vertical(img, True, True, 40, True)  # from_bottom wins over from_top
    assert band.shape[0] == 40 and y0 == 69
    assert crop_vertical(img, True, False, 40, True)[1] == 0
    assert crop_vertical(img, False, False, 40, True)[0].shape[0] == 54  # top half


def test_end_tiles_and_windows_like_the_legacy() -> None:
    assert end_tiles(1701, 109, 256, 256) == ((0, 0, 256, 109), (1445, 0, 256, 109))
    assert end_tiles(300, 10, 256, 256) == ((0, 0, 150, 10), (150, 0, 150, 10))  # shrunk to fit
    wins = sliding_windows(1189, 128, 0)
    assert wins[0] == (0, 128) and wins[-1] == (1189 - 128, 128) and len(wins) == 10


def test_best_points_unpad_clamp_and_pick_by_keypoint_confidence() -> None:
    found = [pose(0, 30, conf=0.5), pose(0, 60, conf=0.8), pose(1, 500, conf=0.9), pose(1, 20, conf=0.1)]
    pts = best_points(found, offset=(100, 0), pad=(0, 0, 10, 0), tile_wh=(256, 109), min_conf=0.2)
    assert pts[0] == (150.0, 50.0)  # 60 - pad 10 + offset 100
    assert pts[1] == (356.0, 50.0)  # 500 - 10 + 100 = 590, clamped to the tile (100 + 256)


# -- one strip -------------------------------------------------------------------------------------------
def test_strip_ok_ng_missing_and_off(j30lh: AgcPart) -> None:
    strip = np.zeros((109, 1701, 3), np.uint8)
    h = handles(j30lh)
    cfg = j30lh.tape  # left on (5..40), right and centre off: the legacy production settings
    be = FakeBackend(poses={"tape_left": [pose(0, 100), pose(1, 120)]})
    res = check_strip(strip, cfg, h, be)
    assert res.ok and res.left.state == "ok" and res.left.dx == 20
    assert res.right.state == "off" and res.center is None
    assert [c["model"] for c in be.calls] == ["tape_left"]  # nothing runs for a check that is off
    assert be.calls[0]["max_det"] == 2 and be.calls[0]["imgsz"] == 384
    assert res.annotated is not None and res.annotated.shape == strip.shape

    be = FakeBackend(poses={"tape_left": [pose(0, 100), pose(1, 160)]})
    res = check_strip(strip, cfg, h, be)
    assert not res.ok and res.left.state == "ng"

    be = FakeBackend(poses={"tape_left": [pose(0, 100)]})
    res = check_strip(strip, cfg, h, be)
    assert not res.ok and res.left.state == "missing"


def test_centre_tiles_must_all_be_the_ok_class(j30lh: AgcPart) -> None:
    strip = np.zeros((109, 1701, 3), np.uint8)
    cfg = j30lh.tape.model_copy(deep=True)
    assert cfg.center is not None
    cfg.center.enabled = True
    h = handles(j30lh)
    left = [pose(0, 100), pose(1, 120)]
    be = FakeBackend(poses={"tape_left": left}, classes={"tape_center": probs(0)})
    res = check_strip(strip, cfg, h, be)
    assert res.ok and res.center and all(t.ok for t in res.center)
    n = len(res.center)
    be = FakeBackend(poses={"tape_left": left}, classes={"tape_center": [probs(0)] * (n - 1) + [probs(1)]})
    res = check_strip(strip, cfg, h, be)
    assert not res.ok and res.center and not res.center[-1].ok

    h["tape_center"] = ModelHandle("tape_center", Path("c.pt"), "0" * 64, "detect")  # what the legacy had
    with pytest.raises(ValueError, match="classifier"):
        check_strip(strip, cfg, h, be)


class FakeRegistry:
    """The class names per alias, now and (``old``) before a new model was linked."""

    def __init__(self, new: dict[str, dict[int, str]], old: dict[str, dict[int, str]] | None = None) -> None:
        self.new, self.old, self.since = new, old, datetime.now()

    def alias_detail(self, alias: str) -> dict[str, Any]:
        if alias not in self.new:
            raise KeyError(alias)
        first = {"since": (self.since - timedelta(days=1)).isoformat()} if self.old is not None else None
        return {"since": self.since.isoformat(), "history": [first] if first else []}

    def linked_at(self, alias: str, when: datetime, imported: timedelta) -> str:
        return f"old {alias}" if self.old is not None and when < self.since else f"new {alias}"

    def info(self, sha: str) -> dict[str, Any]:
        which, alias = sha.split(" ", 1)
        return {"names": (self.old if which == "old" else self.new)[alias]}  # type: ignore[index]


def test_model_classes_go_by_name_not_by_id(j30lh: AgcPart) -> None:
    strip = np.zeros((109, 1701, 3), np.uint8)
    cfg = j30lh.tape.model_copy(deep=True)  # left Δx 5..40
    cfg.left.classes = ("WS", "MARKER")

    def dx(first: tuple[int, str, float], second: tuple[int, str, float]) -> float | None:
        found = []
        for cls, name, x in (first, second):
            det = Detection(x - 5, 45, x + 5, 55, cls, name, 0.9, x, 50)
            found.append(PoseInstance(det, np.array([[x, 50, 0.9]])))
        return check_strip(strip, cfg, handles(j30lh), FakeBackend(poses={"tape_left": found})).left.dx

    assert dx((0, "WS", 100), (1, "MARKER", 120)) == 20
    assert dx((0, "MARKER", 120), (1, "WS", 100)) == 20  # trained with the classes the other way round
    assert dx((0, "WS", 100), (1, "other", 120)) is None  # a class the part does not know is not the marker


def test_part_files_with_class_ids_get_the_names(parts: list[AgcPart], tmp_path: Path) -> None:
    folder = tmp_path / "agc" / "parts"
    part = parts[0]
    save_part(folder / f"{part.id}.yaml", part)
    old = {str(r.alias): {0: "WS", 1: "MARKER"} for r in part.models.values()} | {
        str(part.models["tape_right"].alias): {0: "MARKER", 1: "WS"},  # as the legacy J59J models are
        str(part.models["exist"].alias): {0: "ari", 1: "nashi"},
    }
    new = {a: dict(enumerate(reversed(x.values()))) for a, x in old.items()}
    os.utime(folder / f"{part.id}.yaml", (time.time() - 60, time.time() - 60))
    reg = FakeRegistry(new, old)  # another order was linked after the ids were written
    assert name_classes(folder, reg) == [part.id]
    p = load_part(folder / f"{part.id}.yaml")
    assert p.set.left.classes == p.tape.left.classes == ("WS", "MARKER")
    assert p.tape.right.classes == ("MARKER", "WS")  # the sign of its Δx stays what it was
    assert p.absent_class == "nashi"
    kept = list((tmp_path / "agc" / "part_history" / part.id / "class-ids").glob("*.yaml"))
    assert len(kept) == 1 and load_part(kept[0]) == part
    assert name_classes(folder, reg) == []  # once
    assert unknown_classes(p, "tape_left", {0: "WS", 1: "HOLE"}) == ["MARKER"]
    assert unknown_classes(p, "tape_right", {0: "x"}) == []  # that check is off

    f = folder / f"{part.id}.yaml"
    save_part(f, part)
    assert name_classes(folder, FakeRegistry({})) == []  # the models are not here: the ids stay
    assert load_part(f) == part
    # the first model came long after the file: its order of the classes is not the one the ids mean
    os.utime(f, (time.time() - 86400, time.time() - 86400))
    assert name_classes(folder, FakeRegistry(new)) == [] and load_part(f) == part
    assert by_id(part) == ["exist", "set_left", "tape_left"]  # the checks that run: refused by the machine
    assert by_id(p) == []


def test_centre_and_marker_classes_do_not_go_by_id_either(j30lh: AgcPart) -> None:
    strip = np.zeros((109, 1701, 3), np.uint8)
    part = j30lh.model_copy(deep=True)
    assert part.tape.center is not None
    part.models["tape_center"].task = "classify"
    part.tape.center.enabled, part.tape.center.ok_class = True, "OK"
    ends = [pose(0, 100), pose(1, 120)]
    for names, top, good in ((["OK", "NG"], 1, False), (["NG", "OK"], 1, True), (["NG", "OK"], 0, False)):
        p = [0.1, 0.1]
        p[top] = 0.9
        be = FakeBackend(
            poses={"tape_left": ends},
            classes={"tape_center": lambda imgs, names=names, p=p, **_kw: [ClassProbs(names, p)] * len(imgs)},
        )
        assert check_strip(strip, part.tape, handles(part), be).ok is good
    assert unknown_classes(part, "tape_center", {0: "NG", 1: "good"}) == ["OK"]

    # a marker model trained again with m_10: class id 2 is m_10 now, m_2 is still marker 2
    part.tray.check, part.tray.expected_ids = True, (2, 2)
    names = ["m_0", "m_1", "m_10", "m_2"]
    be = FakeBackend(
        poses={"set_left": ends},
        classes={
            "exist": probs(0),
            "tray": lambda imgs, **_kw: [ClassProbs(names, [0.0, 0.0, 0.1, 0.9])] * len(imgs),
        },
    )
    frame = np.full((2048, 3072, 3), 90, np.uint8)
    part.tape.center.enabled = False
    tray = inspect_tray(frame, part, "set", 1, handles(part), be)
    assert tray.markers == (2, 2) and tray.pallet_error == 0


# -- a tray -------------------------------------------------------------------------------------------
def test_tray_words_absent_positions_and_pallet_error(j30lh: AgcPart) -> None:
    frame = np.full((2048, 3072, 3), 90, np.uint8)
    strips = position_strips(frame, j30lh)
    assert len(strips) == 5 and strips[0].shape == (109, 1701, 3)
    presence = [probs(0), probs(1), probs(0), probs(0), probs(0)]  # position 2: no part (class 1 = nashi)
    calls = iter(range(100))

    def poses(_img: Any, **_kw: Any) -> list[PoseInstance]:
        i = next(calls)
        return [pose(0, 100), pose(1, 120 if i != 2 else 300)]  # the 3rd strip checked (position 4) is NG

    be = FakeBackend(poses={"set_left": poses}, classes={"exist": lambda imgs, **kw: [presence.pop(0)]})
    tray = inspect_tray(frame, j30lh, "set", 1, handles(j30lh), be)
    assert [p.state for p in tray.positions] == ["ok", "absent", "ok", "ng", "ok"]
    assert (tray.absent_word, tray.ok_word, tray.ng_word) == (0b00010, 0b10101, 0b01000)
    assert (tray.ok_count, tray.ng_count, tray.pallet_error) == (3, 1, 0)

    part = j30lh.model_copy(deep=True)
    part.absent_class = "0"  # by name (probs() names its classes 0, 1, …)
    be = FakeBackend(classes={"exist": probs(0)})
    assert inspect_tray(frame, part, "set", 1, handles(part), be).absent_word == 0b11111

    part = j30lh.model_copy(deep=True)
    part.tray.check = True  # expected (0, 1); the markers read (3, 1): mismatch -> error of instruction 3
    be = FakeBackend(
        poses={"tape_left": [pose(0, 100), pose(1, 120)]},
        classes={"exist": probs(0), "tray": lambda imgs, **kw: [probs(3, 8)] * len(imgs)},
    )
    tray = inspect_tray(frame, part, "reinspection", 3, handles(part), be)
    assert tray.markers == (3, 3) and tray.pallet_error == part.tray.mismatch_error[3]


# -- results -------------------------------------------------------------------------------------------
def test_counts_replace_per_serial_and_counters(tmp_path: Path) -> None:
    s = AgcStore(tmp_path / "r.db")
    t = datetime(2026, 12, 21, 9, 0, 0)
    s.put_counts(8, "LOT1", "S1", 5, 0, "123", t)
    s.put_counts(8, "LOT1", "S2", 4, 1, "123", t + timedelta(minutes=1))
    s.put_counts(8, "LOT1", "S2", 5, 0, "123", t + timedelta(minutes=2))  # same serial again: replaced
    s.put_counts(8, "LOT2", "S3", 3, 2, "123", t + timedelta(minutes=3))
    s.put_counts(7, "LOT9", "S4", 5, 0, "123", t + timedelta(minutes=4))
    c = s.counters(8, "LOT1", t.date())
    assert c.lot_counts.to_json() == {"ok": 10, "ng": 0} and c.today.to_json() == {"ok": 13, "ng": 2}
    s.adjust(8, "LOT1", 1, 10, now=t)
    s.reset_lot(8, "LOT1", now=t)
    c = s.counters(8, "LOT1", t.date())
    assert c.lot_counts.to_json() == {"ok": 0, "ng": 0} and c.today.to_json() == {"ok": 14, "ng": 12}
    assert s.today_total([5, 6, 7, 8], t.date()) == 20
    assert len(s.pending()) == 5  # the replaced row went to MySQL twice: ON DUPLICATE KEY UPDATE there
    assert s.pending()[0][1] == {
        "partName": 8,
        "lotNumber": "LOT1",
        "serialNumber": "S1",
        "ok_add": 5,
        "ng_add": 0,
        "timestamp": "2026-12-21 09:00:00",
        "kensainName": "123",
    }


def test_parts_per_hour_takes_breaks_out() -> None:
    t = datetime(2026, 12, 21, 8, 0)
    assert parts_per_hour([], 10) == 0.0
    assert parts_per_hour([(t, "A")], 5) == 300.0  # one row: a minute at least
    rows = [
        (t, "A"),
        (t + timedelta(minutes=10), "A"),
        (t + timedelta(minutes=70), "A"),
        (t + timedelta(minutes=200), "B"),
    ]
    # 10 min + intra-lot break (3 min) + cross-lot break (5 min) = 18 min
    assert parts_per_hour(rows, 36) == pytest.approx(120.0)


def test_legacy_results_db_is_imported(tmp_path: Path) -> None:
    legacy = tmp_path / "agc_database_results.db"
    db = sqlite3.connect(legacy)
    db.execute(
        "CREATE TABLE inspection_results (id INTEGER PRIMARY KEY, partName INT, lotNumber TEXT,"
        " serialNumber TEXT, ok_add INT, ng_add INT, timestamp TEXT, kensainName TEXT)"
    )
    today = date.today().isoformat()
    db.executemany(
        "INSERT INTO inspection_results (partName, lotNumber, serialNumber, ok_add, ng_add, timestamp,"
        " kensainName) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(6, "L", "1", 5, 0, f"{today} 08:00:00", ""), (6, "L", "2", 4, 1, f"{today} 08:01:00", None)],
    )
    db.commit()
    db.close()
    s = AgcStore(tmp_path / "new.db")
    assert s.import_legacy(legacy) == {"read": 2, "added": 2}
    assert s.import_legacy(legacy) == {"read": 2, "added": 0}
    assert s.counters(6, "L").lot_counts.to_json() == {"ok": 9, "ng": 1}
    assert s.pending() == []  # the legacy app sent those itself


# -- legacy import ----------------------------------------------------------------------------------------
def test_legacy_parts(parts: list[AgcPart], tmp_path: Path) -> None:
    assert [(p.id, p.plc_code, p.result_part) for p in parts] == [
        ("AGC_J59JRH", 1, 5),
        ("AGC_J59JLH", 2, 6),
        ("AGC_J30RH", 3, 7),
        ("AGC_J30LH", 4, 8),
    ]
    p = parts[3]
    assert p.name.ja == "AG 910931 LH"
    assert p.positions[0] == ((180, 384), (180, 601), (2880, 599), (2880, 373))
    # the legacy defaults ran these "bypassed" (forced OK): here they are off
    assert p.set.left.enabled and not p.set.right.enabled
    assert p.tape.left.enabled and not p.tape.right.enabled and p.tape.center and not p.tape.center.enabled
    assert p.tape.persist_counts and p.tape.iv4_bypass and not p.reinspection.persist_counts
    # re-inspection = the tape checks exactly (the legacy copy said right Δx [-28, 1]: not taken)
    assert p.phase("reinspection") is p.tape and p.tape.left.dx_range == (5.0, 40.0)
    assert p.tape.right.dx_range == (-28.0, 0.0) and not p.counts("reinspection") and p.counts("tape")
    assert not p.tray.check and p.tray.mismatch_error == {1: 0, 2: 0, 3: 1}  # `skip_expected_id_check: tue`
    assert p.set.presence_imgsz is None and p.tape.presence_imgsz == 512
    assert p.models["tape_center"].task == "detect"
    for q in parts:
        save_part(tmp_path / f"{q.id}.yaml", q)
    lib = AgcParts(tmp_path)
    assert lib.by_code(4) == p and lib.get("AGC_J59JRH").plc_code == 1 and lib.by_code(9) is None
    assert legacy_models(LEGACY, parts) == []  # the fixture has no checkpoints


# -- the cycle --------------------------------------------------------------------------------------------
class Events:
    def __init__(self) -> None:
        self.items: list[tuple[str, dict[str, Any]]] = []

    def publish(self, type_: str, **data: Any) -> None:
        self.items.append((type_, data))

    def types(self) -> list[str]:
        return [t for t, _ in self.items]


@pytest.fixture
def cycle(tmp_path: Path, parts: list[AgcPart]) -> dict[str, Any]:
    folder = tmp_path / "parts"
    for p in parts:
        save_part(folder / f"{p.id}.yaml", p)
    bank = RegisterBank()
    writes: list[tuple[int, int]] = []
    state = {"fail": False, "grabs": 0}

    def on_write(snap: dict[int, int], src: str) -> None:
        if src == "aikensa":
            writes.append((W.state, snap[W.state]))

    bank.subscribe(on_write)

    def grab() -> np.ndarray:
        state["grabs"] += 1
        if state["fail"]:
            raise RuntimeError("no frame from cam1")
        return np.full((2048, 3072, 3), 80, np.uint8)

    good = [pose(0, 100), pose(1, 120)]
    backend = FakeBackend(
        poses={k: good for k in ("set_left", "set_right", "tape_left", "tape_right")},
        classes={"exist": lambda imgs, **kw: [probs(0)] * len(imgs)},
    )
    events = Events()
    store = AgcStore(tmp_path / "r.db")
    hooks = AgcHooks(grab=grab, models=handles, backend=lambda: backend, inspector=lambda: "4711")
    ctl = AgcController(bank, REGMAP, AgcParts(folder), store, hooks, events, tmp_path / "images", pause_ms=0)
    return {
        "ctl": ctl,
        "bank": bank,
        "events": events,
        "store": store,
        "state": state,
        "backend": backend,
        "writes": writes,
        "hooks": hooks,
    }


def plc(bank: RegisterBank, **regs: int) -> None:
    for name, v in regs.items():
        bank.write(getattr(R, name), [v], source="plc")


def put_lot(bank: RegisterBank, lot: str, front: int, serial: int) -> None:
    bank.write(R.lot_ascii[0], words_of(lot), source="plc")
    plc(bank, lot_front=front, serial_front=serial)


def test_cycle_set_tape_idle(cycle: dict[str, Any], tmp_path: Path) -> None:
    ctl, bank, ev, store = cycle["ctl"], cycle["bank"], cycle["events"], cycle["store"]
    put_lot(bank, "ISSKG,", 33937, 41065)
    plc(bank, part_number=4, instruction=1)
    ctl.step()
    assert ctl.part and ctl.part.id == "AGC_J30LH"
    assert bank.read(W.set_ok) == [0b11111] and bank.read(W.set_ng) == [0] and bank.read(W.state) == [1]
    assert bank.read(W.serial_front) == [41065]
    assert ctl.statuses == ["set_ok"] * 5
    assert store.counters(8, ctl.lot_serial.lot).lot_counts.ok == 0  # SET is not counted
    ctl.step()  # the same instruction again: nothing
    assert cycle["state"]["grabs"] == 1

    plc(bank, instruction=2)
    ctl.step()
    assert bank.read(W.tape_ok) == [0b11111] and bank.read(W.state) == [2]
    c = store.counters(8, "ISSKG,0000033937")
    assert c.lot_counts.ok == 5 and c.today.ok == 5
    assert ev.types().count("agc.result") == 2
    saved = list((tmp_path / "images").rglob("*.jpg"))
    assert len(saved) == 20  # 5 positions x nama / kekka x 2 phases

    plc(bank, instruction=0)
    ctl.step()
    assert bank.read(W.state) == [0] and bank.read(W.set_ok) == [0] and bank.read(W.tape_ok) == [0]
    assert ctl.statuses == [None] * 5
    states = [v for a, v in cycle["writes"] if a == W.state]
    assert states[-1] == 0

    plc(bank, instruction=1)  # 0 -> 1 again: a new tray
    ctl.step()
    assert cycle["state"]["grabs"] == 3
    runs = store.recent_runs()
    assert [r["phase"] for r in runs] == ["set", "tape", "set"] and runs[0]["inspector"] == "4711"


def test_state_word_comes_after_the_result_words(cycle: dict[str, Any]) -> None:
    ctl, bank = cycle["ctl"], cycle["bank"]
    order: list[int] = []
    bank.subscribe(lambda snap, src: order.append(snap[W.state]) if src == "aikensa" else None)
    plc(bank, part_number=1, instruction=1)
    ctl.step()
    first_state = order.index(1)
    assert first_state == len(order) - 1  # the state write was the last change


def test_iv4_lot_takes_the_sensor_words_and_is_not_counted(cycle: dict[str, Any]) -> None:
    ctl, bank, store = cycle["ctl"], cycle["bank"], cycle["store"]
    bank.write(R.lot_ascii[0], [22089, 52], source="plc")
    plc(bank, part_number=2, serial_front=7, iv4_ok=0b10111, iv4_ng=0b01000, instruction=2)
    ctl.step()
    assert (
        bank.read(W.tape_ok) == [0b10111] and bank.read(W.tape_ng) == [0b01000] and bank.read(W.state) == [2]
    )
    assert cycle["state"]["grabs"] == 0
    assert store.counters(6, ctl.lot_serial.lot).lot_counts.ok == 0
    assert store.recent_runs()[0]["source"] == "iv4"
    assert ctl.statuses == ["tape_ok", "tape_ok", "tape_ok", "tape_ng", "tape_ok"]  # shown on the screen


def test_reinspection_is_not_counted(cycle: dict[str, Any]) -> None:
    ctl, bank, store = cycle["ctl"], cycle["bank"], cycle["store"]
    put_lot(bank, "AB", 1, 2)
    plc(bank, part_number=3, instruction=3)
    ctl.step()
    assert bank.read(W.state) == [2] and bank.read(W.tape_ok) == [0b11111]
    assert store.counters(7, ctl.lot_serial.lot).lot_counts.ok == 0


def test_old_part_file_reinspection_copy_is_dropped(parts: list[AgcPart], tmp_path: Path) -> None:
    """A part file from before 2026-12-21 (a full copy of the checks under reinspection) loads; its copy is
    dropped, the tape checks are used, and saving writes only persist_counts."""
    body = parts[3].model_dump(mode="json", by_alias=True)
    drifted = {**body["tape"], "persist_counts": True}
    drifted["right"] = {**drifted["right"], "dx_range": [-28, 1]}
    body["reinspection"] = drifted
    f = tmp_path / "old.yaml"
    f.write_text(yaml.safe_dump(body), encoding="utf-8")
    p = load_part(f)
    assert p.reinspection.persist_counts and p.phase("reinspection").right.dx_range == (-28.0, 0.0)
    save_part(f, p)
    assert yaml.safe_load(f.read_text(encoding="utf-8"))["reinspection"] == {"persist_counts": True}


def test_instruction_waits_for_a_part(cycle: dict[str, Any]) -> None:
    ctl, bank = cycle["ctl"], cycle["bank"]
    ctl.no_part_wait_s = 60  # the part number comes within the wait
    plc(bank, part_number=9, instruction=1)  # unknown part number: no part
    ctl.step()
    assert ctl.part is None and bank.read(W.state) == [0] and cycle["state"]["grabs"] == 0
    plc(bank, part_number=0)  # 0 keeps the last (none)
    ctl.step()
    assert ctl.part is None and bank.read(W.state) == [0]
    plc(bank, part_number=2)
    ctl.step()
    assert ctl.part and ctl.part.id == "AGC_J59JLH" and bank.read(W.state) == [1]
    plc(bank, part_number=0)  # 0 keeps J59J LH
    ctl.step()
    assert ctl.part and ctl.part.id == "AGC_J59JLH"


def test_failed_inspection_answers_all_ng_once(cycle: dict[str, Any]) -> None:
    """The PLC always gets an answer: a failed inspection = every position NG, state written; stored as an
    error run, not counted, nothing to MySQL; not retried."""
    ctl, bank, ev, store = cycle["ctl"], cycle["bank"], cycle["events"], cycle["store"]
    put_lot(bank, "AB", 1, 2)
    cycle["state"]["fail"] = True
    plc(bank, part_number=1, instruction=1)
    ctl.step()
    ctl.step()
    assert bank.read(W.state) == [1] and bank.read(W.set_ng) == [0b11111]
    assert (
        bank.read(W.set_ok) == [0] and bank.read(W.set_partexist) == [0] and bank.read(W.pallet_error) == [0]
    )
    assert bank.read(W.serial_front) == [2]
    assert ev.types().count("agc.error") == 1 and cycle["state"]["grabs"] == 1
    run = store.recent_runs()[0]
    assert run["source"] == "error" and run["ng"] == 5 and run["inspector"] == "4711"
    assert "no frame" in run["detail"]["error"]
    assert ctl.statuses == ["set_ng"] * 5
    # tape fails too: the tape words, state 2, not counted, no MySQL row
    plc(bank, instruction=0)
    ctl.step()
    plc(bank, instruction=2)
    ctl.step()
    assert bank.read(W.state) == [2] and bank.read(W.tape_ng) == [0b11111] and bank.read(W.tape_ok) == [0]
    assert store.counters(5, ctl.lot_serial.lot).lot_counts.ng == 0 and store.pending(10) == []


def test_no_part_file_answers_all_ng_after_the_wait(cycle: dict[str, Any]) -> None:
    ctl, bank, ev, store = cycle["ctl"], cycle["bank"], cycle["events"], cycle["store"]
    ctl.no_part_wait_s = 0.05
    plc(bank, part_number=9, instruction=2)  # no part file has number 9
    ctl.step()
    assert bank.read(W.state) == [0]  # waits first: the part number may follow
    time.sleep(0.08)
    ctl.step()
    assert bank.read(W.state) == [2] and bank.read(W.tape_ng) == [0b11111] and cycle["state"]["grabs"] == 0
    assert "part number 9" in store.recent_runs()[0]["detail"]["error"]
    ctl.step()
    assert ev.types().count("agc.error") == 1  # answered once


def test_a_bad_part_file_only_stops_its_own_part(cycle: dict[str, Any], tmp_path: Path) -> None:
    """A copy made in the folder, a file that is not a part, two files with one PLC number: the other parts
    go on, and the PLC always gets an answer."""
    ctl, bank, store = cycle["ctl"], cycle["bank"], cycle["store"]
    folder = tmp_path / "parts"
    ctl.no_part_wait_s = 0
    copy = folder / "AGC_J30LH - copy.yaml"
    copy.write_bytes((folder / "AGC_J30LH.yaml").read_bytes())
    (folder / "broken.yaml").write_text("id: [", encoding="utf-8")
    assert set(ctl.parts.problems()) == {copy.name, "broken.yaml"}

    def tray(number: int) -> str:
        plc(bank, instruction=0)
        ctl.step()
        plc(bank, part_number=number, instruction=1)
        ctl.step()
        ctl.step()  # no part: looked at once more after the wait
        assert bank.read(W.state) == [1]
        return str(store.recent_runs(1)[0]["source"])

    assert tray(4) == tray(1) == "aikensa"  # inspected: the file named after the part counts
    other = load_part(folder / "AGC_J30RH.yaml").model_copy(update={"plc_code": 4})
    save_part(folder / "AGC_J30RH.yaml", other)  # now two parts say PLC number 4
    assert tray(4) == "error" and bank.read(W.set_ng) == [0b11111]
    assert tray(1) == "aikensa"
    error = store.recent_runs(2)[1]["detail"]["error"]
    assert "PLC part number 4 (not used: " in error and "AGC_J30RH.yaml has the PLC part number 4" in error
    assert ctl.status()["counters"] is not None


def test_a_screen_trial_without_a_lot_is_not_counted(cycle: dict[str, Any]) -> None:
    ctl, bank, store = cycle["ctl"], cycle["bank"], cycle["store"]
    plc(bank, part_number=4)
    ctl.step()
    ctl.request("tape")
    ctl.step()
    assert ctl.statuses == ["tape_ok"] * 5 and store.pending(10) == []  # shown, belongs to no tray
    put_lot(bank, "AB", 1, 2)
    ctl.request("tape")
    ctl.step()
    assert len(store.pending(10)) == 1


def test_shutdown_only_when_allowed(cycle: dict[str, Any]) -> None:
    ctl, bank = cycle["ctl"], cycle["bank"]
    plc(bank, part_number=1, instruction=5)
    ctl.step()  # not allowed: logged, nothing happens
    assert ("agc.shutdown", {"allowed": False}) in cycle["events"].items
    called: list[int] = []
    cycle["hooks"].on_shutdown = lambda: called.append(1)
    plc(bank, instruction=0)
    ctl.step()
    plc(bank, instruction=5)
    ctl.step()
    assert called == [1]


def test_part_follows_the_plc_and_screen_request(cycle: dict[str, Any]) -> None:
    ctl, bank = cycle["ctl"], cycle["bank"]
    ctl.request("tape")  # no part from the PLC yet: nothing to inspect
    ctl.step()
    assert ctl.part is None and "tape" not in ctl.last
    plc(bank, part_number=3)
    ctl.request("tape")
    ctl.step()
    assert ctl.part and ctl.part.id == "AGC_J30RH"
    # the screen's inspection: not to the PLC
    assert bank.read(W.state) == [0] and bank.read(W.tape_ok) == [0]
    assert "tape" in ctl.last and ctl.last["tape"].source == "ui" and len(ctl.last["tape"].jpegs) == 5
    assert not hasattr(ctl, "set_manual_part")  # the AGC line chooses the part only through the PLC
    st = ctl.status()
    assert "manual_part" not in st and st["counters"] is not None


def test_worker_thread_reacts_to_the_plc(cycle: dict[str, Any]) -> None:
    ctl, bank = cycle["ctl"], cycle["bank"]
    ctl.start()
    try:
        plc(bank, part_number=4, instruction=1)
        for _ in range(100):
            if bank.read(W.state) == [1]:
                break
            time.sleep(0.02)
        assert bank.read(W.state) == [1]
    finally:
        ctl.stop()


class _Cur:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn
        self._rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> None:
        self.conn.sql.append(sql)
        if "information_schema.COLUMNS" in sql:
            self._rows = [(c,) for c in self.conn.columns]
        elif "information_schema.STATISTICS" in sql:
            self._rows = [(i,) for i in self.conn.indexes]
        else:
            self._rows = []

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows

    def close(self) -> None:
        pass


class _Conn:
    def __init__(self, columns: list[str], indexes: list[str]) -> None:
        self.columns, self.indexes, self.sql = columns, indexes, []  # type: list[str], list[str], list[str]
        self.committed = False

    def cursor(self) -> _Cur:
        return _Cur(self)

    def commit(self) -> None:
        self.committed = True

    def close(self) -> None:
        pass


def test_mysql_login_is_tried_before_the_first_tray(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.agc.mysql import AgcMySql
    from aikensa.results.mysql_writer import MySqlCredentials

    creds = MySqlCredentials(host="db", port=3306, user="u", password="wrong")
    m = AgcMySql(AgcStore(tmp_path / "r.db"), True, creds, "aikensa_agc", "inspection_results", 0.02)
    tried: list[str] = []
    refuse = True

    def connect(c: Any = None, database: str | None = None) -> _Conn:
        tried.append("x")
        if refuse:
            raise RuntimeError("access denied")
        return _Conn([], [])

    monkeypatch.setattr(m, "_connect", connect)
    m.start()
    end = time.monotonic() + 5
    while m.state != "error" and time.monotonic() < end:
        time.sleep(0.01)
    assert m.state == "error" and "access denied" in str(m.last_error)  # nothing waits to be sent
    refuse = False
    m.reconfigure(True, creds, "aikensa_agc", "inspection_results")
    end = time.monotonic() + 5
    while m.state != "ok" and time.monotonic() < end:
        time.sleep(0.01)
    n = len(tried)
    time.sleep(0.1)
    m.stop()
    assert m.state == "ok" and len(tried) == n  # once is enough


def test_mysql_prepare_makes_the_legacy_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.agc.mysql import AgcMySql
    from aikensa.results.mysql_writer import MySqlCredentials

    creds = MySqlCredentials(host="db", port=3306, user="u", password="p")
    m = AgcMySql(AgcStore(tmp_path / "r.db"), True, creds, "aikensa_agc", "inspection_results")
    new = _Conn([], [])
    monkeypatch.setattr(m, "_connect", lambda c=None, database=None: new)
    out = m.prepare()
    assert out["ok"] and out["done"] == ["table aikensa_agc.inspection_results created"] and new.committed
    assert new.sql[0].startswith("CREATE DATABASE IF NOT EXISTS `aikensa_agc`")
    assert any(
        "CREATE TABLE IF NOT EXISTS `inspection_results`" in q and "kensainName VARCHAR(255)" in q
        for q in new.sql
    )
    # an old table: only what is missing is added, nothing dropped
    old = _Conn(["id", "partName", "lotNumber", "serialNumber", "ok_add", "ng_add", "timestamp"], ["PRIMARY"])
    monkeypatch.setattr(m, "_connect", lambda c=None, database=None: old)
    out = m.prepare()
    assert out["done"] == [
        "column kensainName added",
        "index uq_part_lot_serial added",
        "index idx_part_lot_time added",
    ]
    assert not any("DROP" in q or "MODIFY" in q for q in old.sql)
