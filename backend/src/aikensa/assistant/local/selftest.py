"""What a model can do, checked on this PC before it is used: load, answer in Japanese, use a command, see a
picture."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from typing import Any

import cv2
import numpy as np

from aikensa.assistant.local.downloads import now
from aikensa.assistant.local.gpu import GB, Gpu
from aikensa.assistant.local.llama import Answer, LlamaServer, Stopped
from aikensa.assistant.local.models import SelfTest
from aikensa.imageio import encode_jpeg

_TOOL = {
    "type": "function",
    "function": {
        "name": "get_production_summary",
        "description": "Production of one day: inspected, OK, NG.",
        "parameters": {
            "type": "object",
            "properties": {"day": {"type": "string", "description": "YYYY-MM-DD"}},
            "required": ["day"],
        },
    },
}


def _ask(server: LlamaServer, content: Any, stop: threading.Event, **kw: Any) -> Answer:
    out = Answer()
    for _ in server.ask([{"role": "user", "content": content}], out, stop, temperature=0.1, **kw):
        pass
    return out


def self_test(server: LlamaServer, gpu: Gpu, stop: threading.Event) -> SelfTest:
    """Starts ``server``, asks the questions and stops it again. Only "stopped" is raised; every other problem
    is in the result."""
    res = SelfTest(ok=False, at=now())
    before = gpu.memory()
    try:
        t0 = time.monotonic()
        server.start(stop)
        res.load_s = round(time.monotonic() - t0, 1)
        a = _ask(
            server,
            "製品のクリップを検査する目的を、日本語の短い文で二つ説明してください。",
            stop,
            max_tokens=200,
        )
        res.tokens_per_s = round(a.tokens_per_s, 1) if a.tokens_per_s else None
        res.japanese = len(re.findall(r"[ぁ-ん]", a.text)) >= 10
        a = _ask(
            server,
            "2026-12-15 は何本検査しましたか？ 必ずツールで調べてください。",
            stop,
            tools=[_TOOL],
            max_tokens=200,
        )
        try:
            args = [json.loads(c["arguments"] or "{}") for c in a.calls]
            res.tools = any(
                c["name"] == "get_production_summary" and x.get("day") == "2026-12-15"
                for c, x in zip(a.calls, args, strict=True)
            )
        except (ValueError, AttributeError):
            res.tools = False
        if server.mmproj is not None:
            img = np.full((448, 448, 3), 255, np.uint8)
            cv2.circle(img, (224, 224), 150, (0, 0, 255), -1)
            url = "data:image/jpeg;base64," + base64.b64encode(encode_jpeg(img, 90)).decode()
            q = "この絵の図形の形と色は何ですか？ 一文で答えてください。"
            a = _ask(
                server,
                [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": q}],
                stop,
                max_tokens=100,
            )
            res.picture = "赤" in a.text and bool(re.search(r"円|丸|まる", a.text))
        after = gpu.memory()
        if before and after:
            res.memory_gb = round((after.used - before.used) / GB, 2)
        res.ok = res.japanese
        if not res.ok:
            res.error = "it did not answer in Japanese"
    except Stopped:
        raise
    except Exception as exc:
        res.error = str(exc) or type(exc).__name__
    finally:
        server.stop()
    return res
