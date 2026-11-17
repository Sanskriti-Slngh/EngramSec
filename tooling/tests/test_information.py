#!/usr/bin/env python3
"""Tests for the information agent: deterministic readers (HTML form, OpenAPI), the GATE + proximity,
the no-stuck fallback (returns the best deterministic partial + a diagnosis when the model is
unavailable), and -- only when an OpenAI key is present -- the model-backup saturation loop.
All hermetic (local fixture); the model leg skips cleanly without a key."""
import json
import threading
import http.server
import socketserver
import urllib.parse as up

import pytest

from tooling import information as I
from tooling.llm_generator import _load_key

OPENAPI = {"openapi": "3.0.0",
           "components": {"schemas": {"Widget": {"properties": {"name": {}, "color": {}}}}},
           "paths": {"/api/widget": {"post": {"requestBody": {"content": {
               "application/json": {"schema": {"$ref": "#/components/schemas/Widget"}}}}}}}}


class _App(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        p = up.urlsplit(self.path).path
        if p in ("/signup", "/api/signup"):
            body = ('<html><form action="/api/signup" method="post">'
                    '<input name="username"><input name="password"></form></html>'); ct = "text/html"
        elif p == "/openapi.json":
            body = json.dumps(OPENAPI); ct = "application/json"
        else:
            body = "ok"; ct = "text/plain"
        self.send_response(200); self.send_header("Content-Type", ct); self.end_headers(); self.wfile.write(body.encode())

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); raw = self.rfile.read(n).decode()
        data = (json.loads(raw) if self.headers.get("Content-Type", "").startswith("application/json")
                else dict(up.parse_qsl(raw)))
        if self.path == "/api/signup":
            if "invite" not in data:
                self.send_response(400); self.end_headers()
                self.wfile.write(b'{"error":"missing required field: invite"}'); return
            self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok":true}'); return
        self.send_response(404); self.end_headers()

    def log_message(self, *a): pass


@pytest.fixture(scope="module")
def app():
    srv = socketserver.TCPServer(("127.0.0.1", 0), _App)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_html_form_reader(app):
    forms = I.from_html_forms(app, "/signup")
    assert forms and forms[0].path == "/api/signup" and forms[0].fields == ["username", "password"]


def test_openapi_reader(app):
    oa = I.from_openapi(app)
    assert any(c.path == "/api/widget" and set(c.fields) == {"name", "color"} for c in oa)


def test_gate_proximity_missing_field(app):
    c = I.from_html_forms(app, "/api/signup")[0]            # {username, password} -- missing 'invite'
    accepted, status, body, prox = I.gate(app, c)
    assert not accepted and status == 400 and prox == pytest.approx(0.6)  # 400 that NAMES the gap = close


def test_no_stuck_without_model(app, monkeypatch):
    # with the model disabled, discover must NOT hang or fabricate: it returns the best deterministic
    # partial, accepted=False, with a diagnosis -- the no-stuck guarantee.
    monkeypatch.setattr(I, "_model_refine", lambda *a, **k: None)
    s = I.discover(app, path="/api/signup", vuln_class="mass-assignment", max_iters=3)
    assert s.accepted is False and set(s.fields) == {"username", "password"} and s.diagnosis


@pytest.mark.skipif(not _load_key(), reason="no OpenAI key for the model-backup leg")
def test_model_backup_fills_missing_field(app):
    s = I.discover(app, path="/api/signup", vuln_class="mass-assignment", max_iters=4)
    assert s.accepted and "invite" in s.fields and s.source == "model"
