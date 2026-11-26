#!/usr/bin/env python3
"""Deterministic write-endpoint CONTRACT discovery (the Discovery-side fix).

The verification side (tooling/) can only prove a vuln on an endpoint whose REQUEST
CONTRACT it knows -- the method, path, and the exact field names to send. On a SPA those
contracts are not in the DOM; they are shipped as STRING LITERALS in the JS bundle
(`axios.post("/register", {username:..., password:..., name:..., phone:..., email:...})`).
Server-expected keys cannot be minified away (the server validates them), so they survive
as literals and are recoverable WITHOUT AI.

Layering (mirrors the verification side: finite deterministic core, AI as a gated backup):
  L1  extract_js_contracts  -- parse axios/fetch/XHR calls + baseURL out of the JS bundle.
  L2  CONVENTION_LIBRARY    -- a fixed vocabulary of the ~common web operations x the common
                               field-name variants, tried when L1 yields nothing.
  L3  ai_recover_contract   -- (backup) an LLM feedback loop: guess fields -> POST -> read the
                               server error -> refine, until the request stops 4xx-ing.

Every layer's output is checked by the same GATE: `probe_contract` sends it and asks "did
the server accept the shape?" (not a 400 'wrong parameters'). So we never TRUST a guessed
contract -- we test it, exactly like the differential referee tests an oracle.

Generic by construction: L1 parses a universal bundler/HTTP-client pattern (not any site's
specifics); L2 is a convention vocabulary, not a per-site table; L3 reads the site's own
source. Nothing here is keyed to a particular target.
"""
from __future__ import annotations

import json
import re
import subprocess
import urllib.parse
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Contract:
    method: str
    path: str                      # resolved against the SPA's API baseURL path
    fields: list[str] = field(default_factory=list)
    source: str = "js"             # js | convention | ai
    confidence: str = "literal"    # literal | inferred | guessed
    # the FULL execution detail a validated contract must carry so downstream can reproduce the op,
    # not just the field names (a header or a required value can be what made the op work):
    encoding: str = "json"         # form | json | multipart | raw | query
    headers: dict = field(default_factory=dict)   # e.g. {"X-Requested-With": "XMLHttpRequest"}
    values: dict = field(default_factory=dict)    # required/constraint field values proven to work
    readback: str = ""             # the locator where the created object was read back
    # Seam 2 (Agent-1 -> Agent-2 bridge): carry Agent-1's VALIDATION verdict, not just the shape.
    # `validated` = Agent-1 replayed this surface as part of a reproducible workflow (its
    # `in_replay_validated_workflow` flag); `observed_outcome` = what Agent-1 saw on replay
    # (successful_resource | sent_non_2xx | ...). A validated contract is a reachable, working op
    # the exploiter should prioritise over a URL that was merely seen in a link.
    validated: bool = False
    observed_outcome: str = ""     # Agent-1's replay outcome for this surface
    workflow: str = ""             # the workflow/feature id this surface belongs to, when known


def _curl(url: str, timeout: int = 12) -> str:
    try:
        return subprocess.run(["curl", "-s", "--max-time", str(timeout), url],
                              capture_output=True, text=True, timeout=timeout + 4).stdout
    except Exception:
        return ""


# --- L1: extract contracts from the JS bundle -------------------------------------

_SCRIPT_SRC = re.compile(r'src=["\']?(/?[\w./-]+\.js)')
# a webpack chunk-hash map: {0:"abcdef0123",12:"9f8e..."}
_CHUNK_MAP = re.compile(r'\{(\s*\d+\s*:\s*"[0-9a-f]{6,}"\s*(?:,\s*\d+\s*:\s*"[0-9a-f]{6,}"\s*)*)\}')
_BASEURL = re.compile(r'base[Uu][Rr][Ll]\s*[:=]\s*["\']([^"\']+)["\']')
# .post("/x", {a:..,b:..})  /  axios.post("/x", {...})  /  fetch("/x", {method:"POST", body:...})
_CALL = re.compile(r'\.(post|put|patch|delete|get)\(\s*["\']([^"\']+)["\']\s*(?:,\s*(\{[^{}]*\}))?')
_KEY = re.compile(r'(\w+)\s*:')


def _collect_bundle(base: str) -> str:
    """Fetch the entry scripts + every lazy chunk we can discover a hash for."""
    base = base.rstrip("/")
    index = _curl(base + "/")
    srcs = set()
    for m in _SCRIPT_SRC.finditer(index):
        srcs.add(m.group(1))
    # also the conventional webpack entry names if the index used relative paths
    text_parts = []
    fetched = set()

    def fetch(path: str):
        path = path if path.startswith("/") else "/" + path
        url = base + path
        if url in fetched:
            return ""
        fetched.add(url)
        return _curl(url)

    for s in list(srcs):
        text_parts.append(fetch(s))
    blob = "\n".join(text_parts)
    # discover lazy chunks from any hash map in the entry scripts, build static/js/<id>.<hash>.js
    for mm in _CHUNK_MAP.finditer(blob):
        for cm in re.finditer(r'(\d+)\s*:\s*"([0-9a-f]{6,})"', mm.group(1)):
            cid, h = cm.group(1), cm.group(2)
            for cand in (f"/static/js/{cid}.{h}.js", f"/js/{cid}.{h}.js", f"/{cid}.{h}.js"):
                t = fetch(cand)
                if t:
                    text_parts.append(t)
                    break
    return "\n".join(text_parts)


def extract_js_contracts(base: str) -> list[Contract]:
    blob = _collect_bundle(base)
    if not blob:
        return []
    bm = _BASEURL.search(blob)
    api_prefix = ""
    if bm:
        api_prefix = urllib.parse.urlsplit(bm.group(1)).path.rstrip("/")  # e.g. "/api"
    out: dict[tuple, Contract] = {}
    for m in _CALL.finditer(blob):
        method = m.group(1).upper()
        rel = m.group(2)
        if not rel.startswith("/") or rel.startswith("//") or " " in rel:
            continue
        path = (api_prefix + rel) if not rel.startswith(api_prefix or "\0") else rel
        payload = m.group(3) or ""
        fields = []
        if payload:
            # keys of the object literal are the server-expected field names
            fields = [k for k in _KEY.findall(payload)
                      if k not in ("method", "headers", "body", "params", "data")]
        key = (method, path)
        if key not in out or (fields and not out[key].fields):
            out[key] = Contract(method, path, fields, source="js", confidence="literal")
    return list(out.values())


# --- L2: convention vocabulary (fixed, generic) -----------------------------------
# The ~common web operations and the common field-name variants. Not a per-site table:
# a vocabulary tried when the bundle yields nothing (server-rendered forms, no bundle).

CONVENTION_LIBRARY: dict[str, dict] = {
    "register": {"paths": ["/register", "/signup", "/api/register", "/api/auth/register", "/users", "/api/users"],
                 "fields": ["username", "password", "email", "name", "phone", "confirmPassword"]},
    "login":    {"paths": ["/login", "/signin", "/api/login", "/api/auth/login", "/authenticate", "/oauth/token"],
                 "fields": ["username", "password", "email"]},
    "profile_update": {"paths": ["/user/update", "/api/user", "/profile", "/api/user/editInfo", "/account"],
                       "fields": ["id", "nickname", "name", "email", "bio", "avatar"]},
    "create_post": {"paths": ["/article", "/post", "/api/article", "/api/post", "/content"],
                    "fields": ["title", "body", "content", "tags"]},
    "comment":  {"paths": ["/comment", "/api/comment", "/comments"], "fields": ["content", "postId", "body"]},
    "upload":   {"paths": ["/upload", "/api/upload", "/file/upload"], "fields": ["file", "image", "filename"]},
    "delete":   {"paths": ["/delete", "/api/delete", "/remove"], "fields": ["id", "ids"]},
    "change_password": {"paths": ["/password", "/api/user/password", "/changePassword"],
                        "fields": ["oldPassword", "newPassword", "password"]},
}

# fields often added to EXPLOIT mass-assignment (privileged binds the UI never sends)
MASS_ASSIGN_PROBES = ["authority", "role", "roleId", "isAdmin", "admin", "enabled", "status",
                      "level", "vip", "type", "authorities", "permission"]


def convention_contracts(operation: str) -> list[Contract]:
    spec = CONVENTION_LIBRARY.get(operation)
    if not spec:
        return []
    return [Contract("POST", p, list(spec["fields"]), source="convention", confidence="guessed")
            for p in spec["paths"]]


# --- the GATE: does the server accept this contract's shape? -----------------------

def probe_contract(base: str, c: Contract, *, values: Optional[dict] = None,
                   timeout: int = 10) -> tuple[int, str]:
    """Send the contract (filled with throwaway values) and return (status, body). The
    caller decides acceptance: a 4xx 'wrong parameters' means the shape is wrong; a 2xx or
    a semantic error (e.g. 'user exists') means the shape is right. This is the deterministic
    verifier for a contract, analogous to the differential referee for an oracle."""
    body = dict(values or {})
    for f in c.fields:
        body.setdefault(f, "probe_" + f)
    url = base.rstrip("/") + c.path
    args = ["curl", "-s", "-w", "\nHTTPSTATUS:%{http_code}", "--max-time", str(timeout),
            "-X", c.method, "-H", "Content-Type: application/json", "-d", json.dumps(body), url]
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout + 4).stdout
    except Exception as e:
        return 0, f"<{e}>"
    status = 0
    if "HTTPSTATUS:" in out:
        out, _, s = out.rpartition("\nHTTPSTATUS:")
        try:
            status = int(s.strip())
        except ValueError:
            pass
    return status, out


def discover_contracts(base: str) -> list[Contract]:
    """L1 deterministic extraction first; return what the bundle literally declares."""
    return extract_js_contracts(base)


def discover_api_origin(base: str, blob: Optional[str] = None) -> Optional[tuple[str, str]]:
    """If the SPA bundle hardcodes an absolute API origin (scheme://host:port) that differs from
    where the app is actually served, return (hardcoded_origin, serving_origin). The browser channel
    uses this to REROUTE the SPA's own XHRs to the reachable backend -- without it, a test SPA built
    with baseURL http://localhost:8443 but exposed on :18443 refuses every call and never renders the
    stored payload. Generic: it reads the SPA's own declared origin, nothing target-specific."""
    if blob is None:
        blob = _collect_bundle(base)
    if not blob:
        return None
    m = _BASEURL.search(blob)
    if not m:
        return None
    parts = urllib.parse.urlsplit(m.group(1))
    if not parts.scheme or not parts.netloc:
        return None                                   # relative baseURL (e.g. "/api") -> nothing to reroute
    hardcoded = f"{parts.scheme}://{parts.netloc}"
    sb = urllib.parse.urlsplit(base)
    serving = f"{sb.scheme}://{sb.netloc}"
    if hardcoded.rstrip("/") == serving.rstrip("/"):
        return None                                   # already correct
    return (hardcoded, serving)


_ROUTE = re.compile(r'path\s*:\s*["\'](/[\w/\-]+)["\']')
_GET_BY_ID = re.compile(r'\.get\(\s*["\'](/[\w/\-]*/)["\']\s*\+')   # .get("/article/"+id)


def discover_render_routes(base: str, blob: Optional[str] = None) -> dict:
    """Recover, from the SPA bundle, (a) the client-side ROUTE paths where stored content is
    displayed, and (b) the GET-by-id API endpoints a view uses to fetch one item. The browser
    channel needs a RENDER url (a client route) and an id-probe (an /item/<id> read) to verify a
    stored XSS; these are declared in the bundle, so we recover them WITHOUT AI. Generic: it reads
    the SPA's own route table and axios calls, nothing target-specific."""
    if blob is None:
        blob = _collect_bundle(base)
    routes = sorted(set(_ROUTE.findall(blob or "")))
    api_prefix = ""
    bm = _BASEURL.search(blob or "")
    if bm:
        api_prefix = urllib.parse.urlsplit(bm.group(1)).path.rstrip("/")
    read_by_id = []
    for m in _GET_BY_ID.finditer(blob or ""):
        rel = m.group(1)
        read_by_id.append((api_prefix + rel if not rel.startswith(api_prefix or "\0") else rel) + "{id}")
    return {"spa_routes": routes, "item_read_endpoints": sorted(set(read_by_id))}


if __name__ == "__main__":
    import sys
    b = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:18443"
    print(f"discovering contracts for {b} ...")
    cs = discover_contracts(b)
    for c in cs:
        print(f"  {c.method:6} {c.path:28} fields={c.fields}  [{c.source}/{c.confidence}]")
    if not cs:
        print("  (no JS contracts; would fall back to convention library + AI)")
