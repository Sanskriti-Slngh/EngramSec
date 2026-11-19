#!/usr/bin/env python3
"""Reach VALIDATION -- the stronger 'complete reach' definition.

Extracting parameter names is NOT a recovered contract. A workflow is ready for security testing only
when (1) its endpoint/method/fields/headers/auth are understood, (2) a BENIGN operation SUCCEEDS with
evidence of the intended server-side effect, (3) the resulting object/state can be READ BACK, and
(4) it reproduces from a known start. This module proves (1)-(3) by actually DOING a benign op and
reading it back, iterating on the server's own feedback:

  - an unexpected HTML response  -> wrong protocol/headers (e.g. add X-Requested-With) and retry;
  - "<field> cannot be empty / 排序不能为空 / is required" -> the contract is missing a required input;
    add it (deterministically if the label is an ascii field name, else via the model which also
    translates a localized label) and retry;
  - a success signal but the object is NOT found on readback -> created-but-unfindable: the readback/
    rendering workflow is unresolved (PARTIAL), not done.

Only a benign op that SUCCEEDS and is READABLE BACK yields VALIDATED. Every attempt's exact error is
recorded. Nothing here uses a vulnerability label or an exploit payload -- the marker is a benign nonce.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import contract_discovery as CD
from . import information as INFO
from .xtools import transport as T

# a server saying a field is empty/required -- in English, or a localized (CJK) label. The CJK "empty"
# phrasing varies by app: 不能为空 / 不可以为空 / 不可为空 / 不能為空 / 不可為空 (simp+trad, 能/可以/可 variants),
# plus 必填 ("required"). Captured once so both the ascii-name and localized-label branches use it.
_EMPTY_CN = r"(?:不能|不可(?:以)?)[为為]空|必[填须須]"
# the server naming a missing required input (ascii field name OR a localized label)
_MISSING = re.compile(rf"([A-Za-z_][\w]*)\s*(?:cannot be empty|can't be empty|is required|required|{_EMPTY_CN})"
                      rf"|([^\s,.:：]+?)\s*(?:{_EMPTY_CN})", re.I)
_SUCCESS = re.compile(r'"code"\s*:\s*1\b|"success"\s*:\s*true|"status"\s*:\s*(?:true|1)\b|'
                      r'成功|保存成功|添加成功|注册成功|created|saved|added|ok\b', re.I)
_FAILCODE = re.compile(r'"code"\s*:\s*(?:0|[45]\d\d)\b|"success"\s*:\s*false|error|失败|错误|无效', re.I)


def _looks_html(body: str) -> bool:
    return body.lstrip().lower().startswith(("<!doctype", "<html", "<head", "<body"))


def _benign(field_name: str) -> str:
    """A benign, type-plausible value -- never a payload."""
    f = field_name.lower()
    if re.search(r"status|enable|active", f):
        return "1"
    if re.search(r"sort|order|num|count|level|cate|price|qty|amount|year|weight|parent", f):
        return "0"
    if re.search(r"date|time", f):
        return "2026-01-01"
    if re.search(r"mail", f):
        return "probe@example.com"
    if re.search(r"phone|tel|mobile", f):
        return "12345678901"
    # a NAME / PATH / identifier TEXT field is REQUIRED input the server validates, not a binary upload:
    # filename, file_name, filepath, path, slug, title, name, label, alias. Give it a plausible string --
    # NEVER blank it. (A blanked required name field is rejected "<name> cannot be empty" and the whole
    # write fails before it even runs -- a real, generic bug: "filename" matched the file-upload rule
    # below and was blanked, so a template/file EDIT contract could never complete. The concrete existing
    # value an EDIT needs comes from a discovered prerequisite via field_overrides, not from here.)
    if re.search(r"name|path|slug|title|label|alias|ident|keyword|tag", f):
        return "probe"
    # a pure BINARY-UPLOAD / URL field (a real multipart file or a remote URL we won't synthesize) -> leave
    # empty; these are typically optional. Reached only after the name/path case above has returned, so
    # "filename"/"filepath" never land here.
    if re.search(r"url|link|img|image|cover|photo|icon|file|logo|avatar|pic|attach|upload", f):
        return ""
    return "probe"


_ID_IN_RESP = (r'"id"\s*:\s*"?(\d+)', r'/(\d+)\.html', r'[?&]id=(\d+)', r'/id/(\d+)', r'"(?:insertId|lastId)"\s*:\s*(\d+)')


def _id_from_response(body: str) -> Optional[str]:
    """The create op usually tells you where its object went -- an id in the JSON, or a redirect URL
    carrying it. This is the 'create -> obtain id' edge of the create->read relationship."""
    for pat in _ID_IN_RESP:
        m = re.search(pat, body or "")
        if m:
            return m.group(1)
    return None


def generic_readback(base: str, read_patterns: list, nonce: str, *, auth: Optional[T.Auth] = None,
                     create_body: str = "", id_max: int = 80) -> Optional[str]:
    """Discover the readback WITHOUT a hand-written per-site function: given the read endpoints discovery
    found (e.g. '/item/{id}' templates or a listing path) and the create response, obtain the object's id
    from the response and read it back, else scan the read endpoints for our nonce. Returns the locator.
    The read_patterns themselves come from discovery (SPA routes / Agent 1's graph), not conventions."""
    import subprocess
    want = re.sub(r"[^A-Za-z0-9]", "", nonce)

    def fetch(path: str) -> str:
        args = ["curl", "-s", "--path-as-is", "--max-time", "6"]
        if auth and auth.kind == "cookie" and auth.jar:
            args += ["-b", auth.jar]
        try:
            return subprocess.run([*args, base.rstrip("/") + path], capture_output=True, text=True, timeout=9).stdout or ""
        except Exception:
            return ""

    iid = _id_from_response(create_body)
    for pat in (read_patterns or []):
        if "{id}" in pat:
            ids = [iid] if iid else [str(i) for i in range(id_max, 0, -1)]
            for i in ids:
                if want in re.sub(r"[^A-Za-z0-9]", "", fetch(pat.replace("{id}", str(i)))):
                    return pat.replace("{id}", str(i))
        elif want in re.sub(r"[^A-Za-z0-9]", "", fetch(pat)):
            return pat
    return None


@dataclass
class ReachResult:
    status: str                      # "VALIDATED" | "PARTIAL" | "BLOCKED"
    contract: CD.Contract
    evidence: str = ""
    errors: list = field(default_factory=list)   # (iter, exact server feedback / action taken)
    wrote: bool = False              # the benign op produced a server SUCCESS signal (the write landed);
                                     # distinguishes WRITE_FAILED (contract still incomplete) from a write
                                     # that SUCCEEDED but whose effect wasn't read back -- the caller must
                                     # NOT assume "missing readback" when the write itself never succeeded.
    nonce: str = ""                  # the benign marker planted (so a caller can search OTHER observation
                                     # contexts/sessions for this exact value -- cross-zone effect location).


def validate_reach(base: str, contract: CD.Contract, *, auth: Optional[T.Auth] = None,
                   marker_field: Optional[str] = None, readback: Optional[Callable[[str], Optional[str]]] = None,
                   read_patterns: Optional[list] = None, field_overrides: Optional[dict] = None,
                   vuln_class: str = "generic", max_iters: int = 6, use_model: bool = True) -> ReachResult:
    """Drive a benign operation to VALIDATED (succeeds + readable back), completing the contract from the
    server's feedback. Supply either `readback(nonce) -> locator | None`, or `read_patterns` (discovered
    read endpoints, e.g. ['/item/{id}']) and the validator discovers the readback itself via the create
    response's id (generic_readback). `field_overrides` pins specific create-field values that a rendering
    prerequisite demands -- e.g. a renderable category/parent id LEARNED from an object Agent 1 observed
    rendering (not a constant); these override the benign defaults but never the marker. VALIDATED means
    (2)+(3) -- a benign op succeeds AND reads back; it is NOT yet proof of (4) reproduce-from-clean-start,
    which the differential referee establishes separately (the higher REPRODUCIBLE status)."""
    nonce = "VLD" + uuid.uuid4().hex[:8].upper()
    fields = [f for f in contract.fields if f.lower() != "id"]
    enc = getattr(contract, "encoding", None) or ("form" if contract.source == "html-form" else "json")
    headers: dict = {}
    errors: list = []
    overrides = {k: v for k, v in (field_overrides or {}).items()}
    mf = marker_field or INFO._content_field(fields) or (fields[0] if fields else None)

    def _mk(values: Optional[dict] = None, where: str = "") -> CD.Contract:
        # carry the FULL execution detail, not just field names: the encoding, the headers that were
        # needed (e.g. X-Requested-With), the field values proven to work (constraints), and where the
        # object reads back -- so downstream can reproduce the op.
        return CD.Contract(contract.method, contract.path, list(fields), source="validated",
                           confidence="validated", encoding=enc, headers=dict(headers),
                           values=dict(values or {}), readback=where)

    for it in range(1, max_iters + 1):
        body = {f: _benign(f) for f in fields}
        body.update({k: v for k, v in overrides.items() if k in fields})   # observed render prerequisites
        if mf:
            body[mf] = nonce                                               # the marker always wins
        r = T.send(contract.method, base.rstrip("/") + contract.path, encoding=enc,
                   fields=body, auth=auth, headers=headers or None)

        # (protocol) an unexpected HTML page usually means the endpoint wants an AJAX request
        if _looks_html(r.body) and "X-Requested-With" not in headers:
            errors.append((it, "unexpected HTML response -> set X-Requested-With: XMLHttpRequest"))
            headers["X-Requested-With"] = "XMLHttpRequest"
            continue

        succeeded = bool(_SUCCESS.search(r.body)) and not (_FAILCODE.search(r.body) and not _SUCCESS.search(r.body))
        if succeeded:
            # (3) find/read back the object -- a supplied readback, else discover it from the read
            # endpoints + the create response's id.
            if readback is not None:
                where = readback(nonce)
            elif read_patterns:
                where = generic_readback(base, read_patterns, nonce, auth=auth, create_body=r.body)
            else:
                # no way to read back -> criterion (3) unmet -> PARTIAL, never VALIDATED. But the WRITE
                # SUCCEEDED (wrote=True): the caller may still locate the effect in another observation
                # context/session (cross-zone effect location) using `nonce`.
                errors.append((it, "op reported success but NO readback/read-endpoint available -> cannot prove the object exists"))
                return ReachResult("PARTIAL", _mk(body), "op reported success but no readback configured; "
                                   "cannot prove the server-side object -> investigate readback/rendering",
                                   errors, wrote=True, nonce=nonce)
            if where:
                errors.append((it, f"benign op succeeded AND object readable back at {where}"))
                return ReachResult("VALIDATED", _mk(body, where), f"succeeds + readable back ({where})",
                                   errors, wrote=True, nonce=nonce)
            errors.append((it, "success signal but object NOT found on readback -> readback/render unresolved"))
            return ReachResult("PARTIAL", _mk(body), "created but not findable; investigate readback/rendering",
                               errors, wrote=True, nonce=nonce)

        # (failure) translate the error -> complete the contract
        m = _MISSING.search(r.body or "")
        added = None
        if m:
            label = (m.group(1) or m.group(2) or "").strip()
            if label and re.fullmatch(r"[A-Za-z_][\w]*", label) and label.lower() not in [x.lower() for x in fields]:
                fields.append(label.lower())                              # deterministic: ascii field name
                added = label.lower()
        if added is None and use_model:                                   # model: localized label / ambiguous
            nc = INFO._model_refine(base, _mk(), r.status, r.body, vuln_class)
            new = [f for f in (nc.fields if nc else []) if f not in fields]
            if new:
                fields += new
                added = new
        errors.append((it, f"HTTP {r.status}: {(r.body or '')[:70]!r} -> added {added}"))
        if added is None:
            return ReachResult("PARTIAL", _mk(), f"unresolved server error: {(r.body or '')[:90]}", errors)

    return ReachResult("PARTIAL", _mk(), "max iterations without a validated benign op", errors)
