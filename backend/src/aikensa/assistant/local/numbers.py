"""No invented numbers: every number of an answer must occur in what the model was given.

Checked are plain numbers (also full-width and written in kanji like 五千), big numbers in words (five
thousand, dua ratus) and part-number-like words. A number counts as known when a given number rounds to it
(104.27 → 104.3), or as a percentage of a given share (0.986 → 98.6 %).

What it cannot see: a wrong number that occurs somewhere else in the manual or the data.
"""

from __future__ import annotations

import re
import unicodedata

_NUM = re.compile(r"(?<![\w.])[-+±]?\d+(?:,\d{3})+(?:\.\d+)?(?![\d])|\d+(?:\.\d+)?")
_CODE = re.compile(
    r"(?<![A-Za-z0-9])(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9-]{5,}(?![A-Za-z0-9])"
)
_BIG = re.compile(
    r"\b[\w-]+[ -](?:hundred|thousand|million|puluh|ratus|ribu|juta)\b|\b(?:seratus|seribu)\b", re.I
)
_KANJI = re.compile(r"[〇一二三四五六七八九十百千万]{2,}")
_DIGIT = {c: i for i, c in enumerate("〇一二三四五六七八九")}
_UNIT = {"十": 10, "百": 100, "千": 1000}
_WORDS = {"十分", "万一", "一一", "千万", "二十四"}  # not (only) numbers
_MARK = re.compile(r"(?m)^\s*(?:\d{1,2}[.)、．](?!\d)|[①-⑳])\s*")  # "1. " of a list


def _kanji(s: str) -> int | None:
    if all(c in _DIGIT for c in s):
        return int("".join(str(_DIGIT[c]) for c in s))
    total = part = digit = 0
    for c in s:
        if c in _DIGIT:
            digit = _DIGIT[c]
        elif c == "万":
            total += (part + digit or 1) * 10000
            part = digit = 0
        else:
            part += (digit or 1) * _UNIT[c]
            digit = 0
    return total + part + digit


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _numbers(text: str) -> list[tuple[float, int]]:
    """(value, decimals) of every number."""
    out = []
    for m in _NUM.finditer(text):
        s = m.group().replace(",", "").lstrip("+-±")
        out.append((float(s), len(s.partition(".")[2])))
    return out


_FEW = (
    ("one", "satu"), ("two", "dua"), ("three", "tiga"), ("four", "empat"), ("five", "lima"),
    ("six", "enam"), ("seven", "tujuh"), ("eight", "delapan"), ("nine", "sembilan"), ("ten", "sepuluh"),
)  # fmt: skip
_FEW_WORDS = {w: n for n, words in enumerate(_FEW, 1) for w in words}


def said_numbers(text: str) -> set[int]:
    """Whole numbers a person wrote, also in words (一本, one, satu)."""
    text = _plain(text)
    out = {int(v) for v, d in _numbers(text) if not d}
    out |= {
        n
        for m in re.finditer(r"[〇一二三四五六七八九十百千万]+", text)
        if (n := _kanji(m.group())) is not None
    }
    return out | {_FEW_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _FEW_WORDS}


class Known:
    """The numbers that may be said."""

    def __init__(self, text: str = "") -> None:
        self.values: set[float] = set()
        self.codes: set[str] = set()
        self.words: set[str] = set()
        self.add(text)

    def copy(self) -> Known:
        new = Known()
        new.values, new.codes, new.words = set(self.values), set(self.codes), set(self.words)
        return new

    def add(self, text: str) -> None:
        text = _plain(text)
        self.values |= {v for v, _ in _numbers(text)}
        self.values |= {float(v) for m in _KANJI.finditer(text) if (v := _kanji(m.group())) is not None}
        self.codes |= {m.group().lower() for m in _CODE.finditer(text)}
        self.words |= {m.group().lower() for m in _BIG.finditer(text)}

    def _knows(self, v: float, decimals: int) -> bool:
        if v in self.values:
            return True
        return any(round(s, decimals) == v or (s <= 1 and round(s * 100, decimals) == v) for s in self.values)

    def unknown(self, sentence: str) -> list[str]:
        """The numbers of this sentence that nothing given to the model contains."""
        text = _MARK.sub("", _plain(sentence))
        bad = []

        def code(m: re.Match[str]) -> str:
            c = m.group().lower()
            if any(c in k or k in c for k in self.codes):
                return " "
            if "-" in c and all(len(part) < 5 for part in c.split("-")):
                return m.group()  # P1-P11, 5-piece: plain numbers, checked below
            bad.append(m.group())
            return " "

        text = _CODE.sub(code, text)
        bad += [f"{v:g}" for v, d in _numbers(text) if not self._knows(v, d)]
        for m in _KANJI.finditer(text):
            n = _kanji(m.group())
            if m.group() not in _WORDS and n is not None and not self._knows(float(n), 0):
                bad.append(m.group())
        bad += [m.group() for m in _BIG.finditer(text) if m.group().lower() not in self.words]
        return bad


# ("2. " at the start of a line is the mark of a list, not a sentence)
_END = re.compile(r"[。！？!?\n]+[」』）)\"']*|(?<!^\d)(?<!^\d\d)\.(?=\s)", re.M)


class Sentences:
    """Cuts streamed text into sentences; a sentence is complete when its end arrived."""

    def __init__(self) -> None:
        self.rest = ""

    def feed(self, piece: str) -> list[str]:
        self.rest += piece
        out = []
        while True:
            m = _END.search(self.rest)
            if m is None or (m.end() == len(self.rest) and self.rest[-1] != "\n"):  # 」 may still follow 。
                return out
            out.append(self.rest[: m.end()])
            self.rest = self.rest[m.end() :]

    def flush(self) -> str:
        out, self.rest = self.rest, ""
        return out
