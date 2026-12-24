"""A calibration board as a PDF in its true size, drawn as shapes: print it at 100 %.

The pattern is OpenCV's own picture of the board, drawn with whole pixels per marker cell and turned into
rectangles, so what is printed is exactly what the detector looks for.
"""

from __future__ import annotations

import zlib

import numpy as np

from aikensa.domain.calibration import BoardSpec
from aikensa.vision.boards import make_board, render_board

MM = 72 / 25.4  # PDF units per mm
MARGIN_MM = 15.0  # around the board, for the line of text and the 100 mm check line
MAX_PX = 240


def cell_px(spec: BoardSpec) -> int:
    """Pixels per square with which every marker cell is a whole number of pixels."""
    cells = make_board(spec).getDictionary().markerSize + 2  # with the black border of a marker
    ratio = spec.marker_length / spec.square_length
    for px in range(8, MAX_PX + 1):
        marker = px * ratio
        whole = abs(marker - round(marker)) < 1e-6 and (px - round(marker)) % 2 == 0
        if whole and round(marker) % cells == 0:
            return px
    return MAX_PX  # odd proportions: cells rounded to 1/240 of a square


def black_boxes(img: np.ndarray) -> list[tuple[int, int, int, int]]:
    """(x, y, w, h) of rectangles that together are the black pixels of a gray picture. Runs that are the same
    on neighbouring rows are one rectangle: no seams inside a black area that a printer could show."""
    dark = np.pad((img < 128).astype(np.int8), ((0, 0), (1, 1)))
    boxes: list[tuple[int, int, int, int]] = []
    open_: dict[tuple[int, int], int] = {}  # run (x0, x1) -> row it began
    for y in range(img.shape[0] + 1):
        runs: set[tuple[int, int]] = set()
        if y < img.shape[0]:
            edge = np.diff(dark[y])
            starts, ends = np.flatnonzero(edge == 1), np.flatnonzero(edge == -1)
            runs = {(int(a), int(b)) for a, b in zip(starts, ends, strict=True)}
        for run in [r for r in open_ if r not in runs]:
            y0 = open_.pop(run)
            boxes.append((run[0], y0, run[1] - run[0], y - y0))
        for run in runs:
            open_.setdefault(run, y)
    return boxes


def page_size_mm(
    spec: BoardSpec, square_mm: float, columns: int, page_mm: tuple[float, float] | None
) -> tuple[float, float]:
    w, h = columns * square_mm, spec.squares[1] * square_mm
    if page_mm is not None and page_mm[0] >= w and page_mm[1] >= h:
        return page_mm
    return w + 2 * MARGIN_MM, h + 2 * MARGIN_MM


def board_pdf(
    spec: BoardSpec,
    square_mm: float,
    *,
    columns: int | None = None,
    page_mm: tuple[float, float] | None = None,
    title: str = "",
) -> bytes:
    """One page with the first ``columns`` columns of the board (all of them by default). ``title``: plain
    ASCII, printed under the board."""
    cols = min(columns or spec.squares[0], spec.squares[0])
    px = cell_px(spec)
    img = render_board(spec, px)[:, : cols * px]
    pw, ph = page_size_mm(spec, square_mm, cols, page_mm)
    w, h = cols * square_mm, spec.squares[1] * square_mm
    x0, y0 = (pw - w) / 2, (ph - h) / 2  # mm from the left / from the top
    k = square_mm / px  # mm per pixel

    def box(x: float, y: float, bw: float, bh: float) -> str:  # mm from the top left -> PDF units
        return f"{x * MM:.4f} {(ph - y - bh) * MM:.4f} {bw * MM:.4f} {bh * MM:.4f} re"

    ops = ["0 g"]
    ops += [box(x0 + x * k, y0 + y * k, bw * k, bh * k) for x, y, bw, bh in black_boxes(img)]
    ops.append("f")
    base = y0 + h + 9.0
    if base <= ph - 2:
        line = 100.0
        ops += [
            box(x0, base - 1.0, line, 0.3),
            box(x0, base - 2.5, 0.3, 3.3),
            box(x0 + line, base - 2.5, 0.3, 3.3),
        ]
        ops.append("f")
        text = (
            f"100 mm   {title}   {cols} x {spec.squares[1]} squares of {square_mm:g} mm   {spec.dictionary}"
            "   Print at 100 % (actual size)."
        )
        safe = (
            text.encode("ascii", "replace")
            .decode()
            .replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        ops.append(f"BT /F1 9 Tf {(x0 + line + 4) * MM:.3f} {(ph - base) * MM:.3f} Td ({safe}) Tj ET")
    return _one_page("\n".join(ops).encode("ascii"), pw * MM, ph * MM)


def _one_page(content: bytes, width: float, height: float) -> bytes:
    data = zlib.compress(content, 9)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.4f} {height:.4f}] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>".encode("ascii"),
        f"<< /Length {len(data)} /Filter /FlateDecode >>\nstream\n".encode("ascii") + data + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.6\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    out += b"".join(f"{o:010d} 00000 n \n".encode("ascii") for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    return bytes(out)
