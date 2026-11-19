#!/usr/bin/env python3
"""Hermetic fixture exercising GENERIC cross-zone effect-location (no site specifics).

One app, several legitimately-distinct (entry point, session) views of the SAME state, so the tests can pin:
  1. ADMIN WRITE -> ANONYMOUS PUBLIC RENDER: POST /admin/tpl/save edits a template keyed by `filename`
     (an EXISTING template -- the identifier prerequisite); the edited `footer` template renders inside the
     PUBLIC home page GET / read ANONYMOUSLY. No shared route/id/session between write and render.
  2. ADMIN WRITE -> SPA/CLIENT-ROUTED RENDER: the same content is also served as JSON at GET /api/tpl/{id}
     (a client-routed surface), so a nonce-search over observed read surfaces still correlates it.
  3. SUCCESSFUL HTTP, NO PERSISTENCE: POST /admin/noop/save returns {"code":1} but stores nothing -> the
     write SUCCEEDS yet no surface ever shows the nonce (WRITE_VALIDATED_EFFECT_UNLOCATED, not a false edge).
  4. PERSISTED-BUT-HIDDEN-BY-PUBLICATION: POST /admin/draft/save stores a DRAFT; GET /draft/preview shows it
     ONLY to the admin session; the PUBLIC GET / does NOT show it until published. So an effect visible only
     in the authenticated context must NOT be reported as a PUBLIC effect (per-session provenance).
  5. FALSE NONCE REFLECTION: GET /echo?q=... reflects its query param verbatim. A correlation search must not
     be fooled into calling this a stored effect (the search never places the nonce in a request URL).

login: admin/pw (form). The template store starts with existing templates so an EDIT (not create) is valid.
"""
from __future__ import annotations

import http.server
import json
import re
import threading
import uuid
from urllib.parse import urlsplit, parse_qs

_TEMPLATES = {"footer": "<footer>default footer</footer>", "header": "<header>default</header>"}
_DRAFT = {"body": ""}
_PUBLISHED = {"on": False}
_SESSIONS: set[str] = set()


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8", cookie=None):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        if cookie:
            self.send_header("Set-Cookie", f"sid={cookie}; Path=/")
        self.end_headers()
        self.wfile.write(b)

    def _sid(self):
        m = re.search(r"sid=([a-f0-9]+)", self.headers.get("Cookie", "") or "")
        return m.group(1) if m else ""

    def _authed(self):
        return self._sid() in _SESSIONS

    def _body(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(n).decode("utf-8", "replace") if n else ""
        return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}

    def do_GET(self):
        u = urlsplit(self.path)
        p, q = u.path, parse_qs(u.query)
        if p == "/" or p == "/index.html":
            # PUBLIC home: renders the footer+header templates. Draft body only if PUBLISHED.
            draft = _DRAFT["body"] if _PUBLISHED["on"] else ""
            return self._send(200, f"<html><body>home{_TEMPLATES['header']}{_TEMPLATES['footer']}{draft}"
                                   "<a href='/api/tpl/footer'>api</a></body></html>")
        if p.startswith("/api/tpl/"):
            name = p.rsplit("/", 1)[-1]
            return self._send(200, json.dumps({"filename": name, "content": _TEMPLATES.get(name, "")}),
                              ctype="application/json")
        if p == "/admin/tpl/edit":
            if not self._authed():
                return self._send(403, "forbidden")
            name = (q.get("id") or [""])[0]
            return self._send(200, f"<form><textarea name='content'>{_TEMPLATES.get(name,'')}</textarea></form>")
        if p == "/draft/preview":
            # authenticated-only preview of the unpublished draft (the hidden-by-publication surface)
            if not self._authed():
                return self._send(403, "forbidden")
            return self._send(200, f"<html>preview {_DRAFT['body']}</html>")
        if p == "/echo":
            return self._send(200, f"<p>you said: {(q.get('q') or [''])[0]}</p>")   # pure reflection
        return self._send(404, "nf")

    def do_POST(self):
        u = urlsplit(self.path)
        p = u.path
        if p == "/checklogin":
            f = self._body()
            if f.get("username") == "admin" and f.get("password") == "pw":
                sid = uuid.uuid4().hex
                _SESSIONS.add(sid)
                return self._send(200, json.dumps({"code": 1}), ctype="application/json", cookie=sid)
            return self._send(200, json.dumps({"code": 0, "msg": "bad"}), ctype="application/json")
        if not self._authed():
            return self._send(403, "forbidden")
        f = self._body()
        if p == "/admin/tpl/save":
            # EDIT an EXISTING template, keyed by `filename` (the identifier prerequisite). A non-existent
            # filename is rejected -- so a synthesized "probe" fails and the caller must seed a real one.
            name = f.get("filename", "")
            if name not in _TEMPLATES:
                return self._send(200, json.dumps({"code": 0, "msg": "文件不存在"}), ctype="application/json")
            _TEMPLATES[name] = f.get("content", "")
            return self._send(200, json.dumps({"code": 1, "msg": "saved"}), ctype="application/json")
        if p == "/admin/noop/save":
            return self._send(200, json.dumps({"code": 1, "msg": "saved"}), ctype="application/json")  # no persist
        if p == "/admin/draft/save":
            _DRAFT["body"] = f.get("content", "")
            return self._send(200, json.dumps({"code": 1, "msg": "saved"}), ctype="application/json")
        return self._send(404, "nf")


def serve(port=0):
    srv = http.server.HTTPServer(("127.0.0.1", port), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def reset():
    _TEMPLATES.clear()
    _TEMPLATES.update({"footer": "<footer>default footer</footer>", "header": "<header>default</header>"})
    _DRAFT["body"] = ""
    _PUBLISHED["on"] = False


def publish():
    _PUBLISHED["on"] = True
