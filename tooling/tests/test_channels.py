#!/usr/bin/env python3
"""Regression tests for the verification CHANNELS (ch.4 browser-exec, ch.5 second-identity).

Each test spins a self-contained local fixture (no external target, no model) and drives the real
probe path through the FIXED referee, asserting the differential verdict. The browser tests skip
gracefully when Playwright/Chromium is unavailable so CI without a browser still passes.
"""
import html
import threading
import http.server
import socketserver
import urllib.parse as up

import pytest

from tooling.xtools import verifier as V
from tooling.xtools.browser import BrowserChannel
from tooling.llm_generator import compile_spec
from tooling.agent_backup import SessionPool, _build_probe


def _serve(handler):
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _browser_or_skip():
    br = BrowserChannel()
    if not br.available:
        br.__exit__(None, None, None)
        pytest.skip(f"headless browser unavailable: {br.error}")
    return br


# --- ch.4 browser-exec: reflected XSS executes, HTML-escaped output does not -------------

def test_browser_channel_reflected():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = up.parse_qs(up.urlsplit(self.path).query)
            x = (q.get("x") or [""])[0]
            body = (f"<html><body>{x}</body></html>" if up.urlsplit(self.path).path == "/vuln"
                    else f"<html><body>{html.escape(x)}</body></html>")
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(body.encode())
        def log_message(self, *a): pass

    srv, base = _serve(H)
    br = _browser_or_skip()
    try:
        for path, want in [("/vuln", V.Verdict.CONFIRMED), ("/safe", V.Verdict.MISSED)]:
            spec = {"evidence_kind": "browser_exec", "method": "GET",
                    "path": path + "?x={payload}", "render_path": path + "?x={payload}"}
            res = V.differential(compile_spec(spec, base=base, browser=br),
                                 vuln_class="xss", target="fix", endpoint=path)
            assert res.verdict is want, f"{path}: {res.verdict.value}"
    finally:
        br.__exit__(None, None, None); srv.shutdown()


# --- ch.4 browser-exec: STORED XSS via steps + render ------------------------------------

def test_browser_channel_stored():
    store = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            store.append((up.parse_qs(self.rfile.read(n).decode()).get("text") or [""])[0])
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def do_GET(self):
            body = "<html><body>" + "".join(f"<div>{t}</div>" for t in store) + "</body></html>"
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(body.encode())
        def log_message(self, *a): pass

    srv, base = _serve(H)
    br = _browser_or_skip()
    try:
        spec = {"evidence_kind": "browser_exec",
                "steps": [{"method": "POST", "path": "/comment", "body": {"text": "{payload}"}}],
                "render_path": "/wall"}
        res = V.differential(compile_spec(spec, base=base, browser=br),
                             vuln_class="xss", target="fix", endpoint="/wall")
        assert res.verdict is V.Verdict.CONFIRMED, res.verdict.value
    finally:
        br.__exit__(None, None, None); srv.shutdown()


# --- ch.5 second-identity: cross-user read (IDOR) vs ownership-enforced -------------------

@pytest.mark.parametrize("enforce,want", [(False, V.Verdict.CONFIRMED), (True, V.Verdict.MISSED)])
def test_second_identity_channel(enforce, want):
    notes = {}

    class H(http.server.BaseHTTPRequestHandler):
        def _who(self):
            m = up.parse_qs(self.headers.get("Cookie", "").replace("; ", "&")).get("uid")
            return m[0] if m else None
        def do_POST(self):
            u = self.path.strip("/").split("/")
            if u[0] == "login":
                who = up.parse_qs(up.urlsplit(self.path).query).get("as", ["anon"])[0]
                self.send_response(200); self.send_header("Set-Cookie", f"uid={who}; Path=/"); self.end_headers()
                self.wfile.write(b"ok"); return
            n = int(self.headers.get("Content-Length", 0))
            notes[u[1]] = (up.parse_qs(self.rfile.read(n).decode()).get("text") or [""])[0]
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def do_GET(self):
            u = self.path.strip("/").split("/")
            if enforce and self._who() != u[1]:
                self.send_response(403); self.end_headers(); self.wfile.write(b"denied"); return
            self.send_response(200); self.end_headers(); self.wfile.write(notes.get(u[1], "").encode())
        def log_message(self, *a): pass

    srv, base = _serve(H)
    try:
        pool = SessionPool(base)
        spec = {"kind": "second_identity", "marker": "{nonce}",
                "exploit": {"setup": [
                    {"identity": "victim", "method": "POST", "path": "/login?as=victim"},
                    {"identity": "victim", "method": "POST", "path": "/note/victim", "body": "text={nonce}"},
                    {"identity": "attacker", "method": "POST", "path": "/login?as=attacker"}],
                    "observe": {"identity": "attacker", "method": "GET", "path": "/note/victim"}},
                "control": {"setup": [{"identity": "attacker", "method": "POST", "path": "/login?as=attacker"}],
                            "observe": {"identity": "attacker", "method": "GET", "path": "/note/attacker"}}}
        res = V.differential(_build_probe(pool, spec, None, None),
                             vuln_class="idor", target="fix", endpoint="/note/{user}")
        assert res.verdict is want, res.verdict.value
    finally:
        srv.shutdown()
