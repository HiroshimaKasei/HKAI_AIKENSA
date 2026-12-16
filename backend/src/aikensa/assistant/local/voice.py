"""Voice of the local AI: the downloaded voice pack and its process (:mod:`.voice_program`).

The pack is a folder of packages and models with fixed versions and checksums (``voice:`` in
``config/models/assistant.yaml``). Nothing is installed into AIKENSA itself.
"""

from __future__ import annotations

import http.client
import json
import re
import shutil
import sys
import sysconfig
import tarfile
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode

from aikensa.assistant.local import downloads
from aikensa.assistant.local.catalog import EarsSpec, VoiceFile, VoiceSpec
from aikensa.assistant.local.downloads import DownloadError
from aikensa.assistant.local.hearing import ANSWER_HINTS, HINTS
from aikensa.assistant.local.llama import LlamaError, LlamaServer
from aikensa.assistant.local.models import ModelStore

PROGRAM = Path(__file__).with_name("voice_program.py")
MAX_SOUND = 16000 * 2 * 20  # 20 s of 16 kHz, 16 bit


class VoicePack:
    def __init__(self, store: ModelStore, spec: VoiceSpec) -> None:
        self.spec = spec
        self.folder = store.root / "runtime" / f"voice-{spec.version}"
        self.work = store.root / "downloads" / f"voice-{spec.version}"

    @property
    def installed(self) -> bool:
        return (self.folder / "complete").is_file()

    def install(self, added: Callable[[int], None], cancel: threading.Event) -> None:
        self._get(self.spec.files, self.folder, added, cancel)

    # -- other sizes of Whisper: a folder of their own beside the pack
    def ears_folder(self, ears: EarsSpec) -> Path:
        return self.folder.with_name(f"whisper-{ears.id}") if ears.files else self.folder / "whisper"

    def has_ears(self, ears: EarsSpec) -> bool:
        return (self.ears_folder(ears) / "complete").is_file() if ears.files else self.installed

    def install_ears(self, ears: EarsSpec, added: Callable[[int], None], cancel: threading.Event) -> None:
        self._get(ears.files, self.ears_folder(ears), added, cancel)

    def _get(
        self, files: list[VoiceFile], folder: Path, added: Callable[[int], None], cancel: threading.Event
    ) -> None:
        """Download what is missing, check it, and put the folder in place at the end."""
        work = self.work.with_name(folder.name)
        fresh = work / "unpacked"
        shutil.rmtree(fresh, ignore_errors=True)
        got = []
        for ref in files:
            f = work / f"{ref.sha256[:12]}-{ref.url.rsplit('/', 1)[1]}"
            if f.is_file() and f.stat().st_size == ref.size:
                added(ref.size)
            else:
                downloads.fetch(ref, f, added, cancel)
            got.append((ref, f))
        for ref, f in got:
            dest = fresh / ref.to
            if ref.unpack == "none":
                dest.parent.mkdir(parents=True, exist_ok=True)
                f.replace(dest)
            else:
                dest.mkdir(parents=True, exist_ok=True)
                (_unzip if ref.unpack == "zip" else _untar)(f, dest)
        (fresh / "complete").write_text(self.spec.version, encoding="utf-8")
        shutil.rmtree(folder, ignore_errors=True)
        folder.parent.mkdir(parents=True, exist_ok=True)
        fresh.replace(folder)
        shutil.rmtree(work, ignore_errors=True)


def _unzip(f: Path, dest: Path) -> None:
    with zipfile.ZipFile(f) as z:
        for name in z.namelist():
            if not (dest / name).resolve().is_relative_to(dest.resolve()):
                raise DownloadError(f"unsafe path in {f.name}")
        z.extractall(dest)


def _untar(f: Path, dest: Path) -> None:
    try:
        with tarfile.open(f) as t:
            t.extractall(dest, filter="data")
    except tarfile.FilterError as exc:
        raise DownloadError(f"unsafe path in {f.name}: {exc}") from None


class VoiceServer(LlamaServer):
    """The voice process: started, frozen during inspections and ended like the AI model's."""

    def __init__(self, pack: Path, log_file: Path, device: str, ears: Path) -> None:
        # the interpreter itself: a venv's python.exe starts a second process, which would not be frozen
        exe = Path(getattr(sys, "_base_executable", None) or sys.executable)
        super().__init__(exe, pack, log_file, 0)
        self.ears = ears  # folder of the Whisper model
        self.device = device  # of Whisper: cuda, or cpu when the card is full

    def command(self) -> list[str]:
        site = sysconfig.get_path("purelib")
        return [
            str(self.exe),
            "-I",
            "-X",
            "utf8",
            str(PROGRAM),
            str(self.port),
            str(self.model),
            site,
            self.device,
            str(self.ears),
        ]

    def _post(self, path: str, body: bytes) -> bytes:
        conn = http.client.HTTPConnection("127.0.0.1", self.port)  # no timeout: it may be frozen
        try:
            conn.request("POST", path, body, {"Authorization": f"Bearer {self._key}"})
            res = conn.getresponse()
            data = res.read()
        except (OSError, http.client.HTTPException) as exc:
            raise LlamaError(f"the voice program does not answer ({exc})") from None
        finally:
            conn.close()
        if res.status != 200:
            raise LlamaError(json.loads(data or b"{}").get("error") or f"voice program: {res.status}")
        return data

    def listen(self, pcm: bytes, lang: str, answer: bool = False) -> str:
        """16 kHz, 16 bit, mono → text."""
        query = urlencode({"lang": lang, "hint": (ANSWER_HINTS if answer else HINTS)[lang]})
        return str(json.loads(self._post(f"/listen?{query}", pcm[:MAX_SOUND]))["text"])

    def speak(self, text: str, lang: str, style: int) -> bytes:
        """A WAV file."""
        body = {"text": spoken(text, lang), "lang": lang, "style": style}
        return self._post("/speak", json.dumps(body).encode())


_KANA_NAMES = (
    "ゼロ イチ ニー サン ヨン ゴー ロク ナナ ハチ キュー エー ビー シー ディー イー エフ ジー エイチ "
    "アイ ジェー ケー エル エム エヌ オー ピー キュー アール エス ティー ユー ブイ ダブリュー "
    "エックス ワイ ゼット"
)
_KANA = dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", _KANA_NAMES.split(), strict=True))


def _read_code(code: str, lang: str) -> str:
    """Character by character; in Japanese as one word per block, or every character gets a pause."""
    if lang != "ja":
        return " ".join(c for c in code if c.isalnum())
    blocks = re.findall(r"[0-9]{1,3}|[A-Z]+", code)
    return " ".join("".join(_KANA[c] for c in b) for b in blocks) + " "


_SAY = {
    "ja": [
        (r"AIKENSA", "アイケンサ"), (r"品番", "ひんばん"), (r"半入れ", "はんいれ"), (r"型部", "かたぶ"),
        (r"\bRECHECK\b", "要確認"), (r"\bNG\b|NG", "エヌジー"), (r"\bOK\b|OK", "オーケー"),
        (r"PPMS", "ピーピーエムエス"),
        (r"あい-ちゃん", "あいちゃん"), (r"(?<=\d)\s*mm\b", "ミリ"), (r"(?<=\d)\s*%", "パーセント"),
        (r"\bRH\b|RH", "アールエイチ"), (r"\bLH\b|LH", "エルエイチ"),
    ],
    "en": [(r"\bmm\b", "millimetres"), (r"\bNG\b", "N G"), (r"あい-ちゃん", "Ai-chan")],
    "id": [(r"\bmm\b", "milimeter"), (r"あい-ちゃん", "Ai-chan")],
}  # fmt: skip


def spoken(text: str, lang: str) -> str:
    """The text as it is read aloud: part numbers character by character, units and abbreviations as words."""
    text = re.sub(
        r"(?<![A-Za-z0-9])(?=[A-Z0-9/_-]*\d)(?=[A-Z0-9/_-]*[A-Z])[A-Z0-9/_-]{6,}(?![A-Za-z0-9])",
        lambda m: _read_code(m.group(), lang),
        text,
    )
    text = re.sub(r"[「」『』\"*#`]", " ", text)
    for pattern, word in _SAY[lang]:
        text = re.sub(pattern, word, text)
    return text
