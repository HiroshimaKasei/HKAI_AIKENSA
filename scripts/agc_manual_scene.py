"""A scratch data folder for the manual pictures of the AGC machine (scripts/manual.mjs), with drawn trays.

    backend/.venv/Scripts/python.exe scripts/agc_manual_scene.py <new data folder> [--from data]

It copies the AGC parts and the AI models of ``--from`` (never its results), makes a simulated AGC station
of its own and draws one tray picture per check (set / tape). The drawings only look like the parts: the AI
really checks them, and nothing here is a production picture. Then a server on it (the camera has the picture
settings of a real one, so 設定 → 画質 can be shown; they change nothing), and the virtual PLC that sends the
trays (--stay: it stays connected until Ctrl+C, so the pictures show a connected PLC):

    backend/.venv/Scripts/python.exe scripts/agc_manual_scene.py <folder> --serve 8021

    backend/.venv/Scripts/python.exe scripts/agc_manual_scene.py <folder> --run http://127.0.0.1:8021 --stay
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))
from aikensa.imageio import imwrite  # noqa: E402

PART = "AGC_J59JRH"
# one row per tray: how far the seal (set) and the tape of each position are off, None = no part there.
# The models say OK for a set of 4 to 14 and a tape of 26 to 44.
TRAYS: list[tuple[list[int | None], list[int | None]]] = [
    ([6, 8, 11, 7, 9], [30, 34, 38, 28, 41]),
    ([9, 6, 26, 12, 8], [36, 31, 33, 40, 29]),
    ([7, 10, 8, 9, 12], [33, 39, 30, 35, 27]),
    ([11, 7, 9, 6, None], [28, 36, 80, 32, None]),
]
TRAY_S = 20.0  # a tray every 20 s
W, H = 3072, 2048
SW, SH = 1701, 109  # a position as the checks see it


def strip(tape: bool, shift: int, seed: int, empty: bool = False) -> np.ndarray:
    """One position, 2 x the size of the checked strip. ``shift``: how far the seal / tape is off."""
    k = 2
    rng = np.random.default_rng(seed)
    light = (206, 216, 206) if tape else (228, 222, 226)
    dark = (62, 62, 60) if tape else (46, 45, 44)
    img = np.full((SH * k, SW * k, 3), light, np.uint8)

    def box(x0: float, y0: float, x1: float, y1: float, c: tuple[int, int, int]) -> None:
        cv2.rectangle(img, (int(x0 * k), int(y0 * k)), (int(x1 * k), int(y1 * k)), c, -1)

    grey = tuple(int(v * 0.72) for v in light)
    box(0, 15, SW, 17, grey)
    box(0, 92, SW, 94, grey)
    box(0, 101, SW, 103, tuple(int(v * 0.55) for v in light))
    for x in range(35, SW, 35):  # the teeth of the rail
        box(x, 80, x + 10, 89, (60, 62, 66))
    if not empty:
        top = (52, 66, 112) if tape else (58, 56, 55)
        a, b = 104, 1580
        # the seal behind the tape, its corner cut off
        base = np.array([[a, 47], [a, 38], [a + 40, 22], [b, 22], [b, 47]]) * k
        cv2.fillPoly(img, [base.astype(np.int32)], (58, 56, 55))
        s = a + (14 if tape else 22) + shift
        box(s, 23, b - 22 - (0 if tape else 10), 45, top)
        if tape:
            cv2.line(img, (s * k, 27 * k), ((b - 30) * k, 27 * k), (78, 92, 140), k)
        else:
            box(s, 22, s + 3, 33, (92, 90, 88))
        body = [[30, 60], [40, 50], [70, 47], [a, 47], [b + 30, 47], [b + 36, 53], [SW - 40, 55]]
        body += [[SW - 4, 66], [SW - 4, 80], [160, 82], [90, 82], [50, 76], [34, 68]]
        cv2.fillPoly(img, [(np.array(body) * k).astype(np.int32)], dark)
        cv2.line(img, (60 * k, 72 * k), ((SW - 30) * k, 70 * k), tuple(v + 22 for v in dark), k)
    box(0, 0, 16, SH, tuple(int(v * 0.86) for v in light))
    noise = rng.normal(0, 3.0, img.shape[:2])[:, :, None]
    out = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    return cv2.GaussianBlur(out, (0, 0), 1.6)


def tray(part: dict, tape: bool, shifts: list[int | None]) -> np.ndarray:
    """The whole camera picture. ``shifts``: one per position, None = no part there."""
    img = np.full((H, W, 3), (74, 72, 70), np.uint8)
    pts = np.array(part["positions"], dtype=np.float32)
    x0, y0 = pts.reshape(-1, 2).min(0) - np.array([150, 90])
    x1, y1 = pts.reshape(-1, 2).max(0) + np.array([150, 190])
    cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (196, 198, 196), -1)
    for i, (quad, sh) in enumerate(zip(part["positions"], shifts, strict=True)):
        s = strip(tape, sh or 0, i + 1, empty=sh is None)
        tl, bl, br, tr = quad
        h, w = s.shape[:2]
        m = cv2.getPerspectiveTransform(
            np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32),
            np.array([tl, tr, br, bl], np.float32),
        )
        cv2.warpPerspective(s, m, (W, H), img, flags=cv2.INTER_AREA, borderMode=cv2.BORDER_TRANSPARENT)
    ids = part["tray"].get("expected_ids") or [2, 3]
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    for side, n in zip(("left", "right"), ids, strict=True):
        q = np.array(part["tray"][side], dtype=np.float32)
        (qx0, qy0), (qx1, qy1) = q.min(0), q.max(0)
        a = int(min(qx1 - qx0, qy1 - qy0) * 0.66)
        cx, cy = int((qx0 + qx1) / 2), int((qy0 + qy1) / 2)
        mark = cv2.cvtColor(cv2.aruco.generateImageMarker(d, int(n), a), cv2.COLOR_GRAY2BGR)
        r = a // 2 + 14
        cv2.rectangle(img, (cx - r, cy - r), (cx + r, cy + r), (240, 240, 240), -1)
        img[cy - a // 2 : cy - a // 2 + a, cx - a // 2 : cx - a // 2 + a] = mark
    return cv2.GaussianBlur(img, (0, 0), 0.8)


def tape_view() -> np.ndarray:
    """The tape camera (view only): a roll of tape."""
    img = np.full((720, 1280, 3), (92, 90, 88), np.uint8)
    cv2.rectangle(img, (0, 470), (1280, 720), (120, 122, 120), -1)
    for r, c in ((250, (52, 66, 112)), (246, (60, 76, 126)), (120, (190, 196, 200)), (96, (70, 68, 66))):
        cv2.circle(img, (470, 340), r, c, -1, cv2.LINE_AA)
    cv2.line(img, (470, 590), (1280, 560), (56, 70, 118), 26, cv2.LINE_AA)
    return cv2.GaussianBlur(img, (0, 0), 1.5)


STATION: dict[str, Any] = {
    "id": "agc",
    "name": "AGC 検査機",
    "description": "Simulated AGC machine (manual pictures)",
    "cameras": [
        {"id": "cam1", "name": "検査カメラ", "driver": "file", "path": "samples/tray", "fps": 5},
        {"id": "cam2", "name": "テープカメラ", "driver": "file", "path": "samples/tape", "fps": 5},
    ],
    "io": {"driver": "sim", "poll_interval_ms": 50},
    "agc": {"camera": "cam1", "tape_camera": "cam2", "plc_host": "127.0.0.1", "plc_port": 15021,
            "allow_shutdown": False, "virtual_plc": True},
    "inference": {"device": "cuda:0"},
    "ui": {"language": "ja"},
    "mysql": {"enabled": False},
}  # fmt: skip


def show(data: Path, scene: str) -> None:
    """Put a tray under the simulated camera (written beside it first: the camera reads all the time)."""
    folder = data / "samples" / "tray"
    folder.mkdir(exist_ok=True)
    new = folder / "tray.tmp"
    shutil.copy2(data / "samples" / "scenes" / f"{scene}.png", new)
    for _ in range(50):
        try:
            new.replace(folder / "tray.png")
            return
        except PermissionError:  # being read
            time.sleep(0.05)
    raise SystemExit("the camera picture cannot be replaced")


def earlier_trays(data: Path) -> None:
    """Trays of this shift before the ones the virtual PLC sends (numbers only, no pictures), so the dashboard
    looks like a working day. Only ever for the scratch folder of the pictures."""
    from aikensa.agc.parts import load_part
    from aikensa.agc.store import AgcStore

    rng = np.random.default_rng(7)
    store = AgcStore(data / "db" / "aikensa.sqlite3")
    now = datetime.now()
    t = max(now.replace(hour=0, minute=1, second=0), now - timedelta(hours=6))
    serial = 140000
    for name, lot, until in (
        ("AGC_J59JLH", "ISSKG,0000033936", now - timedelta(hours=3, minutes=20)),
        (PART, "ISSKG,0000033937", now - timedelta(minutes=2)),
    ):
        part = load_part(data / "agc" / "parts" / f"{name}.yaml")
        while t < until:
            serial += 1
            for phase, code, wait in (("set", 1, 24.0), ("tape", 2, 20.0)):
                t += timedelta(seconds=wait + float(rng.normal(0, 2)))
                positions = []
                for i in range(1, 6):
                    side = str(rng.choice(["ok", "ng", "missing"], p=[0.982, 0.013, 0.005]))
                    check = {"left": {"state": side, "dx": None}, "right": {"state": "off", "dx": None}}
                    state = "ok" if side == "ok" else "ng"
                    positions.append({"index": i, "state": state, "presence": None, "check": check})
                ng = sum(p["state"] == "ng" for p in positions)
                if phase == "tape":
                    store.put_counts(
                        part.result_part, lot, f"{serial:010d}", 5 - ng, ng, "1234", t, mysql=False
                    )
                store.add_run(
                    {
                        "ts": t.isoformat(timespec="milliseconds"), "station": "agc", "part_id": part.id,
                        "partName": part.result_part, "phase": phase, "instruction": code, "trigger": "plc",
                        "lotNumber": lot, "serialNumber": f"{serial:010d}", "inspector": "1234",
                        "ok": 5 - ng, "ng": ng, "absent": 0, "pallet_error": 0, "source": "aikensa",
                        "duration_ms": round(float(rng.normal(330, 30)), 1),
                        "detail": {"positions": positions, "images": {}}, "image_dir": None,
                    }
                )  # fmt: skip
            if serial % 150 == 0:
                t += timedelta(minutes=12)  # a break
        t = until + timedelta(minutes=14)  # another lot is prepared
    store.close()


def run(data: Path, base: str) -> None:
    """The virtual PLC sends every tray: set check, then tape check."""

    def call(path: str, body: dict[str, Any] | None = None, method: str = "POST") -> Any:
        req = urllib.request.Request(base + path, method="GET" if body is None else method)
        if body is not None:
            req.data = json.dumps(body).encode()
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"null")

    def newest() -> int:
        rows = call("/api/agc/results?limit=1")
        return rows[0]["id"] if rows else 0

    if not call("/api/agc/status")["virtual_plc"]:
        raise SystemExit("not a simulated AGC station")
    plc = "/api/agc/virtual-plc/fields"
    call(plc, {"instruction": 0, "part_number": 1, "lot": "ISSKG,0000033937"})
    call("/api/production/operator", {"inspector_id": "1234"}, "PUT")
    time.sleep(3)
    start = newest()  # trays before this run: the serial numbers go on
    for i in range(1, len(TRAYS) + 1):
        began = time.monotonic()
        call(plc, {"serial": f"{141064 + start + i:010d}"})
        for phase, instruction in (("set", 1), ("tape", 2)):
            show(data, f"{i}-{phase}")
            time.sleep(1.5)  # the camera has the new picture
            before = newest()
            call(plc, {"instruction": instruction})
            end = time.monotonic() + 60
            while newest() == before:
                if time.monotonic() > end:
                    raise SystemExit("no result after 60 s")
                time.sleep(0.3)
            r = call("/api/agc/results?limit=1")[0]
            print(f"tray {i} {phase}: OK {r.get('ok')} / NG {r.get('ng')}")
            if (i, phase) == (len(TRAYS), "tape"):
                return  # the last result stays on the screen
            call(plc, {"instruction": 0})
            time.sleep(0.5)
        time.sleep(max(0.0, TRAY_S - (time.monotonic() - began)))


def serve(data: Path, port: int) -> None:
    import os

    from aikensa.hardware.cameras import sim

    values: dict[str, Any] = {  # as the station template sets them (the legacy AGC's)
        "exposure_auto": False, "exposure_us": 25000.0, "gain_auto": False, "gain_db": 20.0, "wb_auto": False,
        "wb_red": 1.6, "wb_green": 1.0, "wb_blue": 1.9, "saturation": 150.0,
    }  # fmt: skip
    ranges = {"exposure_us": (20, 100000, "us"), "gain_db": (0, 48, "dB"), "saturation": (0, 200, "%")}

    class Camera(sim.FileCamera):
        def controls(self) -> list[dict[str, Any]]:
            if self.camera_id != "cam1":  # the USB tape camera has none
                return []
            out = []
            for name, v in values.items():
                item = {"name": name, "available": True, "locked": False, "value": v}
                if isinstance(v, bool):
                    out.append({**item, "kind": "bool", "unit": ""})
                else:
                    lo, hi, unit = ranges.get(name, (0, 4, ""))
                    out.append({**item, "kind": "number", "unit": unit, "min": lo, "max": hi,
                                "integer": False, "step": None})  # fmt: skip
            return out

        def apply_controls(self, new: Any) -> list[str]:
            values.update({k: v for k, v in new.model_dump().items() if k in values and v is not None})
            return []

    sim.FileCamera = Camera  # type: ignore[misc]
    os.environ |= {"AIKENSA_DATA_DIR": str(data.resolve()), "AIKENSA_SINGLE_INSTANCE": "0"}
    from aikensa.cli import app

    app(["serve", "--port", str(port)])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("--from", dest="src", type=Path, default=ROOT / "data")
    p.add_argument("--run", metavar="URL", help="send the trays to the simulated server on this folder")
    p.add_argument("--stay", action="store_true", help="with --run: stay connected as the PLC afterwards")
    p.add_argument("--stay-only", action="store_true", help="with --run: only connect, send no trays")
    p.add_argument("--serve", metavar="PORT", type=int, help="run a simulated AGC station on this folder")
    a = p.parse_args()
    if a.serve:
        serve(a.out, a.serve)
        return
    if a.run:
        plc = STATION["agc"]
        with socket.create_connection((plc["plc_host"], plc["plc_port"]), timeout=10):  # "PLC connected"
            if not a.stay_only:
                run(a.out, a.run.rstrip("/"))
            while a.stay or a.stay_only:
                time.sleep(1)
        return
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: give a new folder")
    shutil.copytree(a.src / "agc" / "parts", a.out / "agc" / "parts")
    reg = yaml.safe_load((a.src / "models" / "registry.yaml").read_text(encoding="utf-8"))
    reg["aliases"] = {k: v for k, v in reg["aliases"].items() if k.startswith("AGC")}
    used = {v["sha256"] for v in reg["aliases"].values()}
    reg["models"] = {k: v for k, v in reg["models"].items() if k in used}
    for m in reg["models"].values():
        dest = a.out / "models" / m["file"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(a.src / "models" / m["file"], dest)
    (a.out / "models" / "registry.yaml").write_text(yaml.safe_dump(reg, allow_unicode=True), encoding="utf-8")
    part = yaml.safe_load((a.out / "agc" / "parts" / f"{PART}.yaml").read_text(encoding="utf-8"))
    pictures = {"tape/tape.png": tape_view()}
    for i, (sets, tapes) in enumerate(TRAYS, start=1):
        pictures[f"scenes/{i}-set.png"] = tray(part, False, sets)
        pictures[f"scenes/{i}-tape.png"] = tray(part, True, tapes)
    for name, img in pictures.items():
        f = a.out / "samples" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        imwrite(f, img)
    show(a.out, "1-set")
    (a.out / "station").mkdir()
    text = yaml.safe_dump(STATION, allow_unicode=True, sort_keys=False)
    (a.out / "station" / "station.yaml").write_text(text, encoding="utf-8")
    earlier_trays(a.out)
    print(f"{a.out}: tray pictures, parts, models, a simulated AGC station and the shift's earlier trays")


if __name__ == "__main__":
    main()
