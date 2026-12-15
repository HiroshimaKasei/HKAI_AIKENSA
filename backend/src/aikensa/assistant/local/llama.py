"""The AI model as a child process (llama.cpp ``llama-server``) and the questions to it.

It listens on 127.0.0.1 only, on a free port, and answers only with a key made for this start. It is tied to
AIKENSA (:mod:`.winproc`) and can be frozen while an inspection runs. Its output goes to
``data/logs/assistant/llama-server.log``.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import logging
import os
import secrets
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aikensa.assistant.local import winproc

log = logging.getLogger(__name__)

START_TIMEOUT_S = 180.0


class LlamaError(RuntimeError):
    pass


class Stopped(LlamaError):
    """The person (or the program) stopped the answer."""


@dataclass
class Answer:
    text: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)  # {id, name, arguments: str}
    prompt_tokens: int = 0  # of the whole prompt, also what was already in memory
    read_tokens: int = 0  # really read for this answer
    answer_tokens: int = 0
    tokens_per_s: float | None = None


class LlamaServer:
    def __init__(
        self,
        exe: Path,
        model: Path,
        log_file: Path,
        context: int,
        threads: int = 4,
        thinking_tokens: int = 1200,
        mmproj: Path | None = None,
    ) -> None:
        self.exe, self.model, self.log_file = exe, model, log_file
        self.context, self.threads, self.thinking_tokens = context, threads, thinking_tokens
        self.mmproj = mmproj
        self.port = 0
        self.p: subprocess.Popen[bytes] | None = None
        self._key = secrets.token_urlsafe(24)
        self._lock = threading.Lock()  # freeze / thaw / stop
        self._frozen = False
        self._log: Any = None

    # -- process ---------------------------------------------------------------------------------
    def command(self) -> list[str]:
        cmd = [
            str(self.exe), "-m", str(self.model), "-ngl", "all", "--fit", "off", "-c", str(self.context),
            "-np", "1", "--jinja", "--cache-ram", "0", "-b", "512", "-ub", "256", "-t", str(self.threads),
            "--reasoning-budget", str(self.thinking_tokens), "--offline", "--no-ui", "--no-slots",
            "--host", "127.0.0.1", "--port", str(self.port),
        ]  # fmt: skip
        if self.mmproj:
            cmd += ["--mmproj", str(self.mmproj), "--image-max-tokens", "1024"]
        return cmd

    def start(self, cancel: threading.Event | None = None, timeout: float = START_TIMEOUT_S) -> None:
        """Start and wait until the model is loaded. Raises LlamaError with the last lines of its log."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        self._log = self.log_file.open("wb")
        flags = 0
        if os.name == "nt":  # no window; less CPU priority than the inspection
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        self.p = subprocess.Popen(
            self.command(),
            stdout=self._log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            cwd=self.exe.parent,
            env={**os.environ, "LLAMA_API_KEY": self._key},
            creationflags=flags,
        )
        if not winproc.tie(self.p):
            log.warning("llama-server is not tied to this process")
        with self._lock:
            if self._frozen:  # an inspection began in this moment
                winproc.freeze(self.p)
        end = time.monotonic() + timeout
        while True:
            if cancel is not None and cancel.is_set():
                self.stop()
                raise Stopped("stopped")
            if self.p.poll() is not None:
                why = self.last_error()
                self.stop()
                raise LlamaError(f"the AI program ended: {why}")
            if self._healthy():
                return
            if time.monotonic() > end:
                self.stop()
                raise LlamaError("the AI model did not load in time")
            time.sleep(0.1)

    def _healthy(self) -> bool:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            c.request("GET", "/health")
            return c.getresponse().status == 200
        except OSError:
            return False
        finally:
            c.close()

    def last_error(self) -> str:
        """The lines of its log that say why, else the last ones."""
        try:
            lines = self.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "no log"
        bad = [ln for ln in lines if " E " in ln or "error" in ln.lower() or "failed" in ln.lower()]
        return " / ".join((bad or lines)[-3:])[-600:] or "no output"

    def alive(self) -> bool:
        return self.p is not None and self.p.poll() is None

    def stop(self) -> None:
        """Ends the process; its GPU memory is free when this returns."""
        with self._lock:
            p, self.p = self.p, None
            if p is not None and p.poll() is None:
                p.kill()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(15)
            if self._log is not None:
                self._log.close()
                self._log = None

    def freeze(self) -> None:
        with self._lock:
            if not self._frozen:
                self._frozen = True
                if self.p is not None and self.p.poll() is None:
                    winproc.freeze(self.p)

    def thaw(self) -> None:
        with self._lock:
            if self._frozen:
                self._frozen = False
                if self.p is not None and self.p.poll() is None:
                    winproc.thaw(self.p)

    # -- questions ---------------------------------------------------------------------------------
    def ask(
        self,
        messages: list[dict[str, Any]],
        out: Answer,
        stop: threading.Event,
        tools: list[dict[str, Any]] | None = None,
        think: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.1,
        may_call: bool = True,
        ends: tuple[str, ...] = (),
    ) -> Iterator[tuple[str, str]]:
        """Yields ("think" | "text", piece) while the model writes; ``out`` is filled on the way (the commands
        it wants come last). ``stop`` ends it within a moment: the connection is closed, the model stops.
        ``may_call`` False: it has to answer in words. ``ends``: texts at which the answer is over."""
        body: dict[str, Any] = {
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": max_tokens + (self.thinking_tokens if think else 0),
            "temperature": temperature,
            "top_p": 0.8,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": think},
        }
        if tools:
            body |= {"tools": tools, "tool_choice": "auto" if may_call else "none"}
        if ends:
            body["stop"] = list(ends)
        conn = http.client.HTTPConnection("127.0.0.1", self.port)  # no timeout: it may be frozen
        done = threading.Event()

        def watch() -> None:  # the read below blocks; closing the socket ends it
            while not done.wait(0.05):
                if stop.is_set() or not self.alive():
                    with contextlib.suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)
                    return

        calls: dict[int, dict[str, Any]] = {}
        try:
            conn.connect()
            sock = conn.sock  # conn forgets it when the answer ends with the connection
            threading.Thread(target=watch, name="llama-watch", daemon=True).start()
            head = {"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"}
            conn.request("POST", "/v1/chat/completions", json.dumps(body).encode(), head)
            res = conn.getresponse()
            if res.status != 200:
                raise LlamaError(_message(res.read()))
            while (line := res.readline()) and not stop.is_set():
                if not line.startswith(b"data: ") or line.rstrip().endswith(b"[DONE]"):
                    continue
                d = json.loads(line[6:])
                if d.get("error"):
                    raise LlamaError(_message(line[6:]))
                self._numbers(d, out)
                if not d.get("choices"):
                    continue
                delta = d["choices"][0].get("delta") or {}
                if piece := delta.get("reasoning_content"):
                    yield "think", piece
                if piece := delta.get("content"):
                    out.text += piece
                    yield "text", piece
                for c in delta.get("tool_calls") or []:
                    e = calls.setdefault(c.get("index", 0), {"id": "", "name": "", "arguments": ""})
                    f = c.get("function") or {}
                    e["id"] = e["id"] or c.get("id") or ""
                    e["name"] += f.get("name") or ""
                    e["arguments"] += f.get("arguments") or ""
            if stop.is_set():
                raise Stopped("stopped")
            if not self.alive():
                raise LlamaError("the AI program ended")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if stop.is_set():
                raise Stopped("stopped") from None
            raise LlamaError("the AI program ended" if not self.alive() else str(exc)) from None
        finally:
            done.set()
            conn.close()
        out.calls = [{**c, "id": c["id"] or f"call_{i}"} for i, c in sorted(calls.items())]

    @staticmethod
    def _numbers(d: dict[str, Any], out: Answer) -> None:
        if u := d.get("usage"):
            out.prompt_tokens = u.get("prompt_tokens") or out.prompt_tokens
            out.answer_tokens = u.get("completion_tokens") or out.answer_tokens
        if t := d.get("timings"):
            out.read_tokens = t.get("prompt_n") or 0
            out.tokens_per_s = t.get("predicted_per_second")


def _message(raw: bytes) -> str:
    try:
        e = json.loads(raw).get("error")
        return str(e.get("message") if isinstance(e, dict) else e)[:400]
    except (ValueError, AttributeError):
        return raw.decode("utf-8", "replace")[:400]
