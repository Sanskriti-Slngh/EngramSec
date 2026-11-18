#!/usr/bin/env python3
"""Held-out transfer fixture (spec Tier A, STRUCTURALLY DIFFERENT from js_discovery_fixture).

The point of a held-out app is to check the generic scheduler fix did not learn the FIRST fixture's
shape. So every structural choice here differs:

  * Navigation is NOT a collapsed left-menu treeview. It is a horizontal ARIA TAB strip
    (role="tablist" / role="tab" / aria-controls -> role="tabpanel"[hidden]). Only the active panel is
    rendered; the others carry the boolean `hidden` attribute and are revealed by activating their tab
    via JS (aria-selected flip + hidden toggle). No href, no URL change, no data-* routing hint.
  * Each panel holds a <details> whose body has the page-level "add" affordance -- a no-href <button
    onclick> that swaps a same-origin <object> (not an <iframe>) to the editor document -- NEXT TO a <ul>
    of per-record <li> rows, each with its own no-href <button onclick> edit control. So the page-level
    create control sits beside N per-record controls, reproducing the crowding pattern of the primary
    fixture but via an <li> list container instead of a <table> (exercising the <li>/[role=listitem]
    branch of the structural record-container detector). Different modal container, different embed element,
    same "editor appears with no navigation" shape.
  * A decoy tab reveals only static text.

Known functionality graph (oracle): panel i's CREATE form is POST /panel{i}/save (page-level add) and its
per-record EDIT form is POST /panel{i}/update (a row's modify button). Reached by home -> activate tab i ->
click add/modify -> capture the form in the <object>. Label-neutral/structural; read-only (POST echoes).
Panel i == TOPICS[i-1].
"""
from __future__ import annotations

import http.server
import socketserver
import threading
from urllib.parse import urlsplit, parse_qs

TOPICS = ["alpha", "bravo", "charlie", "delta", "echo",
          "foxtrot", "golf", "hotel", "india", "juliet"]
N = len(TOPICS)

_PAGE = "<!doctype html><html><head><meta charset=utf-8><title>{title}</title></head><body>{body}</body></html>"


def _tabs() -> str:
    tabs, panels = [], []
    for i, nm in enumerate(TOPICS, 1):
        sel = "true" if i == 1 else "false"
        hid = "" if i == 1 else " hidden"
        tabs.append(f'<button role="tab" id="t{i}" aria-controls="p{i}" aria-selected="{sel}">{nm.title()}</button>')
        # panel body loads its section listing lazily via the add control; the panel itself just links in
        # Per-record crowding via a DIFFERENT container than the primary fixture's <table>: a <ul> list of
        # records, each a <li> whose edit affordance is a no-href <button onclick> (so N per-record effect
        # controls sit beside the single page-level "add" control and would crowd it out of frontier order).
        # This exercises the <li>/[role=listitem] branch of _in_record_container, not the <tr> branch.
        recs = "".join(
            f'<li><span>{nm} record {r}</span>'
            f'<button type="button" onclick="load(\'/panel{i}/edit?id={r}\')">modify</button></li>'
            for r in range(1, 4))
        panels.append(
            f'<section role="tabpanel" id="p{i}" aria-labelledby="t{i}"{hid}>'
            f'<h2>{nm.title()}</h2>'
            f'<details open><summary>manage {nm}</summary>'
            f'<button type="button" onclick="load(\'/panel{i}/new\')">add</button>'
            f'<ul class="records">{recs}</ul>'
            f'</details></section>')
    tabs.append('<button role="tab" id="tx" aria-controls="px" aria-selected="false">About</button>')
    panels.append('<section role="tabpanel" id="px" aria-labelledby="tx" hidden><p>just text</p></section>')
    return (
        f'<div role="tablist">{"".join(tabs)}</div>{"".join(panels)}'
        '<object id="ed" style="width:100%;height:400px"></object>'
        '<script>'
        'document.querySelectorAll("[role=tab]").forEach(t=>t.addEventListener("click",()=>{'
        'document.querySelectorAll("[role=tab]").forEach(x=>x.setAttribute("aria-selected","false"));'
        'document.querySelectorAll("[role=tabpanel]").forEach(x=>x.hidden=true);'
        't.setAttribute("aria-selected","true");'
        'document.getElementById(t.getAttribute("aria-controls")).hidden=false;}));'
        'function load(src){document.getElementById("ed").data=src;}'
        'document.querySelectorAll("a[data-edit]").forEach(a=>a.addEventListener("keydown",e=>{'
        'if(e.key==="Enter"||e.key===" "){load(a.getAttribute("data-edit"));}}));'
        '</script>')


class _Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, title, body, code=200):
        html = _PAGE.format(title=title, body=body).encode()
        self.send_response(code); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html))); self.end_headers(); self.wfile.write(html)

    def do_GET(self):
        path = urlsplit(self.path).path
        q = parse_qs(urlsplit(self.path).query)
        if path == "/":
            self._send("Home", _tabs() + "<p>tabbed console</p>")
            return
        if path.endswith("/new"):
            sec = path.split("/")[1]
            self._send("New", f'<form method="post" action="/{sec}/save">'
                       '<input name="name"><textarea name="detail"></textarea>'
                       '<select name="kind"><option value="a">a</option></select>'
                       '<input type="hidden" name="rank" value="0">'
                       '<button type="submit">create</button></form>')
            return
        if path.endswith("/edit"):
            sec = path.split("/")[1]; wid = (q.get("id") or ["0"])[0]
            self._send("Edit", f'<form method="post" action="/{sec}/update">'
                       f'<input type="hidden" name="id" value="{wid}">'
                       f'<input name="name" value="Row {wid}"><button type="submit">save</button></form>')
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
    srv, base = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8098)
    print(f"held-out fixture serving at {base} ({N} tab panels; Ctrl-C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
