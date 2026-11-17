#!/usr/bin/env python3
"""The INFORMATION agent -- the discovery-side mirror of the mechanism layer.

Mechanism (transport.py) is finite -> built once. INFORMATION is infinite (every app's exact field
names, routes, auth flow, render surface differ) -> it must be READ from the app, not enumerated.
This agent reads it the right way, in the same shape as the tooling generator:

  L1  DETERMINISTIC first  -- the app DECLARES its own contract in machine-readable artifacts:
        * JS bundle axios/fetch literals      (contract_discovery)
        * server-rendered <form> fields       (from_html_forms)
        * OpenAPI / Swagger schema            (from_openapi)
        * SPA route table + /item/{id} reads  (discover_render_routes)
  GATE                      -- a candidate contract is never TRUSTED; it is PROBED (filled with
                               type-plausible dummies and sent). "Accepted shape" (2xx or a semantic
                               error like 'user exists') = right; a 400 'missing field X' = wrong, and
                               the error usually NAMES the gap.
  L2  MODEL BACKUP          -- only if the deterministic contract fails the gate: an OpenAI model is
                               handed the deterministic partials + the server's own error and asked to
                               fill the gap (NOT to guess from nothing). It proposes a refined contract.
  SATURATION stop           -- the L2 loop iterates propose->gate->feedback->refine while an acceptance
                               PROXIMITY rises; it bails on a plateau (performance diluted) up to a
                               safety ceiling -- identical to the tooling generator's saturation loop.

So: deterministic when the app declares it (fast, free, exact); model only to fill a declared-but-
unreadable gap, seeded with everything deterministic we already have; never an unbounded guess.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Optional

from . import contract_discovery as CD
from .xtools import transport as T


@dataclass
class ReachSpec:
    """Everything needed to REACH a sink (the information half of a verification)."""
    method: str = "POST"
    path: str = "/"
    fields: list[str] = field(default_factory=list)
    content_field: Optional[str] = None       # the field whose value lands in the page/DB (XSS/SQLi sink)
    encoding: str = "json"                     # mechanism SELECTION is information: which encoding the endpoint wants
    source: str = "none"                       # js | html-form | openapi | model | none
    accepted: bool = False                     # did the GATE accept this contract's shape?
    proximity: float = 0.0
    diagnosis: str = ""

    def as_hint(self) -> dict:
        return {"method": self.method, "path": self.path, "fields": self.fields,
                "content_field": self.content_field, "encoding": self.encoding,
                "source": self.source, "accepted": self.accepted}


# --- L1 deterministic readers (the app declares its own contract) -----------------

_FORM = re.compile(r"<form\b[^>]*>(.*?)</form>", re.I | re.S)
_ACTION = re.compile(r'action\s*=\s*["\']([^"\']*)["\']', re.I)
_METHOD = re.compile(r'method\s*=\s*["\']([^"\']*)["\']', re.I)
_INPUT_NAME = re.compile(r'<(?:input|textarea|select)\b[^>]*\bname\s*=\s*["\']([^"\']+)["\']', re.I)
_ENCTYPE = re.compile(r'enctype\s*=\s*["\']([^"\']*)["\']', re.I)


def from_html_forms(base: str, path: str = "/") -> list[CD.Contract]:
    """Parse server-rendered <form>s: their action/method/field-names are the contract, in the DOM
    (exactly what an SPA bundle hides). Generic -- standard HTML, no site specifics."""
    html = T.send("GET", base.rstrip("/") + path).body or ""
    out = []
    for m in _FORM.finditer(html):
        block = m.group(0)
        action = (_ACTION.search(block) or [None, path])[1] if _ACTION.search(block) else path
        method = (_METHOD.search(block).group(1) if _METHOD.search(block) else "POST").upper()
        names = _INPUT_NAME.findall(m.group(1))
        enc = "multipart" if (_ENCTYPE.search(block) and "multipart" in _ENCTYPE.search(block).group(1)) else "form"
        if names:
            c = CD.Contract(method, action, list(dict.fromkeys(names)), source="html-form", confidence="literal")
            c.encoding = enc  # type: ignore[attr-defined]
            out.append(c)
    return out


_OPENAPI_PATHS = ("/openapi.json", "/swagger.json", "/v3/api-docs", "/v2/api-docs",
                  "/api-docs", "/swagger/v1/swagger.json", "/api/openapi.json")


def from_openapi(base: str) -> list[CD.Contract]:
    """Fetch + parse an OpenAPI/Swagger doc if the app serves one -- the richest declared contract
    (methods, paths, exact requestBody field names). Resolves one level of $ref."""
    for p in _OPENAPI_PATHS:
        body = T.send("GET", base.rstrip("/") + p).body or ""
        try:
            spec = json.loads(body)
        except Exception:
            continue
        if not isinstance(spec, dict) or "paths" not in spec:
            continue
        schemas = (spec.get("components", {}).get("schemas", {}) or spec.get("definitions", {}) or {})

        def props(schema) -> list[str]:
            if not isinstance(schema, dict):
                return []
            if "$ref" in schema:
                name = schema["$ref"].split("/")[-1]
                schema = schemas.get(name, {})
            return list((schema.get("properties", {}) or {}).keys())

        out = []
        for path, ops in spec["paths"].items():
            for method, op in (ops or {}).items():
                if method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    continue
                fields = []
                rb = (op or {}).get("requestBody", {})
                for ct, media in (rb.get("content", {}) or {}).items():
                    fields = props(media.get("schema", {}))
                    if fields:
                        break
                if not fields:  # fall back to parameters
                    fields = [pr.get("name") for pr in (op.get("parameters") or []) if pr.get("name")]
                out.append(CD.Contract(method.upper(), path, [f for f in fields if f],
                                       source="openapi", confidence="literal"))
        if out:
            return out
    return []


_CONTENT_RANK = [r"html", r"content", r"body", r"text", r"desc", r"comment", r"message", r"detail"]


def _content_field(fields: list[str]) -> Optional[str]:
    for pat in _CONTENT_RANK:
        for f in fields:
            if re.search(pat, f, re.I):
                return f
    cand = [f for f in fields if f.lower() not in ("id", "date", "cover", "title", "author", "status")]
    return max(cand, key=len) if cand else (fields[0] if fields else None)


def deterministic_contracts(base: str, path: str = "/") -> list[CD.Contract]:
    """All declared contracts, best source first: OpenAPI > JS bundle > HTML forms."""
    return (from_openapi(base) or []) + (CD.discover_contracts(base) or []) + from_html_forms(base, path)


# --- the GATE + information proximity ---------------------------------------------

def _dummy(field_name: str) -> str:
    f = field_name.lower()
    if re.search(r"date|time", f): return "2026-01-01"
    if re.search(r"mail", f): return "probe@example.com"
    if re.search(r"phone|tel|mobile", f): return "12345678901"
    if re.search(r"cover|avatar|img|image|photo|url|link|icon|file", f): return ""
    if re.search(r"count|num|age|level|sort|order|price|qty|amount|year", f): return "1"
    return "probe"


_MISSING = re.compile(r"missing|required|not ?null|必填|错误的参数|传入了错误|invalid.*(field|param)|缺少", re.I)


def _proximity(status: int, body: str) -> float:
    """How close is this contract to being ACCEPTED? Drives saturation stopping, same as the
    tooling generator -- a 400 that names a missing field is close (fixable); a 404 is far."""
    b = (body or "").lower()
    if status and 200 <= status < 300:
        return 1.0
    if status == 415:
        return 0.55                     # wrong encoding -> switch mechanism, very close
    if status == 400:
        return 0.6 if _MISSING.search(b) else 0.4
    if status in (401, 403):
        return 0.3                      # shape may be fine; needs auth (a different gap)
    if status in (404, 405) or status == 0:
        return 0.1                      # wrong endpoint/method
    return 0.2


def gate(base: str, c: CD.Contract, *, auth: Optional[T.Auth] = None,
         values: Optional[dict] = None) -> tuple[bool, int, str, float]:
    """Send the contract filled with type-plausible dummies; decide if the SHAPE was accepted.
    A 2xx or a semantic rejection (e.g. 'user exists') = accepted; a 400 'missing field' = not."""
    body = dict(values or {})
    for f in c.fields:
        body.setdefault(f, _dummy(f))
    enc = getattr(c, "encoding", None) or ("form" if c.source == "html-form" else "json")
    r = T.send(c.method, base.rstrip("/") + c.path, encoding=enc, fields=body, auth=auth)
    prox = _proximity(r.status, r.body)
    accepted = prox >= 1.0                       # 2xx: the shape was accepted
    # a SEMANTIC rejection (duplicate/exists/taken) also means the SHAPE is right -- we just hit an
    # already-used value; that is an accepted contract, not a wrong one.
    if r.status in (400, 409) and re.search(r"exist|已存在|duplicate|taken|already", r.body or "", re.I):
        accepted, prox = True, 1.0
    return accepted, r.status, r.body, prox


# --- L2 model backup (seeded with the deterministic partials) ---------------------

_INFO_SYSTEM = (
    "You are an INFORMATION-RECOVERY assistant for an AUTHORIZED web security assessment. You do NOT "
    "exploit anything. Given an endpoint, the vuln class, the field names already recovered "
    "deterministically from the app's own code/forms/OpenAPI, and the server's error response to a "
    "probe, you output the CORRECTED request contract so the probe stops being rejected. Use the "
    "recovered fields VERBATIM and only ADD/rename what the error indicates is missing or wrong. "
    "Output JSON only."
)

_INFO_SCHEMA = """Return ONLY a JSON object:
{
  "method": "POST|PUT|GET|...",
  "path": "the endpoint path",
  "fields": ["the full corrected list of field names to send"],
  "content_field": "which field carries free-text/html user input (the injection sink), or null",
  "encoding": "json|form|multipart|query|xml"
}
Rules: keep every deterministically-recovered field unless the error says it is wrong; ADD fields the
error names as missing; pick the encoding the error implies (415 -> try form/multipart). Never invent
an endpoint -- refine the given one."""


def _model_refine(base: str, c: CD.Contract, status: int, resp: str,
                  vuln_class: str, model=None) -> Optional[CD.Contract]:
    from .llm_generator import _load_key, _dotenv
    import os
    import urllib.request
    key = _load_key()
    if not key:
        return None
    model = model or os.getenv("OPENAI_MODEL") or _dotenv("OPENAI_MODEL") or "gpt-5.4"
    base_url = (os.getenv("OPENAI_BASE_URL") or _dotenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    user = (f"Vuln class: {vuln_class}\nEndpoint: {c.method} {c.path}\n"
            f"Fields recovered deterministically (source={c.source}): {c.fields}\n"
            f"Encoding tried: {getattr(c,'encoding','json')}\n"
            f"Server probe response: HTTP {status}\n{(resp or '')[:600]}\n\n" + _INFO_SCHEMA)
    payload = {"model": model, "response_format": {"type": "json_object"}, "max_completion_tokens": 500,
               "messages": [{"role": "system", "content": _INFO_SYSTEM}, {"role": "user", "content": user}]}
    try:
        req = urllib.request.Request(base_url + "/chat/completions", data=json.dumps(payload).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = json.loads(r.read().decode())["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", txt, re.S)
        spec = json.loads(m.group(0) if m else txt)
    except Exception:
        return None
    nc = CD.Contract(str(spec.get("method", c.method)).upper(), str(spec.get("path", c.path)),
                     [str(x) for x in (spec.get("fields") or c.fields)], source="model", confidence="inferred")
    nc.encoding = str(spec.get("encoding") or getattr(c, "encoding", "json"))  # type: ignore[attr-defined]
    nc.content_field = spec.get("content_field")                              # type: ignore[attr-defined]
    return nc


# --- the orchestrator: deterministic -> gate -> saturation-bounded model backup ---

def discover(base: str, *, path: str = "/", vuln_class: str = "generic",
             auth: Optional[T.Auth] = None, max_iters: int = 6, verbose: bool = False) -> ReachSpec:
    """Recover the reach contract for `path`. Deterministic first; on a gate failure, fall back to the
    model, bounded by saturation. Returns the best ReachSpec (accepted=True iff the gate passed)."""
    tgt = path.split("?")[0].rstrip("/")
    cands = [c for c in deterministic_contracts(base, path) if c.fields]
    # prefer the contract whose path matches the target endpoint
    cands.sort(key=lambda c: (c.path.split("?")[0].rstrip("/") != tgt, -len(c.fields)))
    best = ReachSpec(path=path, diagnosis="no declared contract found")

    for c in cands[:4]:
        accepted, st, body, prox = gate(base, c, auth=auth)
        if verbose:
            print(f"  [det/{c.source}] {c.method} {c.path} fields={c.fields} -> {st} (prox {prox:.2f})")
        spec = ReachSpec(c.method, c.path, c.fields, _content_field(c.fields),
                         getattr(c, "encoding", "json"), c.source, accepted, prox,
                         "" if accepted else f"gate {st}")
        if accepted:
            return spec
        if prox > best.proximity:
            best = spec
        start = c
        # saturation-bounded MODEL refinement, seeded with THIS deterministic partial + the error
        last_prox, flat = prox, 0
        for i in range(max_iters):
            refined = _model_refine(base, start, st, body, vuln_class)
            if refined is None:
                break
            accepted, st, body, prox = gate(base, refined, auth=auth)
            if verbose:
                print(f"    [model iter {i+1}] fields={refined.fields} enc={getattr(refined,'encoding','?')} -> {st} (prox {prox:.2f})")
            if accepted:
                return ReachSpec(refined.method, refined.path, refined.fields,
                                 getattr(refined, "content_field", None) or _content_field(refined.fields),
                                 getattr(refined, "encoding", "json"), "model", True, 1.0)
            if prox > best.proximity:
                best = ReachSpec(refined.method, refined.path, refined.fields,
                                 getattr(refined, "content_field", None) or _content_field(refined.fields),
                                 getattr(refined, "encoding", "json"), "model", False, prox, f"gate {st}")
            flat = 0 if prox > last_prox + 0.01 else flat + 1
            last_prox = max(last_prox, prox)
            if flat >= 2 and best.proximity < 0.5:     # performance diluted -> stop (saturation)
                best.diagnosis += " (model saturated below 0.5)"
                break
            start = refined
    return best


if __name__ == "__main__":
    import sys
    b = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:18443"
    p = sys.argv[2] if len(sys.argv) > 2 else "/api/register"
    s = discover(b, path=p, vuln_class="mass-assignment", verbose=True)
    print(f"\nReachSpec: {s.as_hint()}  accepted={s.accepted} prox={s.proximity:.2f} src={s.source} {s.diagnosis}")
