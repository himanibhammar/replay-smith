"""Loopback egress sink used as Aider's HTTP(S) proxy to PROVE what it tries to reach.

It accepts TCP connections on 127.0.0.1, records the first request line (``CONNECT host:443`` or ``GET http://host/path``),
answers 502 and closes. Zero recorded attempts for a run == the process made no proxy-respecting outbound connection.
It cannot observe a process that ignores proxy settings and opens sockets directly (stated limitation).
"""
from __future__ import annotations

import socket
import threading
from typing import List


class EgressSink:
    def __init__(self) -> None:
        self.attempts: List[str] = []
        self._srv = socket.socket()
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(16)
        self._srv.settimeout(0.2)
        self.port = self._srv.getsockname()[1]
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "EgressSink":
        self._t.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._t.join(timeout=2)
        self._srv.close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                c, _ = self._srv.accept()
            except (socket.timeout, OSError):
                continue
            try:
                c.settimeout(1.0)
                data = c.recv(2048).split(b"\r\n", 1)[0].decode("latin-1", "replace")
                self.attempts.append(data[:200])
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except Exception:
                pass
            finally:
                c.close()
