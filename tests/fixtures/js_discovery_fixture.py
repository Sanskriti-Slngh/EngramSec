#!/usr/bin/env python3
"""A2/A10 development fixture (spec Tier A): JS-driven discovery at SCALE, with NO target-specific hooks.

Reproduces, generically, the mechanism AND the scale that made real admin apps hard -- without any of
their code, labels, routes, or framework names:

  * a dashboard whose left menu is a COLLAPSED disclosure tree of N groups. Each group toggle is an
    href="#" anchor with NO aria and NO data-* hint -- just a hidden adjacent <ul> of section links
    (display:none until the toggle is clicked). This matches a classic treeview (e.g. AdminLTE) where
    the disclosure affordance is purely structural: the control that reveals hidden navigation.
  * each group hides one SECTION listing (/sec{i}); reaching it requires expanding that group first.
  * each section's "new" control is a no-href <button onclick> that opens a MODAL whose body is a
    same-origin IFRAME holding the editor FORM (POST /sec{i}/create) -- no URL change, no href.
  * each section lists several rows, each with its own no-href edit <button onclick> (stale-handle
    coverage: every row must remain attemptable, not only the first).
  * a decoy group reveals only text (a disclosure that must NOT become a valuable state), and a decoy
    button only animates (ACTION_NO_EFFECT).

Scale matters: with N groups and a transition budget below full coverage, an explorer that deprioritizes
the hidden-nav toggles reaches only the sections whose links are already visible, and MISSES the rest.
The functionality GRAPH is known (oracle): section i's editor form is POST /sec{i}/create, reached by
dashboard -> expand group i -> /sec{i} -> open modal -> capture the form. Everything is label-neutral/
structural. Read-only safe: POST just echoes, nothing persists, so no snapshot/restore is needed.
"""
from __future__ import annotations

import http.server
import socketserver
import threading
from urllib.parse import urlsplit, parse_qs

# Distinct word labels per group (like a real admin menu: Content / System / Users / ...), so a label
# normalizer cannot collapse them into one signature -- the realistic case. Section i == NAMES[i-1].
NAMES = ["content", "system", "users", "products", "orders",
         "tickets", "reports", "pages", "media", "catalog"]
N_GROUPS = len(NAMES)

_PAGE = "<!doctype html><html><head><meta charset=utf-8><title>{title}</title></head><body>{body}</body></html>"


def _menu() -> str:
    # N groups, each an href="#" toggle (NO aria, NO data-*) followed by a hidden <ul> of section links.
    groups = []
    for i, nm in enumerate(NAMES, 1):
        groups.append(
            f'<li class="grp"><a href="#" class="toggle">{nm.title()} area</a>'
            f'<ul class="sub" style="display:none"><li><a href="/sec{i}">{nm.title()} list</a></li></ul></li>')
    groups.append('<li class="grp"><a href="#" class="toggle">About us</a>'
                  '<ul class="sub" style="display:none"><li><span>just text</span></li></ul></li>')
    return (f'<nav id="side"><ul class="tree">{"".join(groups)}</ul></nav>'
            '<script>'
            # generic structural disclosure: a toggle reveals its NEXT sibling <ul> in place (no nav)
            'document.querySelectorAll("a.toggle").forEach(t=>t.addEventListener("click",e=>{'
            'e.preventDefault();var u=t.nextElementSibling;'
            'if(u)u.style.display=(u.style.display==="none"?"block":"none");}));'
            '</script>')


_MODAL_JS = ('<div id="overlay" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,.4)">'
             '<div id="modal" style="margin:5% auto;width:70%;height:80%;background:#fff">'
             '<iframe id="ed" style="width:100%;height:100%;border:0"></iframe></div></div>'
             '<script>function openEditor(src){document.getElementById("overlay").style.display="block";'
             'document.getElementById("ed").src=src;}'
             'document.getElementById("wiggle")?.addEventListener("click",function(){'
             'this.style.transform="translateX(3px)";});</script>')


class _Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, title, body, code=200):
        html = _PAGE.format(title=title, body=body).encode()
        self.send_response(code); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html))); self.end_headers(); self.wfile.write(html)

    def do_GET(self):
        path = urlsplit(self.path).path
        q = parse_qs(urlsplit(self.path).query)
        if path == "/":
            self._send("Dashboard", _menu() + "<main><h1>Dashboard</h1><p>pick a section</p></main>")
            return
        if path.startswith("/sec") and "/" not in path[1:].split("sec", 1)[1]:
            i = path[4:]
            rows = "".join(
                f'<tr><td>Item {i}.{r}</td><td><button type="button" '
                f'onclick="openEditor(\'/sec{i}/edit?id={r}\')">row-edit</button></td></tr>'
                for r in range(1, 4))
            body = (_menu() + f"<main><h1>Section {i}</h1>"
                    f'<button type="button" onclick="openEditor(\'/sec{i}/new\')">primary</button> '
                    '<button type="button" id="wiggle">decoy</button>'
                    f"<table>{rows}</table></main>" + _MODAL_JS)
            self._send(f"Section {i}", body)
            return
        if path.endswith("/new"):
            sec = path.split("/")[1]
            self._send("New", f'<form method="post" action="/{sec}/create">'
                       '<input name="title"><textarea name="body"></textarea>'
                       '<select name="category"><option value="1">one</option></select>'
                       '<input type="hidden" name="sort" value="0">'
                       '<button type="submit">save</button></form>')
            return
        if path.endswith("/edit"):
            sec = path.split("/")[1]; wid = (q.get("id") or ["0"])[0]
            self._send("Edit", f'<form method="post" action="/{sec}/update">'
                       f'<input type="hidden" name="id" value="{wid}">'
                       f'<input name="title" value="Item {wid}"><button type="submit">save</button></form>')
            return
        self._send("Not Found", "<h1>404</h1>", 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); self.rfile.read(n)
        body = b'{"ok":true}'
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve(port: int = 0):
    srv = socketserver.TCPServer(("127.0.0.1", port), _Handler)
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    import sys
    srv, base = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8099)
    print(f"fixture serving at {base} ({N_GROUPS} hidden sections; Ctrl-C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
