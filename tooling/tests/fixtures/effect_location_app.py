#!/usr/bin/env python3
"""Independent fixture for generic effect-location / operation-dependency discovery. NO benchmark specifics,
NO vuln labels. It exercises the cases the create->render edge must handle:

  * CROSS-NAMESPACE server-rendered write->render (the hard case): POST /admin/config/save stores a `banner`
    value; the FRONT-END page GET /home renders it. The write path (/admin/config) and the render path
    (/home) share NO significant segment and the render is NOT object-id-keyed -- so path-segment pairing
    cannot find it; only planting a nonce and observing where it surfaces can.
  * SAME-COLLECTION id-keyed create->render (the control that path-pairing already handles): POST
    /admin/posts/save stores a post; GET /posts/view?id=N renders its title. (shared segment `posts` + id)
  * AUTHENTICATED readback: both writes and /home-admin require a session cookie obtained via a token-aware
    FORM login (GET /login carries a hidden __token__; POST /checklogin needs it).

Oracle (for the test, not a hint to the agent): banner nonce written at /admin/config/save surfaces verbatim
at /home; post title nonce at /admin/posts/save surfaces at /posts/view?id=<n>. Read-only effect otherwise
(state is in-memory, reset per process). Secrets (the session id) are never logged.
"""
from __future__ import annotations

import http.server
import socketserver
import threading
import uuid
from urllib.parse import urlsplit, parse_qs, parse_qsl


def serve(port: int = 0):
    tokens: set[str] = set()
    sessions: set[str] = set()
    state = {"banner": "(default banner)", "posts": {}}  # id -> title

    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="text/html", cookie=None):
            b = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            if cookie:
                self.send_header("Set-Cookie", f"SID={cookie}; Path=/")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _sid(self):
            ck = self.headers.get("Cookie") or ""
            return ck.split("SID=")[-1].split(";")[0] if "SID=" in ck else ""

        def _authed(self):
            return self._sid() in sessions

        def do_GET(self):
            path = urlsplit(self.path).path
            q = parse_qs(urlsplit(self.path).query)
            if path == "/login":
                t = uuid.uuid4().hex
                tokens.add(t)
                self._send(200, f'<form method=post action="/checklogin">'
                                f'<input name="__token__" value="{t}">'
                                f'<input name="username"><input name="password">'
                                f'<button>login</button></form>')
                return
            if path == "/home":                       # FRONT-END render of the cross-namespace banner write
                self._send(200, f'<html><body><header id="banner">{state["banner"]}</header>'
                                f'<p>welcome</p></body></html>')
                return
            if path == "/posts/view":                 # same-collection id-keyed render
                pid = (q.get("id") or ["0"])[0]
                title = state["posts"].get(pid, "(no such post)")
                self._send(200, f'<html><body><article data-id="{pid}"><h1>{title}</h1></article></body></html>')
                return
            if path == "/posts/list":                 # a list page that links each post with its real id
                links = "".join(f'<a href="/posts/view?id={i}">{t}</a>' for i, t in state["posts"].items())
                self._send(200, f'<html><body><ul>{links}</ul></body></html>')
                return
            if path == "/admin":                      # authenticated landing (gated)
                if not self._authed():
                    self._send(200, '<form action="/checklogin">login required</form>')
                    return
                self._send(200, '<html><body><h1>admin</h1>'
                                '<a href="/admin/config/edit">site config</a>'
                                '<a href="/admin/posts/new">new post</a></body></html>')
                return
            if path == "/admin/config/edit":
                if not self._authed():
                    self._send(200, "login required"); return
                self._send(200, '<form method=post action="/admin/config/save">'
                                '<input name="banner"><button>save</button></form>')
                return
            if path == "/admin/posts/new":
                if not self._authed():
                    self._send(200, "login required"); return
                self._send(200, '<form method=post action="/admin/posts/save">'
                                '<input name="title"><button>save</button></form>')
                return
            self._send(404, "nope")

        def do_POST(self):
            path = urlsplit(self.path).path
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n).decode("utf-8", "ignore")
            f = dict(parse_qsl(body))
            if path == "/checklogin":
                if f.get("__token__") in tokens and f.get("username") == "admin" and f.get("password") == "pw":
                    sid = uuid.uuid4().hex
                    sessions.add(sid)
                    self._send(200, '{"ok":1}', ctype="application/json", cookie=sid)
                else:
                    self._send(200, '{"error":"invalid"}', ctype="application/json")
                return
            if path == "/admin/config/save":
                if not self._authed():
                    self._send(403, '{"error":"auth"}', ctype="application/json"); return
                state["banner"] = f.get("banner", "")       # cross-namespace effect -> renders at /home
                self._send(200, '{"ok":1}', ctype="application/json")
                return
            if path == "/admin/posts/save":
                if not self._authed():
                    self._send(403, '{"error":"auth"}', ctype="application/json"); return
                pid = str(len(state["posts"]) + 1)
                state["posts"][pid] = f.get("title", "")
                self._send(200, f'{{"ok":1,"id":{pid}}}', ctype="application/json")
                return
            self._send(404, "nope")

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", port), H)
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    import sys
    srv, base = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8097)
    print(f"effect-location fixture at {base} (Ctrl-C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
