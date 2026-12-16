"""Stands in for the voice process in the tests: the "sound" it gets is text (UTF-16), what it says is
text too. Usage: fake_voice.py <port>"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

KEY = os.environ["LLAMA_API_KEY"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None: ...

    def _send(self, data: bytes) -> None:
        self.send_response(200 if self.headers["Authorization"] == f"Bearer {KEY}" else 401)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.startswith("/listen"):
            self._send(json.dumps({"text": body.decode("utf-16-le")}).encode())
        else:
            d = json.loads(body)
            self._send(f"{d['lang']} {d['style']} {d['text']}".encode())


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
