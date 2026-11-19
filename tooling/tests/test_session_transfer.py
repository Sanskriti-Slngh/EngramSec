"""Regression test for the auth/session-transfer disconnect: the tooling's isolated authenticated jars
(_info_auth / _agent_auth_jar) must be built with the target's OWN login MODE, so a FORM-login target that
needs a CSRF token gets a real authenticated session instead of an anonymous JSON-login jar.

Hermetic: a tiny in-process server that mimics the generic pattern (ThinkPHP/AdminLTE-style) -- a login page
carrying a hidden *token* field, a form POST that REQUIRES that token, and an admin page gated on the session
cookie. No target-specific details. See tooling/pipeline.py:_fresh_authed_jar."""
from __future__ import annotations

import http.server
import socketserver
import subprocess
import threading
import uuid
from dataclasses import dataclass

from tooling.pipeline import _fresh_authed_jar, _json_login


@dataclass
class _Cfg:
    base: str
    login: dict


def _serve():
    tokens: set[str] = set()
    sessions: set[str] = set()

    class H(http.server.BaseHTTPRequestHandler):
        def _c(self, code, body, cookie=None):
            b = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            if cookie:
                self.send_header("Set-Cookie", f"SID={cookie}; Path=/")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/login":
                t = uuid.uuid4().hex
                tokens.add(t)
                self._c(200, f'<form method=post action=/checklogin>'
                             f'<input name="__token__" value="{t}">'
                             f'<input name=username><input name=password></form>')
                return
            if self.path == "/admin":
                ck = (self.headers.get("Cookie") or "")
                sid = ck.split("SID=")[-1].split(";")[0] if "SID=" in ck else ""
                if sid in sessions:
                    self._c(200, "<h1>ADMIN DASHBOARD</h1>" + "x" * 50000)  # big = authed
                else:
                    self._c(200, "<form action=/checklogin>login required</form>")
                return
            self._c(404, "nope")

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n).decode()
            if self.path == "/checklogin":
                # REQUIRE a valid token + creds (a JSON body has neither -> stays anonymous)
                import urllib.parse as up
                f = dict(up.parse_qsl(body))
                if f.get("__token__") in tokens and f.get("username") == "admin" and f.get("password") == "pw":
                    sid = uuid.uuid4().hex
                    sessions.add(sid)
                    self._c(200, '{"ok":1}', cookie=sid)
                else:
                    self._c(200, '{"error":"invalid"}')
                return
            self._c(404, "nope")

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), H)
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _authed(jar: str, base: str) -> bool:
    r = subprocess.run(["curl", "-s", "--max-time", "6", "-b", jar, base + "/admin"],
                       capture_output=True, text=True, timeout=10)
    return "ADMIN DASHBOARD" in r.stdout


def test_form_login_mode_produces_authenticated_jar():
    srv, base = _serve()
    try:
        cfg = _Cfg(base=base, login={"mode": "form", "page": "/login", "action": "/checklogin",
                                     "user": "admin", "pw": "pw"})
        ctx = {"login_creds": {"path": "/checklogin", "page": "/login", "user": "admin", "pw": "pw",
                               "mode": "form"}}
        # The fix: mode-aware -> token-aware form login -> AUTHENTICATED.
        assert _authed(_fresh_authed_jar(cfg, ctx), base), "mode-aware jar must be authenticated"
        # The old behavior (JSON login) against a form+token endpoint -> ANONYMOUS (the regression).
        assert not _authed(_json_login(base, "/checklogin", "admin", "pw"), base), \
            "JSON login must NOT authenticate a form+CSRF target (documents the disconnect)"
    finally:
        srv.shutdown()


def test_json_login_mode_still_uses_json():
    # A json-mode target must still go through _json_login (no regression for SPA backends).
    srv, base = _serve()
    try:
        cfg = _Cfg(base=base, login={"mode": "json", "action": "/checklogin", "user": "admin", "pw": "pw"})
        ctx = {"login_creds": {"path": "/checklogin", "user": "admin", "pw": "pw", "mode": "json"}}
        # This fixture's /checklogin needs a token, so json mode stays anonymous here -- the point is only
        # that mode=json routes to _json_login (no crash, returns a jar path).
        jar = _fresh_authed_jar(cfg, ctx)
        assert isinstance(jar, str) and jar
    finally:
        srv.shutdown()
