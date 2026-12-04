"""Local fake Ollama HTTP server for deterministic client tests (no real model, no network beyond loopback)."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

DIGEST = "d" * 64


class FakeOllama:
    """mode: 'ok' | 'slow' (partial chunks then stall) | 'trickle' (a chunk every 0.3s, never finishes)."""

    def __init__(self, model: str, mode: str = "ok", stall_seconds: float = 60.0) -> None:
        self.model = model
        self.mode = mode
        self.stall_seconds = stall_seconds
        self.chat_requests: List[Dict[str, Any]] = []
        self.stop = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a: Any) -> None:  # silence
                pass

            def _json(self, obj: Any) -> None:
                body = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/api/tags":
                    self._json({"models": [{"name": outer.model, "digest": DIGEST, "size": 1, "details": {}}]})
                elif self.path == "/api/version":
                    self._json({"version": "0.0.0-fake"})
                else:
                    self.send_error(404)

            def _chunk(self, obj: Dict[str, Any]) -> None:
                data = (json.dumps(obj) + "\n").encode()
                self.wfile.write(f"{len(data):X}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", "0"))
                outer.chat_requests.append(json.loads(self.rfile.read(n) or b"{}"))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                m = outer.model
                try:
                    self._chunk({"model": m, "message": {"role": "assistant", "content": "par"}, "done": False})
                    self._chunk({"model": m, "message": {"role": "assistant", "content": "tial"}, "done": False})
                    if outer.mode == "slow":
                        outer.stop.wait(outer.stall_seconds)
                    elif outer.mode == "trickle":
                        t0 = time.monotonic()
                        while not outer.stop.wait(0.3) and time.monotonic() - t0 < outer.stall_seconds:
                            self._chunk({"model": m, "message": {"role": "assistant", "content": "."}, "done": False})
                    if outer.mode == "ok":
                        self._chunk({"model": m, "message": {"role": "assistant", "content": "!"}, "done": True,
                                     "done_reason": "stop", "prompt_eval_count": 7, "eval_count": 3})
                        self.wfile.write(b"0\r\n\r\n")
                except (BrokenPipeError, ConnectionError, OSError):
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "FakeOllama":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()
