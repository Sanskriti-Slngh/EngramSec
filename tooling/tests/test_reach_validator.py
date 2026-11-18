#!/usr/bin/env python3
"""Hermetic tests for reach validation (the stronger 'complete reach'): a benign op must SUCCEED and be
READABLE BACK before a contract is VALIDATED; the loop completes the contract from the server's errors
(protocol fix + missing fields); extracting param names alone stays PARTIAL. Deterministic path only
(ascii error labels), so no model/key is needed; a local fixture mimics a strict create endpoint."""
import json
import threading
import http.server
import socketserver
import urllib.parse as up

from tooling import reach_validator as RV
from tooling import contract_discovery as CD

STORE = {}


class _Strict(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); data = dict(up.parse_qsl(self.rfile.read(n).decode()))
        if self.headers.get("X-Requested-With") != "XMLHttpRequest":   # wants AJAX
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(b"<!doctype html><html><body>form</body></html>"); return
        for req in ("sort", "status"):                                 # required fields, one error at a time
            if not data.get(req):
                self.send_response(200); self.end_headers()
                self.wfile.write(json.dumps({"code": 0, "msg": f"{req} is required"}).encode()); return
        iid = str(len(STORE) + 1); STORE[iid] = data.get("title", "")
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"code": 1, "msg": "added"}).encode())

    def do_GET(self):
        iid = up.parse_qs(up.urlsplit(self.path).query).get("id", [""])[0]
        self.send_response(200); self.end_headers(); self.wfile.write((STORE.get(iid, "")).encode())

    def log_message(self, *a): pass


def _serve():
    srv = socketserver.TCPServer(("127.0.0.1", 0), _Strict)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _contract():
    c = CD.Contract("POST", "/save", ["title", "content"], source="form-driver")  # INCOMPLETE: no sort/status
    c.encoding = "form"
    return c


def test_loop_validates_and_PRESERVES_execution_detail():
    srv, base = _serve()
    try:
        def readback(nonce):
            import subprocess
            for i in range(10, 0, -1):
                out = subprocess.run(["curl", "-s", "--max-time", "4", f"{base}/read?id={i}"],
                                     capture_output=True, text=True).stdout
                if nonce in out:
                    return f"/read?id={i}"
            return None
        res = RV.validate_reach(base, _contract(), marker_field="title", readback=readback, use_model=False)
        assert res.status == "VALIDATED", (res.status, res.errors)
        assert {"sort", "status"} <= set(res.contract.fields)               # completed from server errors
        # #2: the completed contract must CARRY the execution detail that made it work
        assert res.contract.headers.get("X-Requested-With") == "XMLHttpRequest"
        assert res.contract.values.get("sort") and res.contract.values.get("status")
        assert res.contract.readback and res.contract.encoding == "form"
    finally:
        srv.shutdown()


def test_supplied_readback_returning_none_is_partial():
    srv, base = _serve()
    try:
        res = RV.validate_reach(base, _contract(), marker_field="title",
                                readback=lambda nonce: None, use_model=False)
        assert res.status == "PARTIAL" and "readback" in res.evidence.lower()
    finally:
        srv.shutdown()


def test_no_readback_configured_is_PARTIAL_not_validated():
    # #1 the bug fix: a success signal with NO readback path must be PARTIAL, never VALIDATED
    srv, base = _serve()
    try:
        res = RV.validate_reach(base, _contract(), marker_field="title", use_model=False)  # no readback, no patterns
        assert res.status == "PARTIAL" and "readback" in res.evidence.lower()
    finally:
        srv.shutdown()


def test_generic_readback_from_read_patterns():
    # #3: readback discovered from a read-endpoint pattern + the create response's id, not hand-supplied
    srv, base = _serve()
    try:
        res = RV.validate_reach(base, _contract(), marker_field="title",
                                read_patterns=["/read?id={id}"], use_model=False)
        assert res.status == "VALIDATED", (res.status, res.errors)
        assert res.contract.readback
    finally:
        srv.shutdown()


def test_params_only_is_not_validated_without_a_successful_op():
    res = RV.validate_reach("http://127.0.0.1:9", _contract(), use_model=False, max_iters=2)
    assert res.status == "PARTIAL"
