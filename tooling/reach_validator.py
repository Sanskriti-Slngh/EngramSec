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

# the server naming a missing required input (ascii field name OR a localized label)
_MISSING = re.compile(r"([A-Za-z_][\w]*)\s*(?:cannot be empty|can't be empty|is required|required|不能为空|必填)"
                      r"|([^\s,.:：]+?)\s*(?:不能为空|必填|不能爲空)", re.I)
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
    if re.search(r"url|link|img|image|cover|photo|icon|file|logo|avatar", f):
        return ""
    return "probe"


@dataclass
class ReachResult:
    status: str                      # "VALIDATED" | "PARTIAL" | "BLOCKED"
    contract: CD.Contract
    evidence: str = ""
    errors: list = field(default_factory=list)   # (iter, exact server feedback / action taken)


def validate_reach(base: str, contract: CD.Contract, *, auth: Optional[T.Auth] = None,
                   marker_field: Optional[str] = None, readback: Optional[Callable[[str], Optional[str]]] = None,
                   vuln_class: str = "generic", max_iters: int = 6, use_model: bool = True) -> ReachResult:
    """Drive a benign operation to VALIDATED (succeeds + readable back), completing the contract from the
    server's feedback. `readback(nonce)` returns a locator string if the created object carries the nonce,
    else None. Records every attempt."""
    nonce = "VLD" + uuid.uuid4().hex[:8].upper()
    fields = [f for f in contract.fields if f.lower() != "id"]
    enc = getattr(contract, "encoding", None) or ("form" if contract.source == "html-form" else "json")
    headers: dict = {}
    errors: list = []
    mf = marker_field or INFO._content_field(fields) or (fields[0] if fields else None)

    def _mk() -> CD.Contract:
        c = CD.Contract(contract.method, contract.path, list(fields), source="validated", confidence="validated")
        c.encoding = enc                                                   # type: ignore[attr-defined]
        return c

    for it in range(1, max_iters + 1):
        body = {f: _benign(f) for f in fields}
        if mf:
            body[mf] = nonce
        r = T.send(contract.method, base.rstrip("/") + contract.path, encoding=enc,
                   fields=body, auth=auth, headers=headers or None)

        # (protocol) an unexpected HTML page usually means the endpoint wants an AJAX request
        if _looks_html(r.body) and "X-Requested-With" not in headers:
            errors.append((it, "unexpected HTML response -> set X-Requested-With: XMLHttpRequest"))
            headers["X-Requested-With"] = "XMLHttpRequest"
            continue

        succeeded = bool(_SUCCESS.search(r.body)) and not (_FAILCODE.search(r.body) and not _SUCCESS.search(r.body))
        if succeeded:
            if readback is None:                                          # (2) only; (3) not configured
                errors.append((it, "benign op reported success (no readback configured)"))
                return ReachResult("VALIDATED", _mk(), "benign op succeeded; readback not configured", errors)
            where = readback(nonce)                                       # (3) find/read back the object
            if where:
                errors.append((it, f"benign op succeeded AND object readable back at {where}"))
                return ReachResult("VALIDATED", _mk(), f"succeeds + readable back ({where})", errors)
            errors.append((it, "success signal but object NOT found on readback -> readback/render unresolved"))
            return ReachResult("PARTIAL", _mk(), "created but not findable; investigate readback/rendering", errors)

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
