#!/usr/bin/env python3
"""Deterministic stored/reflected XSS prober (fixed-tool for ch.4), driven by DISCOVERED structure.

Everything a stored-XSS check needs is recovered without AI:
  * the WRITE contract (method, path, exact fields)         -- contract_discovery (JS literals)
  * the CONTENT field that lands in the page                -- field-name heuristic
  * the RENDER route that displays it + the id-read endpoint -- discover_render_routes
  * an authenticated session                                 -- the login jar
So we assemble the exploit the same way a pentester would, with ZERO model calls, and hand the
exploit/control pair to the FIXED referee. The model (tier-2/3) stays as a fallback for sinks this
deterministic assembler can't wire (unusual render routes, non-id surfaces).

Generic by construction: the field/route matching is by common nouns and name patterns, not any
target's specifics; the mechanism (store a nonce-tagged vector -> locate the item -> render it in a
real browser -> confirm execution) is the universal shape of stored-XSS verification.
"""
from __future__ import annotations

import json
import re
import subprocess
import uuid
from typing import Optional

from . import verifier as V
from . import browser as BR

# field whose value is rendered into the page (ranked: an explicit HTML/content sink first)
_CONTENT_RANK = [r"html", r"content", r"body", r"text", r"desc", r"comment", r"message", r"detail"]


def _dummy(field: str) -> str:
    """A TYPE-PLAUSIBLE throwaway value inferred from the field name, so a create isn't rejected for
    a malformed field (an invalid date / email) before our payload is ever stored. Generic by name
    pattern, not per-target."""
    f = field.lower()
    if re.search(r"date|time", f):
        return "2026-01-01"
    if re.search(r"mail", f):
        return "probe@example.com"
    if re.search(r"phone|tel|mobile", f):
        return "12345678901"
    if re.search(r"cover|avatar|img|image|photo|url|link|icon|file", f):
        return ""
    if re.search(r"count|num|age|level|sort|order|price|qty|amount|year", f):
        return "1"
    return "probe"


def pick_content_field(fields: list[str]) -> Optional[str]:
    for pat in _CONTENT_RANK:
        for f in fields:
            if re.search(pat, f, re.I):
                return f
    # fall back to the longest-named non-id/meta field (most likely the free-text body)
    cand = [f for f in fields if f.lower() not in ("id", "date", "cover", "author", "title", "status")]
    return max(cand, key=len) if cand else (fields[0] if fields else None)


def _token(path: str) -> str:
    segs = [s for s in path.split("?")[0].split("/") if s and s not in ("api", "admin", "content")]
    return segs[-1] if segs else ""


def pick_render_route(token: str, spa_routes: list[str]) -> list[str]:
    """Reader routes that DISPLAY the item, ranked: public (non-admin) routes sharing the noun first."""
    tok = token.rstrip("s")
    hit = [r for r in spa_routes if tok and tok in r]
    pub = [r for r in hit if "admin" not in r]
    ranked = pub + [r for r in hit if r not in pub]
    # a reader route usually takes ?id=; also try a path-param form
    out = []
    for r in ranked:
        out.append(r.rstrip("/") + "?id={id}")
        out.append(r.rstrip("/") + "/{id}")
    return out


def pick_id_endpoint(token: str, item_reads: list[str]) -> Optional[str]:
    tok = token.rstrip("s")
    hit = [e for e in item_reads if tok and tok in e]
    return (hit or item_reads or [None])[0]


def _store(base: str, contract, body: dict, jar: Optional[str]) -> tuple[int, str]:
    """Store via the mechanism layer, using the contract's OWN encoding (JSON for an SPA/axios
    contract, form-urlencoded for a server-rendered <form>, multipart for an upload) -- so the write
    actually lands instead of 400-ing on a content-type mismatch."""
    from . import transport as T
    enc = getattr(contract, "encoding", None) or ("form" if getattr(contract, "source", "") == "html-form" else "json")
    # apply the FULL execution detail a validated contract carries: required headers (e.g. the AJAX
    # header) and constraint field values (e.g. a required sort/status), so the write actually lands.
    headers = getattr(contract, "headers", {}) or None
    values = getattr(contract, "values", {}) or {}
    fields = {**values, **body}                     # the probe's payload overrides; constraints fill the rest
    auth = T.Auth(kind="cookie", jar=jar) if jar else None
    r = T.send(contract.method, base.rstrip("/") + contract.path, encoding=enc, fields=fields, auth=auth, headers=headers)
    return r.status, r.body


def build_probe(base: str, *, contract, content_field: str, render_forms: list[str],
                id_endpoint: Optional[str], jar: Optional[str], browser,
                id_max: Optional[int] = None) -> V.Probe:
    """Compile the discovered pieces into a referee Probe. exploit sweeps real XSS vectors into the
    content field; control stores a benign string. Both store -> locate by nonce -> render -> read
    the canary. The referee confirms only on (exploit executes, control silent)."""
    fields = [f for f in contract.fields if f.lower() != "id"]   # id is server-assigned on create

    need_id = any("{id}" in f for f in render_forms)

    def _store_and_render(value: str, nonce: str) -> bool:
        body = {f: _dummy(f) for f in fields}
        body.update(getattr(contract, "values", {}) or {})   # a validated contract's PROVEN constraint
        body[content_field] = value                           # values win over throwaway guesses; the
                                                              # payload is the one field we deliberately control
        _store(base, contract, body, jar)
        rid = BR.locate_id(base, id_endpoint, nonce, jar=jar, id_max=id_max) if (id_endpoint and need_id) else None
        for form in render_forms:
            if "{id}" in form:
                if not rid:
                    continue
                url = base + form.replace("{id}", rid)
            else:
                url = base + form                       # a static render surface (list/index page)
            if browser.executed(url, nonce, jar=jar, base=base):
                return True
        return False

    def probe(is_exploit: bool) -> V.Signal:
        nonce = uuid.uuid4().hex[:10].upper()
        if is_exploit:
            for vec in BR.xss_vectors(nonce):
                if _store_and_render(vec, nonce):
                    return V.browser_exec(True, f"stored payload executed in headless DOM (canary {nonce})")
            return V.browser_exec(False, "no vector executed after store+render")
        fired = _store_and_render("benign-text-" + nonce, nonce)
        return V.browser_exec(fired, "control benign text (should not execute)")

    return probe


def discover_render_pattern(base: str, contract, content_field: str, *, jar: Optional[str] = None,
                            id_endpoint: Optional[str] = None) -> Optional[str]:
    """For a SERVER-RENDERED app with no SPA route table: plant a unique benign marker via the write
    contract, then crawl for the HTML page that displays it, and PARAMETERISE that URL with {id} so the
    probe can render each run's freshly-stored item. Returns a render form (e.g. '/post/{id}' or a
    static '/guestbook'), or None -> the LLM/agent tier takes over. Generic, deterministic."""
    nonce = "RSMK" + uuid.uuid4().hex[:8].upper()
    fields = [f for f in contract.fields if f.lower() != "id"]
    body = {f: _dummy(f) for f in fields}
    body.update(getattr(contract, "values", {}) or {})    # honor a completed contract's proven constraints
    body[content_field] = f"<b>{nonce}</b>"               # benign, visible, non-executing
    _store(base, contract, body, jar)
    rid = BR.locate_id(base, id_endpoint, nonce, jar=jar) if id_endpoint else None
    noun = _token(contract.path)
    url = BR.find_render_surface(base, nonce, jar=jar, nouns=[noun, content_field], id_val=rid,
                                 seeds=[contract.path.split("?")[0]])
    if not url:
        return None
    if rid and str(rid) in url:                           # parameterise the id so each run re-renders its own item
        return url.replace(str(rid), "{id}")
    return url


def _fresh_jar(base: str, creds: dict) -> Optional[str]:
    """Log in into a DEDICATED jar, isolated from the shared session (which other endpoint probes --
    e.g. failed-login SQLi attempts on /api/login -- can clobber by writing cookies). A stored-XSS
    store needs a live privileged session, so we establish our own, using the app's OWN login mechanism
    (a form POST for a server-rendered login, a JSON POST for an API login) -- a JSON body to a form login
    authenticates nothing, and the store then silently fails against an anon session."""
    if not creds:
        return None
    mode = creds.get("mode") or ("json" if creds.get("path", "").startswith("/api") else "form")
    if mode != "json":                                        # form-encoded login (server-rendered app):
        from . import probes as _P                            # reuse the proven form-login (page cookie
        return _P.curl_login(base, creds.get("page", ""), creds["path"], creds["user"], creds["pw"])  # + POST)
    jar = f"/tmp/xt_xssjar_{uuid.uuid4().hex[:8]}"
    subprocess.run(["curl", "-s", "--max-time", "12", "-c", jar, "-X", "POST", base.rstrip("/") + creds["path"],
                    "-H", "Content-Type: application/json",
                    "-d", json.dumps({"username": creds["user"], "password": creds["pw"]})],
                   capture_output=True, text=True, timeout=16)
    return jar


def _lookup_relationship(ctx: dict, contract):
    """A validated create->render relationship for this write contract, by path then collection noun."""
    rels = ctx.get("render_relationships") or {}
    if not rels:
        return None
    tgt = contract.path.split("?")[0].rstrip("/")
    if tgt in rels:
        return rels[tgt]
    from ..render_discovery import _sig
    csig = _sig(contract.path)
    for rel in rels.values():
        if csig and csig & _sig(getattr(rel, "endpoint", "")):
            return rel
    return None


def _complete_reach(ctx: dict, contract, content_field: str, render_forms: list, id_endpoint, jar):
    """Drive validate_reach on this contract and return the COMPLETED contract (carrying the headers,
    constraint values and readback the server's own feedback revealed). Honest ledger status: VALIDATED
    only if a benign op succeeded AND read back, else PARTIAL. The read endpoints come from DISCOVERY
    (the render surfaces + any item-read endpoints the bundle declared), not a per-site convention."""
    from .. import reach_validator as RV
    from ..interaction_ledger import Status
    from . import transport as T
    auth = T.Auth(kind="cookie", jar=jar) if jar else None
    read_patterns = list(render_forms or [])
    read_patterns += (ctx.get("render_routes") or {}).get("item_read_endpoints", [])
    try:
        res = RV.validate_reach(ctx["base"], contract, auth=auth, marker_field=content_field,
                                read_patterns=read_patterns or None,
                                field_overrides=getattr(contract, "values", {}) or None,   # keep known/
                                vuln_class="xss",                                           # prereq values
                                use_model=bool(ctx.get("use_model", True)))                 # (e.g. cate_id)
    except Exception as e:
        return contract                                   # completion is best-effort; fall back to the raw contract
    led = ctx.get("ledger")
    if led is not None:
        st = Status.VALIDATED_CONTRACT if res.status == "VALIDATED" else Status.PARTIAL_CONTRACT
        led.record(method=contract.method, path=contract.path, status=st,
                   fields=res.contract.fields, source="validate_reach", vuln_class="xss",
                   evidence=res.evidence)
    # use the completed contract whether VALIDATED or PARTIAL: even a PARTIAL reach has already added the
    # headers/required fields that make the store land (readback is the stronger, separate guarantee).
    return res.contract


def build_from_structure(ep: dict, ctx: dict):
    """Assemble the probe from ctx (contracts + render routes + jar + browser). Returns (probe, info)
    or (None, reason) when the structure is insufficient (then the pipeline falls back to the model)."""
    browser = ctx.get("browser")
    if browser is None or not getattr(browser, "available", False):
        return None, "no browser channel"
    contracts = ctx.get("contracts") or []
    tgt = ep["path"].split("?")[0].rstrip("/")
    contract = next((c for c in contracts if c.path.split("?")[0].rstrip("/") == tgt and c.fields), None)
    if contract is None:
        return None, "no write contract for this endpoint"
    content_field = pick_content_field(contract.fields)
    if not content_field:
        return None, "no content field in contract"
    rr = ctx.get("render_routes") or {}
    token = _token(ep["path"])
    render_forms = pick_render_route(token, rr.get("spa_routes", []))
    id_endpoint = pick_id_endpoint(token, rr.get("item_read_endpoints", []))
    # fresh, isolated privileged session for the store (the shared jar may be clobbered by other probes)
    jar = _fresh_jar(ctx["base"], ctx.get("login_creds")) or ctx.get("jar")
    # AGENT-1 RENDER RELATIONSHIP (create->render edge discovered from Agent 1's observations): if one was
    # validated for this write contract, use it -- the render surface AND the renderable-context field
    # values (e.g. a category) that the server/discovery crawl could never guess. This is what previously
    # had to be hand-supplied (the render URL + category); now it comes from Agent 1's observed instances.
    rel = _lookup_relationship(ctx, contract)
    rel_src = None
    if rel is not None:
        render_forms = [rel.render_template]
        id_endpoint = rel.render_template
        contract.values = {**(getattr(contract, "values", {}) or {}), **(rel.create_overrides or {})}
        rel_src = "agent1-render-relationship"
    # AUTONOMOUS REACH COMPLETION (M1): before we trust this contract, drive a benign op and let the
    # server complete it -- the AJAX header it demands, the required fields it rejects for, the readback
    # locator. A contract the server actually accepts is what makes BOTH the render-surface crawl and the
    # final store LAND instead of silently failing. Gated so the baseline (off) is the prior behavior.
    if ctx.get("validate_reach") and getattr(contract, "confidence", "") != "validated":
        contract = _complete_reach(ctx, contract, content_field, render_forms, id_endpoint, jar)
    src = rel_src or "spa-route"
    if not render_forms:
        # SERVER-RENDERED app (no SPA route table): DISCOVER the render surface by planting a marker
        # and crawling for where it displays as HTML. Deterministic; the agent/LLM is the fallback.
        form = discover_render_pattern(ctx["base"], contract, content_field, jar=jar, id_endpoint=id_endpoint)
        if form:
            render_forms = [form]
            src = "crawl-discovered"
    if not render_forms:
        return None, f"no render surface found for '{token}' (SPA route absent + crawl found none)"
    probe = build_probe(ctx["base"], contract=contract, content_field=content_field,
                        render_forms=render_forms, id_endpoint=id_endpoint,
                        jar=jar, browser=browser)
    info = (f"contract={contract.method} {contract.path} field={content_field} "
            f"render={render_forms[0]} ({src}) id_probe={id_endpoint}")
    return probe, info
