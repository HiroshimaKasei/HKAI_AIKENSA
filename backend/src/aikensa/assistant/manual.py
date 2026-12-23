"""Search in the in-app manual (``frontend/src/help/<worker|engineer>.<lang>.md``; the AGC machine has its own
worker manual ``worker.agc.<lang>.md`` and its own parts of the engineer manual).

SQLite full-text search in memory; Japanese is split into pairs of characters because it has no spaces.
"""

from __future__ import annotations

import dataclasses
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

DOCS = ("worker", "engineer")
LANGS = ("ja", "en", "id")

_JA = r"[぀-ヿ㐀-鿿々ー]+"
_WORDS = re.compile(rf"[a-z0-9]+|{_JA}")
# words that say nothing about the topic
_EN = "the a an is are was to of in on do does how what why when i it my this that and or for be can we you"
_ID = "apa yang di ke dari dan atau ini itu bagaimana saya kalau untuk adalah cara mengapa kenapa"
_STOP = frozenset(f"{_EN} {_ID}".split())


def _tokens(text: str, query: bool = False) -> list[str]:
    out: list[str] = []
    for w in _WORDS.findall(text.lower()):
        if re.match(_JA, w):
            pairs = [w[i : i + 2] for i in range(len(w) - 1)] or [w]
            if query:  # pairs of hiragana are grammar (です, ます), not the topic
                pairs = [p for p in pairs if not re.fullmatch(r"[ぁ-ん]{2}", p)] or pairs
            out += pairs
        elif not (query and w in _STOP):
            out.append(w)
    return out


_ONLY = re.compile(r"(?ms)^<!-- (agc|line) -->\n(.*?)^<!-- end -->\n?")


def for_machine(text: str, agc: bool) -> str:
    """The parts for this kind of machine: a part between ``<!-- agc -->`` / ``<!-- line -->`` and
    ``<!-- end -->`` is for one of them (the same rule: frontend/src/help/machine.ts)."""
    return _ONLY.sub(lambda m: m[2] if (m[1] == "agc") == agc else "", text)


def manual_file(folder: Path, doc: str, lang: str, agc: bool) -> Path:
    return folder / (f"{doc}.agc.{lang}.md" if agc and doc == "worker" else f"{doc}.{lang}.md")


@dataclass(frozen=True)
class Section:
    doc: str
    id: str  # "" = a sub-section without an id of its own
    level: int
    title: str
    text: str
    link: str
    chapter: str  # id of the chapter it belongs to: what to read when ``id`` is empty


def _parse(doc: str, text: str) -> list[Section]:
    out: list[Section] = []
    parent = chapter = ""
    for part in re.split(r"(?m)^(?=#{2,3} )", text)[1:]:
        head, _, body = part.partition("\n")
        level = 3 if head.startswith("###") else 2
        m = re.search(r"\{#([\w-]+)\}", head)
        title = re.sub(r"^#+ |\{#.*?\}", "", head).strip()
        sid = m.group(1) if m else ""
        if level == 2:
            parent, chapter = title, sid
        body = re.sub(r"!\[.*?\]\(.*?\)", "", body)  # pictures
        body = re.sub(r"\[([^\]]*)\]\(#[^)]*\)", r"\1", body)  # links inside the manual
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        anchor = sid or chapter
        full = f"{parent} > {title}" if level == 3 else title
        link = f"/help?doc={doc}" + (f"#{anchor}" if anchor else "")
        out.append(Section(doc, sid, level, full, body, link, chapter))
    return out


# worker manual: the tables "NG reason -> meaning / cause / what to do", and what to do when NG keeps coming
REASON_TABLES = ("daily-ng", "ng-reasons")
NG_REPEATS = "ng-repeats"


def _table(text: str) -> list[list[str]]:
    """The first Markdown table of a section: header row, then the rows."""
    rows = [
        [c.strip() for c in ln.strip().strip("|").split("|")]
        for ln in text.splitlines()
        if ln.lstrip().startswith("|")
    ]
    return [r for r in rows if not all(set(c) <= set("-: ") for c in r)]


class Manual:
    """The manual of one language, read again when a file changes (a program update)."""

    def __init__(self, folder: Path, agc: bool = False) -> None:
        self.folder, self.agc = folder, agc
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[tuple[float, ...], list[Section], sqlite3.Connection]] = {}

    def _load(self, lang: str) -> tuple[list[Section], sqlite3.Connection]:
        files = [manual_file(self.folder, d, lang, self.agc) for d in DOCS]
        stamp = tuple(f.stat().st_mtime if f.is_file() else 0.0 for f in files)
        hit = self._cache.get(lang)
        if hit and hit[0] == stamp:
            return hit[1], hit[2]
        secs = [
            s
            for d, f in zip(DOCS, files, strict=True)
            if f.is_file()
            for s in _parse(d, for_machine(f.read_text(encoding="utf-8"), self.agc))
        ]
        db = sqlite3.connect(":memory:", check_same_thread=False)
        db.execute("CREATE VIRTUAL TABLE f USING fts5(title, body, tokenize='unicode61')")
        db.executemany(
            "INSERT INTO f (rowid, title, body) VALUES (?, ?, ?)",
            [
                (i, " ".join(_tokens(s.title)), " ".join(_tokens(s.text)))
                for i, s in enumerate(secs)
                if s.text
            ],
        )
        self._cache[lang] = (stamp, secs, db)
        return secs, db

    def search(self, question: str, lang: str = "ja", limit: int = 3) -> list[Section]:
        words = list(dict.fromkeys(_tokens(question, query=True)))
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words)
        with self._lock:
            secs, db = self._load(lang)
            rows = db.execute(
                "SELECT rowid FROM f WHERE f MATCH ? ORDER BY bm25(f, 4.0, 1.0) LIMIT ?", (match, limit)
            ).fetchall()
        return [secs[r[0]] for r in rows]

    def section(self, sid: str, lang: str = "ja", doc: str | None = None) -> Section | None:
        """The whole section; a chapter comes with its sub-sections."""
        with self._lock:
            secs, _ = self._load(lang)
        for i, s in enumerate(secs):
            if s.id == sid and (doc is None or s.doc == doc):
                text = s.text
                if s.level == 2:
                    for t in secs[i + 1 :]:
                        if t.level == 2 or t.doc != s.doc:
                            break
                        text += f"\n\n### {t.title.split(' > ', 1)[-1]} (#{t.id})\n{t.text}"
                return dataclasses.replace(s, text=text.strip())
        return None

    def reason_row(self, text_ja: str, lang: str = "ja") -> tuple[Section, dict[str, str]] | None:
        """The row of the worker manual's NG tables about a reason (its Japanese text), in ``lang``: the
        section and {column: cell}. The tables have the same rows in every language, but only the Japanese
        manual is sure to use the exact texts of the screen."""
        for sid in REASON_TABLES:
            ja, here = self.section(sid, "ja", "worker"), self.section(sid, lang, "worker")
            if ja is None or here is None:
                continue
            for n, cells in enumerate(_table(ja.text)[1:], 1):
                if cells[0] == text_ja:
                    rows = _table(here.text)
                    return here, dict(zip(rows[0], rows[n], strict=False))
        return None

    def ids(self, lang: str = "ja") -> list[str]:
        with self._lock:
            secs, _ = self._load(lang)
        return [f"{s.doc}#{s.id}" for s in secs if s.id]
