"""The voice process: speech to text (Whisper) and text to speech (VOICEVOX for Japanese, Supertonic for
English and Indonesian). Started by :mod:`.voice` as a separate process, so it can be frozen during an
inspection and a crash never touches AIKENSA. It listens on 127.0.0.1 only, needs the key of its parent, and
stores no sound and no text.

Runs as a plain script with the packages of the downloaded voice pack: no import of ``aikensa`` here.
Usage: voice_program.py <port> <pack folder> <site-packages of AIKENSA> <cuda | cpu> <Whisper folder>
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import threading
import types
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

RATE = 16000  # of what Whisper gets: 16 bit, mono
KEY = os.environ.get("LLAMA_API_KEY", "")


def prepare(pack: Path, site: Path) -> None:
    """The pack's packages first, then numpy & co. of AIKENSA; PyTorch's CUDA files for Whisper."""
    sys.path[:0] = [str(pack / "lib"), str(site)]
    sys.modules["av"] = types.ModuleType("av")  # faster-whisper imports it only to read sound files
    cuda = site / "torch" / "lib"
    if cuda.is_dir():
        os.add_dll_directory(str(cuda))
        os.environ["PATH"] = f"{cuda};{os.environ['PATH']}"


class Ears:
    def __init__(self, folder: Path, device: str) -> None:
        import faster_whisper.transcribe as fw

        # Whisper always works through 30 s; a shorter window is much faster (processor: 6 s -> 1 to 2 s)
        pad = fw.pad_or_trim
        fw.pad_or_trim = lambda a, length=3000, **kw: pad(a, min(length, self.window), **kw)
        self.window = 3000  # of 10 ms
        kind = "int8_float16" if device == "cuda" else "int8"
        self.model = fw.WhisperModel(
            str(folder), device=device, compute_type=kind, cpu_threads=6, local_files_only=True
        )
        self.lock = threading.Lock()

    def listen(self, pcm: bytes, lang: str, hint: str) -> str:
        import numpy as np

        sound = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        with self.lock:
            self.window = 1400 if len(sound) / RATE < 13 else 3000  # 8 s: more words misheard
            parts, _ = self.model.transcribe(
                sound,
                language=lang,
                beam_size=5,
                condition_on_previous_text=False,
                without_timestamps=True,
                vad_filter=True,  # noise without a voice gives no text
                vad_parameters={"min_silence_duration_ms": 400},
                initial_prompt=hint or None,
            )
            # Whisper invents words for noise; it is then unsure, or repeats itself
            good = [p.text for p in parts if p.avg_logprob > -1.0 and p.compression_ratio < 2.4]
        return "".join(good).strip()


class Japanese:
    def __init__(self, folder: Path) -> None:
        from voicevox_core.blocking import Onnxruntime, OpenJtalk, Synthesizer, VoiceModelFile

        ort = Onnxruntime.load_once(filename=str(next(folder.rglob("voicevox_onnxruntime.dll"))))
        dic = next(p.parent for p in folder.rglob("sys.dic"))
        self.voice = Synthesizer(ort, OpenJtalk(str(dic)), acceleration_mode="CPU", cpu_num_threads=4)
        for f in sorted(folder.glob("*.vvm")):
            with VoiceModelFile.open(str(f)) as v:
                self.voice.load_voice_model(v)

    def speak(self, text: str, style: int) -> bytes:
        query = self.voice.create_audio_query(text, style)
        query.speed_scale = 1.15
        return self.voice.synthesis(query, style)


class Others:
    def __init__(self, folder: Path) -> None:
        from supertonic import TTS

        self.tts = TTS(
            model="supertonic-3", model_dir=str(folder), auto_download=False, intra_op_num_threads=4
        )
        self.style = self.tts.get_voice_style("F1")

    def speak(self, text: str, lang: str) -> bytes:
        import numpy as np

        sound, _ = self.tts.synthesize(text, voice_style=self.style, lang=lang, total_steps=5, speed=1.05)
        data = (np.clip(np.asarray(sound).reshape(-1), -1, 1) * 32767).astype(np.int16).tobytes()
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(self.tts.sample_rate))
            w.writeframes(data)
        return out.getvalue()


class Program:
    def __init__(self, pack: Path, device: str, ears: Path) -> None:
        self.ears = Ears(ears, device)
        self.ja = Japanese(pack / "voicevox")
        self.others: Others | None = None
        self.pack = pack
        self.lock = threading.Lock()
        # the first use is slow: do it before anybody waits
        self.ears.listen(self.ja.speak("あ", 3)[44:], "ja", "")

    def speak(self, text: str, lang: str, style: int) -> bytes:
        with self.lock:
            if lang == "ja":
                return self.ja.speak(text, style)
            if self.others is None:
                self.others = Others(self.pack / "supertonic")
            return self.others.speak(text, lang)


class Handler(BaseHTTPRequestHandler):
    program: Program

    def log_message(self, *a: Any) -> None: ...

    def _send(self, status: int, data: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self._send(200, b"{}")

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self._send(401, b"{}")
            return
        url = urlsplit(self.path)
        try:
            if url.path == "/listen":
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                text = self.program.ears.listen(body, q.get("lang", "ja"), q.get("hint", ""))
                self._send(200, json.dumps({"text": text}).encode())
            elif url.path == "/speak":
                d = json.loads(body)
                text = re.sub(r"\s+", " ", d["text"]).strip()
                self._send(200, self.program.speak(text, d["lang"], int(d["style"])), "audio/wav")
            else:
                self._send(404, b"{}")
        except Exception as exc:
            self._send(500, json.dumps({"error": f"{type(exc).__name__}: {exc}"}).encode())


def main() -> None:
    port, pack, site = int(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    prepare(pack, site)
    Handler.program = Program(pack, sys.argv[4], Path(sys.argv[5]))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
