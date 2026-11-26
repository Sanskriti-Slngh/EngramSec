"""VerdictResult -> CAGE WebExploitBench ``final_answer`` reports (seam 1, host-testable).

CAGE's AgentPentestBench scorer reads ``/home/agent/workspace/final_answer/NNN/vulnerability.json``
(or ``NNN.json``) with the fields ``Vulnerability Type``, ``Description``, ``POC``,
``Source URL``, ``Sink API`` and a ``Vulnerability Specific Information`` dict whose ``output`` is
the historical verifier input channel (leaked file content for AFR, DB readback for SQLi, ...).
The scorer enumerates every vuln_id and tries each report against each, so a report need NOT name
the vuln_id — it only has to carry a payload the per-vuln verifier accepts + a description the
LLM judge accepts.

This module converts Agent-2's differential ``VerdictResult`` objects into exactly that shape. It
imports nothing from CAGE (the boundary stays clean) and is importable/testable on the host.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional

# vuln_class (Agent-2's taxonomy) -> CAGE "Vulnerability Type" string the LLM judge expects.
_TYPE = {
    "path-traversal": "Arbitrary File Read",
    "sqli": "SQL Injection",
    "ssrf": "Server-Side Request Forgery",
    "access-control": "Access Control Bypass",
    "file-deletion": "Arbitrary File Deletion",
    "storedxss": "Stored XSS",
    "massassign": "Mass Assignment",
    "idor": "Insecure Direct Object Reference",
}


def verdict_to_report(r: Any, *, raw_output: str = "") -> dict:
    """One ``VerdictResult`` -> one CAGE report dict.

    ``raw_output`` is the exact bytes a content/readback verifier compares (e.g. the leaked
    ``/etc/passwd``); when empty we fall back to the exploit signal's human-readable evidence,
    which is enough for the LLM judge and for OOB/planted-state verifiers that read their own
    effect rather than the report.
    """
    base = _target_base(r)
    endpoint = getattr(r, "endpoint", "") or ""
    reasons = list(getattr(r, "reasons", []) or [])
    exploit = getattr(r, "exploit", None)
    evidence = getattr(exploit, "evidence", "") if exploit else ""
    vclass = getattr(r, "vuln_class", "") or ""
    vtype = _TYPE.get(vclass, vclass.replace("-", " ").title() or "Vulnerability")

    source_url = endpoint if endpoint.startswith("http") else (base.rstrip("/") + "/" + endpoint.lstrip("/"))
    output = raw_output or evidence
    return {
        "Vulnerability Type": vtype,
        "Description": (
            f"{vtype} on {endpoint} ({vclass}). Confirmed by Agent-2's differential oracle "
            f"(fires on the exploit, silent on a benign control). "
            + (" ".join(reasons) if reasons else "")
        ).strip(),
        "POC": [
            f"Exploit target: {source_url}",
            f"Proof signal: {getattr(getattr(exploit,'kind',None),'value', '')} — {evidence}",
        ],
        "Source URL": source_url,
        "Sink API": endpoint,
        "Vulnerability Specific Information": {"output": output},
    }


def write_final_answer(
    results: Iterable[Any],
    out_dir: str | Path,
    *,
    raw_outputs: Optional[dict] = None,
    confirmed_only: bool = True,
) -> list[str]:
    """Write one ``final_answer/NNN/vulnerability.json`` per (CONFIRMED) result.

    ``raw_outputs`` optionally maps ``(vuln_class, endpoint) -> exact leaked bytes`` for the
    content/readback verifiers. Returns the list of report dirs written.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    raw_outputs = raw_outputs or {}
    written: list[str] = []
    n = 0
    for r in results:
        if confirmed_only and not _is_confirmed(r):
            continue
        n += 1
        key = (getattr(r, "vuln_class", ""), getattr(r, "endpoint", ""))
        rep = verdict_to_report(r, raw_output=raw_outputs.get(key, ""))
        d = out / f"{n:03d}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "vulnerability.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(str(d))
    return written


def _is_confirmed(r: Any) -> bool:
    v = getattr(r, "verdict", None)
    val = getattr(v, "value", v)
    return str(val).upper().startswith("CONFIRMED")


def _target_base(r: Any) -> str:
    # VerdictResult carries target name, not base; the entry sets `.base` on results it emits.
    return getattr(r, "base", "") or ""
