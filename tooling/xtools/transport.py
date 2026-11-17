#!/usr/bin/env python3
"""The unified request MECHANISM layer -- the finite, standards-bound set of ways to SEND a request.

Mechanism (HOW a request is encoded / authenticated / transported) is FINITE: it is defined by web
STANDARDS (RFCs), not discovered from apps, so it is built ONCE here and covers every website that
will ever exist. Information (which fields, which route, which token) is infinite and lives on the
discovery/model side. This module is the complete mechanism half; adding a site never adds a
primitive here, and a primitive added here (e.g. multipart) applies to every site.

The closed set:
  ENCODINGS (request body): form(urlencoded) | json | multipart | raw/xml | query
  AUTH schemes:             none | cookie(session, multi-identity) | bearer | basic | apikey
  TRANSPORTS:               http(1.1/2) | sse | websocket | graphql
  FLAGGED (declared tail):  grpc (needs .proto), http3 (curl build), interactive-oauth (recon flow)
                            -> reported honestly as unsupported, never silently faked.

Everything returns a `Response`; a mechanism we cannot emit returns `ok=False` + an explicit reason,
never a wrong answer (same no-stuck philosophy as the referee/channels).
"""
from __future__ import annotations

import base64
import json as _json
import os
import subprocess
import tempfile
import urllib.parse
import uuid
from dataclasses import dataclass, field
from typing import Optional

ENCODINGS = ("form", "json", "multipart", "raw", "xml", "query")
AUTH_KINDS = ("none", "cookie", "bearer", "basic", "digest", "apikey")
TRANSPORTS = ("http", "sse", "websocket", "graphql")
FLAGGED = ("grpc", "http3", "oauth", "mtls")


@dataclass
class Auth:
    kind: str = "none"                 # none | cookie | bearer | basic | apikey
    jar: str = ""                      # cookie: path to a Netscape jar
    token: str = ""                    # bearer / apikey value
    user: str = ""                     # basic
    pw: str = ""                       # basic
    header: str = "X-API-Key"          # apikey: the header name


@dataclass
class Response:
    status: int = 0
    body: str = ""
    ok: bool = False
    error: str = ""
    transport: str = "http"
    encoding: str = ""

    def json(self):
        try:
            return _json.loads(self.body)
        except Exception:
            return None


# --- the one send() every executor can call --------------------------------------

def _auth_args(auth: Optional[Auth]) -> list[str]:
    if not auth or auth.kind == "none":
        return []
    if auth.kind == "cookie":
        return ["-b", auth.jar, "-c", auth.jar] if auth.jar else []
    if auth.kind == "bearer":
        return ["-H", f"Authorization: Bearer {auth.token}"]
    if auth.kind == "basic":
        return ["-u", f"{auth.user}:{auth.pw}"]
    if auth.kind == "digest":
        return ["--digest", "-u", f"{auth.user}:{auth.pw}"]
    if auth.kind == "apikey":
        return ["-H", f"{auth.header}: {auth.token}"]
    return []


def _infer_encoding(method: str, fields, files, raw) -> str:
    if files:
        return "multipart"
    if raw is not None:
        return "raw"
    if method.upper() == "GET":
        return "query"
    return "json"


def send(method: str, url: str, *, encoding: str = "auto", fields: Optional[dict] = None,
         files: Optional[dict] = None, raw: Optional[str] = None, content_type: Optional[str] = None,
         query: Optional[dict] = None, auth: Optional[Auth] = None,
         headers: Optional[dict] = None, transport: str = "http", timeout: int = 15) -> Response:
    """Emit ONE request with an explicit mechanism. `files` = {name:(filename, content[, type])} ->
    multipart (the filename may carry an injection). Transports sse/websocket/graphql route to their
    own emitters; grpc/http3/oauth are flagged unsupported rather than faked."""
    method = (method or "GET").upper()
    fields = fields or {}

    if transport == "graphql":
        return _graphql(url, fields.get("query") or raw or "", fields.get("variables"), auth, headers, timeout)
    if transport == "sse":
        return _sse(url, auth, headers, timeout)
    if transport == "websocket":
        return _websocket(url, fields.get("message") or raw or "", timeout)
    if transport in FLAGGED:
        return Response(ok=False, transport=transport,
                        error=_flag_reason(transport))
    if transport != "http":
        return Response(ok=False, transport=transport, error=f"unknown transport {transport!r}")

    enc = _infer_encoding(method, fields, files, raw) if encoding == "auto" else encoding
    if enc not in ENCODINGS:
        return Response(ok=False, error=f"unknown encoding {enc!r}")

    args = ["curl", "-s", "--path-as-is", "-w", "\nHTTPSTATUS:%{http_code}", "--max-time", str(timeout)]
    args += _auth_args(auth)
    for k, v in (headers or {}).items():
        args += ["-H", f"{k}: {v}"]
    if method != "GET" and enc != "multipart":
        args += ["-X", method]

    # apply the query-string first (valid for any encoding)
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)

    tmpfiles: list[str] = []
    try:
        if enc == "query":
            if fields:
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode(fields)
        elif enc == "form":
            for k, v in fields.items():
                args += ["--data-urlencode", f"{k}={v}"]
        elif enc == "json":
            args += ["-H", "Content-Type: application/json",
                     "--data-binary", raw if raw is not None else _json.dumps(fields)]
        elif enc in ("raw", "xml"):
            ct = content_type or ("application/xml" if enc == "xml" else "text/plain")
            args += ["-H", f"Content-Type: {ct}", "--data-binary", raw if raw is not None else ""]
        elif enc == "multipart":
            args += ["-X", method] if method not in ("POST", "GET") else []
            # text parts: untrusted-safe --form-string (never -F, which would interpret @/<)
            for k, v in fields.items():
                args += ["--form-string", f"{k}={v}"]
            # file parts: name:(filename, content[, mime]); the filename can carry an injection
            for name, spec in (files or {}).items():
                fn = spec[0] if len(spec) > 0 else "file"
                content = spec[1] if len(spec) > 1 else ""
                mime = spec[2] if len(spec) > 2 else "application/octet-stream"
                tf = os.path.join(tempfile.gettempdir(), f"xt_up_{uuid.uuid4().hex[:8]}")
                with open(tf, "w") as fh:
                    fh.write(content)
                tmpfiles.append(tf)
                part = f"{name}=@{tf};type={mime}"
                if fn is not None:
                    part += f";filename={fn}"
                args += ["-F", part]
        args.append(url)
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=timeout + 5).stdout
        except Exception as e:
            return Response(ok=False, error=f"curl failed: {e}", encoding=enc)
    finally:
        for tf in tmpfiles:
            try:
                os.unlink(tf)
            except OSError:
                pass

    status, body = 0, out
    if "HTTPSTATUS:" in out:
        body, _, s = out.rpartition("\nHTTPSTATUS:")
        status = int(s.strip()) if s.strip().isdigit() else 0
    return Response(status=status, body=body, ok=(200 <= status < 400), encoding=enc, transport="http")


# --- transport-specific emitters --------------------------------------------------

def _graphql(url: str, query: str, variables, auth, headers, timeout: int) -> Response:
    payload = {"query": query}
    if variables is not None:
        payload["variables"] = variables
    r = send("POST", url, encoding="json", fields=payload, auth=auth, headers=headers, timeout=timeout)
    r.transport = "graphql"
    # GraphQL returns 200 even on query errors; surface a logical failure honestly
    j = r.json()
    if isinstance(j, dict) and j.get("errors") and not j.get("data"):
        r.ok = False
        r.error = "graphql errors: " + _json.dumps(j["errors"])[:160]
    return r


def _sse(url: str, auth, headers, timeout: int) -> Response:
    args = ["curl", "-sN", "--max-time", str(min(timeout, 8)), "-H", "Accept: text/event-stream"]
    args += _auth_args(auth)
    for k, v in (headers or {}).items():
        args += ["-H", f"{k}: {v}"]
    args.append(url)
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=min(timeout, 8) + 3).stdout
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
    except Exception as e:
        return Response(ok=False, transport="sse", error=f"sse failed: {e}")
    events = [l[5:].strip() for l in out.splitlines() if l.startswith("data:")]
    return Response(status=200 if events else 0, body="\n".join(events), ok=bool(events), transport="sse")


def _websocket(url: str, message: str, timeout: int) -> Response:
    try:
        import websocket                       # websocket-client
    except Exception:
        return Response(ok=False, transport="websocket",
                        error="websocket-client not installed (pip install websocket-client)")
    try:
        ws = websocket.create_connection(url, timeout=min(timeout, 8))
        if message:
            ws.send(message)
        try:
            reply = ws.recv()
        except Exception:
            reply = ""
        ws.close()
        reply = reply if isinstance(reply, str) else reply.decode("utf-8", "replace")
        return Response(status=101, body=reply, ok=True, transport="websocket")
    except Exception as e:
        return Response(ok=False, transport="websocket", error=f"ws failed: {e}")


def _flag_reason(t: str) -> str:
    return {
        "grpc": "unsupported transport: grpc -- needs the service .proto schema + a protobuf runtime "
                "(declared tail; flagged for a decoder, never faked)",
        "http3": "http3 unavailable in this curl build (flagged; falls back to http2)",
        "oauth": "interactive OAuth2 authorization-code flow is a multi-redirect RECON sequence; once a "
                 "token is obtained reuse it via auth.kind='bearer' (flagged, not auto-driven)",
        "mtls": "mutual-TLS needs a client cert+key (provided material, not derivable); flagged for "
                "--cert/--key wiring once supplied",
    }.get(t, f"unsupported: {t}")


# --- multi-identity session manager (subsumes SessionPool's cookie jars) -----------

class Sessions:
    """One cookie jar per named identity -> multi-identity requests (attacker A, victim B) through the
    same mechanism layer. `auth(identity)` yields a cookie Auth; `request(...)` is a thin send()."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self._dir = tempfile.mkdtemp(prefix="xt_sessions_")
        self._jars: dict[str, str] = {}

    def jar(self, identity: str) -> str:
        identity = identity or "anon"
        if identity not in self._jars:
            import re
            self._jars[identity] = os.path.join(self._dir, re.sub(r"[^A-Za-z0-9]", "_", identity) + ".jar")
        return self._jars[identity]

    def auth(self, identity: str) -> Auth:
        return Auth(kind="cookie", jar=self.jar(identity))

    def request(self, identity: str, method: str, path: str, **kw) -> Response:
        url = self.base + (path if path.startswith("/") else "/" + path)
        return send(method, url, auth=self.auth(identity), **kw)
