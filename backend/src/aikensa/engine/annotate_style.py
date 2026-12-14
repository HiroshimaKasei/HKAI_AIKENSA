"""The one annotation style used for every part: semantic colours, sizes and text.

Recipes never choose colours or styles (``AnnotateConfig`` only scales the sizes), so every part's result
image (kekka) reads the same way on every station:

====================  =========  ===============  ====================================================
role                  hex        BGR              used for
====================  =========  ===============  ====================================================
``ok``                #22C55E    (94, 197, 34)    passed measurement / OK status
``ng``                #EF4444    (68, 68, 239)    failed measurement, NG item / NG status
``recheck``           #F59E0B    (11, 158, 245)   uncertain item / RECHECK status
``detect``            #38BDF8    (248, 189, 56)   detected clips (neutral: detected, not judged)
``end``               #F8FAFC    (252, 250, 248)  part end points (crosshair)
``mark``              #C084FC    (252, 132, 192)  side marking (型部) boxes and measured points (diamonds)
``sam``               #FACC15    (21, 204, 250)   SAM 2: the border (box given to SAM, dashed) and the mask
                                                  outline; the measured rectangle is drawn in ``end``
``neutral``           #E5E7EB    (235, 231, 229)  unchecked measurement, leader lines
``halo``              #0B0F19    (25, 15, 11)     dark outline under every line (contrast on any background)
``panel``             #111827    (39, 24, 17)     label background (86 % opaque) and result banner
``text`` / ``muted``  #F9FAFB / #9CA3AF            banner text
====================  =========  ===============  ====================================================

Colour is never the only cue: NG labels are *filled* red with white text and also show the spec
(``61±1.8``), OK labels are dark with green text; NG items get a thick box, uncertain items a dashed box; the
banner spells the status (OK / NG / RECHECK) and the reason text.

Text is drawn with the bundled Noto Sans JP (``aikensa/assets/fonts``, SIL OFL 1.1) through Pillow, so
Japanese renders; without Pillow or the font it falls back to OpenCV's Hershey font with the English texts.
Sizes derive from one unit ``u = min(width / 64, height / 7) * scale`` of the drawn image.
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

log = logging.getLogger(__name__)

FONT_FILE = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "NotoSansJP-ExtraBold.ttf"

BGR = tuple[int, int, int]


def _bgr(hex_rgb: str) -> BGR:
    v = int(hex_rgb.lstrip("#"), 16)
    return (v & 0xFF, (v >> 8) & 0xFF, v >> 16)


class Palette:
    """Semantic colours (BGR). Class attributes: one palette for every part."""

    ok: BGR = _bgr("#22C55E")
    ng: BGR = _bgr("#EF4444")
    recheck: BGR = _bgr("#F59E0B")
    detect: BGR = _bgr("#38BDF8")
    end: BGR = _bgr("#F8FAFC")
    mark: BGR = _bgr("#C084FC")
    sam: BGR = _bgr("#FACC15")
    neutral: BGR = _bgr("#E5E7EB")
    halo: BGR = _bgr("#0B0F19")
    panel: BGR = _bgr("#111827")
    text: BGR = _bgr("#F9FAFB")
    muted: BGR = _bgr("#9CA3AF")
    on_light: BGR = _bgr("#0B0F19")  # text on a filled OK / RECHECK chip
    on_dark: BGR = _bgr("#FFFFFF")  # text on a filled NG chip
    panel_alpha: float = 0.86

    def status(self, status: str) -> BGR:
        return self.ok if status == "OK" else self.recheck if status in ("RECHECK", "recheck") else self.ng

    def on_status(self, status: str) -> BGR:
        return self.on_dark if status == "NG" else self.on_light


PALETTE = Palette()


@dataclass(frozen=True)
class Sizes:
    """Pixel sizes for an image of the given size (all from one unit)."""

    unit: float
    line: int  # measurement line
    line_ng: int  # failed measurement line
    halo: int  # dark outline added on each side of a line
    box: int  # detection box
    box_flag: int  # NG / uncertain item box
    margin: int  # flagged box margin around the detection
    tick: int  # half length of the end ticks of a measurement
    marker: int  # end crosshair / mark diamond radius
    font: int  # label text
    font_small: int  # second label line (spec)
    pad: int  # label padding
    gap: int  # gap between labels / label and line
    banner: int  # result banner height
    font_status: int
    font_title: int
    font_sub: int

    @classmethod
    def for_width(cls, width: int, scale: float = 1.0, line: float = 1.0) -> Sizes:
        """Sizes for an image shown at full width, whatever its height (long thin parts)."""
        return cls.for_image(width, 10**9, scale, line)

    @classmethod
    def for_image(cls, width: int, height: int, scale: float = 1.0, line: float = 1.0) -> Sizes:
        """``line`` scales only the widths of lines and boxes (Settings → 検査画面, per PC), not text."""
        u = max(10.0, min(width / 64, height / 7) * scale)

        def px(f: float, lo: int = 1) -> int:
            return max(lo, round(u * f))

        def lw(f: float, lo: int = 1) -> int:
            return max(lo, round(u * f * line))

        return cls(
            unit=u, line=lw(0.11, 2), line_ng=lw(0.17, 3), halo=lw(0.05), box=lw(0.06, 1),
            box_flag=lw(0.14, 2), margin=px(0.18, 2), tick=px(0.32, 4), marker=px(0.42, 5),
            font=px(0.72, 10), font_small=px(0.52, 9), pad=px(0.16, 2), gap=px(0.12, 2),
            banner=px(2.5, 24), font_status=px(1.25, 12), font_title=px(0.82, 10), font_sub=px(0.6, 9),
        )  # fmt: skip


# ------------------------------------------------------------------------------------------------
# Text
# ------------------------------------------------------------------------------------------------
class TextRenderer:
    """Measures and draws single-line text (alpha-blended glyph masks: only the text box is touched)."""

    def __init__(self, font_file: Path = FONT_FILE) -> None:
        self.font_file = font_file
        self._pil: Any = None
        try:
            from PIL import Image, ImageDraw, ImageFont

            if font_file.is_file():
                ImageFont.truetype(str(font_file), 12)
                self._pil = (Image, ImageDraw, ImageFont)
            else:
                log.warning("annotation font %s not found: labels fall back to English", font_file)
        except Exception as exc:  # Pillow missing or the font unreadable
            log.warning("annotation text falls back to the Hershey font (%s)", exc)

    @property
    def japanese(self) -> bool:
        """Can Japanese text be drawn (else callers pass the English texts)."""
        return self._pil is not None

    @functools.lru_cache(maxsize=64)  # noqa: B019  (one renderer per process)
    def _font(self, size: int) -> tuple[Any, int, int]:
        font = self._pil[2].truetype(str(self.font_file), size)
        _, top, _, bottom = font.getbbox("0Ag国")
        return font, top, bottom - top

    def size(self, text: str, size: int) -> tuple[int, int]:
        """(width, height) of the text box; the height is the same for every text of this size."""
        if self._pil is None:
            scale, th = self._hershey(size)
            (w, h), base = cv2.getTextSize(_ascii(text), cv2.FONT_HERSHEY_DUPLEX, scale, th)
            return w, h + base
        font, _, h = self._font(size)
        return int(np.ceil(font.getlength(text))), h

    def draw(self, img: np.ndarray, x: int, y: int, text: str, size: int, colour: BGR) -> None:
        """Draw with the text box's top-left corner at (x, y)."""
        if not text:
            return
        if self._pil is None:
            scale, th = self._hershey(size)
            (_, h), _ = cv2.getTextSize(_ascii(text), cv2.FONT_HERSHEY_DUPLEX, scale, th)
            cv2.putText(
                img, _ascii(text), (x, y + h), cv2.FONT_HERSHEY_DUPLEX, scale, colour, th, cv2.LINE_AA
            )
            return
        font, top, h = self._font(size)
        w = int(np.ceil(font.getlength(text))) + 2
        image_mod, draw_mod, _ = self._pil
        mask = image_mod.new("L", (w, h))
        draw_mod.Draw(mask).text((0, -top), text, font=font, fill=255)
        blend(img, x, y, np.asarray(mask, np.float32) / 255.0, colour)

    @staticmethod
    def _hershey(size: int) -> tuple[float, int]:
        return size / 30.0, max(1, round(size / 14))


def _ascii(text: str) -> str:
    return text.encode("ascii", "replace").decode("ascii")


@functools.lru_cache(maxsize=1)
def text_renderer() -> TextRenderer:
    return TextRenderer()


# ------------------------------------------------------------------------------------------------
# Drawing primitives (in place on an image the caller owns)
# ------------------------------------------------------------------------------------------------
def blend(img: np.ndarray, x: int, y: int, alpha: np.ndarray, colour: BGR) -> None:
    """``img = img * (1 - alpha) + colour * alpha`` on the rectangle at (x, y) (clipped to the image)."""
    h, w = alpha.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(img.shape[1], x + w), min(img.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return
    a = alpha[y0 - y : y1 - y, x0 - x : x1 - x, None]
    roi = img[y0:y1, x0:x1]
    roi[:] = (roi * (1.0 - a) + np.asarray(colour, np.float32) * a + 0.5).astype(np.uint8)


def fill_rect(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, colour: BGR, alpha: float = 1.0) -> None:
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(img.shape[1], x1), min(img.shape[0], y1)
    if x1 <= x0 or y1 <= y0:
        return
    if alpha >= 1:
        img[y0:y1, x0:x1] = colour
    else:
        blend(img, x0, y0, np.full((y1 - y0, x1 - x0), alpha, np.float32), colour)


def line(img: np.ndarray, a: tuple[int, int], b: tuple[int, int], colour: BGR, t: int, halo: int) -> None:
    """Anti-aliased line on a dark outline."""
    if halo:
        cv2.line(img, a, b, PALETTE.halo, t + 2 * halo, cv2.LINE_AA)
    cv2.line(img, a, b, colour, t, cv2.LINE_AA)


def rect(
    img: np.ndarray,
    p0: tuple[int, int],
    p1: tuple[int, int],
    colour: BGR,
    t: int,
    halo: int,
    dashed: bool = False,
) -> None:
    if not dashed:
        if halo:
            cv2.rectangle(img, p0, p1, PALETTE.halo, t + 2 * halo, cv2.LINE_AA)
        cv2.rectangle(img, p0, p1, colour, t, cv2.LINE_AA)
        return
    (x0, y0), (x1, y1) = p0, p1
    dash = max(4, 3 * t)
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        n = max(1, int(np.hypot(b[0] - a[0], b[1] - a[1]) // (2 * dash)))
        for i in range(n):
            f0, f1 = i / n, (i + 0.5) / n
            line(
                img,
                (round(a[0] + (b[0] - a[0]) * f0), round(a[1] + (b[1] - a[1]) * f0)),
                (round(a[0] + (b[0] - a[0]) * f1), round(a[1] + (b[1] - a[1]) * f1)),
                colour, t, halo,
            )  # fmt: skip


def polygon(img: np.ndarray, pts: list[tuple[int, int]], colour: BGR, t: int, halo: int) -> None:
    """Closed anti-aliased outline on a dark outline."""
    if len(pts) < 2:
        return
    a = np.array(pts, np.int32).reshape(-1, 1, 2)
    if halo:
        cv2.polylines(img, [a], True, PALETTE.halo, t + 2 * halo, cv2.LINE_AA)
    cv2.polylines(img, [a], True, colour, t, cv2.LINE_AA)


def crosshair(img: np.ndarray, c: tuple[int, int], r: int, colour: BGR, t: int, halo: int) -> None:
    """Part end: ring with a cross through it."""
    cv2.circle(img, c, r, PALETTE.halo, t + 2 * halo, cv2.LINE_AA)
    cv2.circle(img, c, r, colour, t, cv2.LINE_AA)
    k = round(r * 1.5)
    line(img, (c[0] - k, c[1]), (c[0] + k, c[1]), colour, max(1, t // 2), halo)
    line(img, (c[0], c[1] - k), (c[0], c[1] + k), colour, max(1, t // 2), halo)


def diamond(img: np.ndarray, c: tuple[int, int], r: int, colour: BGR, halo: int) -> None:
    """Side-marking point: filled diamond with a dark outline."""
    pts = np.array([[c[0], c[1] - r], [c[0] + r, c[1]], [c[0], c[1] + r], [c[0] - r, c[1]]], np.int32)
    cv2.polylines(img, [pts], True, PALETTE.halo, 2 * halo + 1, cv2.LINE_AA)
    cv2.fillPoly(img, [pts], colour, cv2.LINE_AA)
