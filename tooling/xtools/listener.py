#!/usr/bin/env python3
"""Attacker-controlled out-of-band HTTP listener.

This is the attacker-establishable signal for SSRF (and any blind class with an
OOB channel). The attacker stands up a listener it fully controls, embeds a unique
nonce in the URL it feeds to the target, and confirms the exploit ONLY when its own
listener log receives a request carrying that nonce. The target's response is never
consulted -- the proof is the callback, which only happens if the server really
reached out.

Two bind modes:
  * host    -- bind on the host; the target reaches it via host.docker.internal.
  * network -- run as a throwaway container on the target's docker network (set up
               by run_report; this module just records hits either way).
"""
from __future__ import annotations

import http.server
import socketserver
import threading
import time
import uuid


class _Handler(http.server.BaseHTTPRequestHandler):
    def _record(self):
        self.server.hits.append({"path": self.path, "t": time.time(),
                                 "client": self.client_address[0]})
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.end_headers()
        # a tiny valid PNG so image-fetching SSRF sinks accept the response
        self.wfile.write(b"\x89PNG\r\n\x1a\n")

    do_GET = _record
    do_POST = _record
    do_HEAD = _record

    def log_message(self, *a):  # silence
        pass


class OOBListener:
    """Context manager. `.url(token)` returns a listener URL tagged with a nonce;
    `.received(token)` is True once a request carrying that nonce arrives."""

    def __init__(self, host: str = "0.0.0.0", port: int = 0, advertise_host: str | None = None):
        self._srv = socketserver.TCPServer((host, port), _Handler, bind_and_activate=False)
        self._srv.allow_reuse_address = True
        self._srv.hits = []
        self._srv.server_bind()
        self._srv.server_activate()
        self.port = self._srv.server_address[1]
        self.advertise_host = advertise_host or "host.docker.internal"
        self._t = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._srv.shutdown()
        self._srv.server_close()

    def new_token(self) -> str:
        return f"oob-{uuid.uuid4().hex[:12]}"

    def url(self, token: str, ext: str = ".png") -> str:
        return f"http://{self.advertise_host}:{self.port}/{token}{ext}"

    def received(self, token: str) -> bool:
        return any(token in h["path"] for h in self._srv.hits)

    @property
    def hits(self):
        return list(self._srv.hits)
