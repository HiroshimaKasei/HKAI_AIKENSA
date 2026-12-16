"""Stands in for llama-server in the tests: the same protocol, answers by rule. Every question it gets is
written to ``<log>``. Usage: fake_llama.py <port> <log> <model file>"""

from __future__ import annotations

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PORT, LOG, MODEL = int(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]).read_bytes()
KEY = os.environ["LLAMA_API_KEY"]


def answer(body: dict[str, Any]) -> tuple[list[str], list[tuple[str, dict[str, Any]]], float]:
    """(pieces of text, commands, seconds between pieces)"""
    last = body["messages"][-1]
    if any("なんども" in str(m["content"]) for m in body["messages"][-9:]):
        if body.get("tool_choice") != "none":
            return [], [("get_production_summary", {})], 0
        return ["これで答えます。"], [], 0
    if "だまって" in str(last["content"]):
        return [], [], 0
    if last["role"] == "tool":
        data = last["content"]
        if data.startswith("DONE"):
            return ["しました。"], [], 0
        if "error" in data or "not done" in data.lower():
            return ["それは", "できません。"], [], 0
        ok = json.loads(data).get("ok") if data.startswith("{") else None
        return ["調べました。" if ok is None else f"良品は {ok} 本です。"], [], 0
    q = last["content"]
    if isinstance(q, list):
        return ["赤い丸です。"], [], 0
    if "検査する目的" in q:
        return (
            [
                "It is an AI."
                if b"english" in MODEL
                else "クリップのつけわすれをみつけて、よいせいひんだけをおくります。"
            ],
            [],
            0,
        )
    if "必ずツール" in q:
        return [], [("get_production_summary", {"day": "2026-12-15"})], 0
    if "今日は何本" in q:
        return ["調べますね。"], [("get_production_summary", {})], 0
    if "うそ" in q:
        return ["良品は 91", "73 本です。", "検査画面を見てください。"], [], 0
    if "品番をおしえて" in q:  # announces it, and does it when told to
        return (["これから変えます:\n"], [], 0)
    if "456に" in q or (
        "Call the tool now" in q and any("456に" in str(m["content"]) for m in body["messages"])
    ):
        return ["社員番号を 456 に変更しました。"], [], 0  # it did not
    if "Call the tool now" in q:
        return [], [("select_part", {"part": "TP1"})], 0
    if "こわれて" in q:
        return ["むかし、", *["カメラ、"] * 300], [], 0.01
    if "画面をひらく" in q:
        return ["検査結果の画面です。"], [("offer_page", {"page": "results"})], 0
    if "TP1にかえて検査" in q:
        return [], [("select_part", {"part": "TP1"}), ("press_inspect", {})], 0
    if "検査してください" in q or "検査のやり方" in q:
        return [], [("press_inspect", {})], 0
    if "社員番号をかえて" in q:
        return [], [("set_employee_number", {"value": "1064"})], 0
    if "TP1にして" in q:
        return [], [("select_part", {"part": "TP1"})], 0
    if "ながく" in q:
        return ["つづきます。\n"] * 400, [], 0.03
    return ["わかりました。"], [], 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None: ...

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers["Authorization"] != f"Bearer {KEY}":
            self.send_response(401)
            self.end_headers()
            return
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
        self.send_response(200)
        self.end_headers()
        pieces, calls, wait = answer(body)
        try:
            for p in pieces:
                self.send({"choices": [{"delta": {"content": p}}]})
                time.sleep(wait)
            for i, (name, args) in enumerate(calls):
                f = {"name": name, "arguments": json.dumps(args)}
                self.send(
                    {"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"c{i}", "function": f}]}}]}
                )
            self.send({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                       "timings": {"prompt_n": 5, "predicted_per_second": 99.0}})  # fmt: skip
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"stopped": True}) + "\n")

    def send(self, d: dict[str, Any]) -> None:
        self.wfile.write(b"data: " + json.dumps(d).encode() + b"\n\n")
        self.wfile.flush()


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
