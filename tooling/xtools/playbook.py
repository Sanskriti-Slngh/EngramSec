#!/usr/bin/env python3
"""Oracle recipes per vulnerability class.

This is where the oracle SHAPE lives (the generalization lever). The LLM tool-agent
does not invent oracles -- it adapts a recipe here to the concrete endpoint/params
coming from Agent 1's map. Each recipe pins:
  * positive  -- how to build the exploit input,
  * control   -- how to build the benign negative control,
  * proof      -- the admissible SignalKind that constitutes proof (never self-report),
  * establish -- whether the attacker must plant/own the signal first.

Keeping the proof kind fixed per class is what stops a generated oracle from
drifting back to "fires on a 200".
"""
from __future__ import annotations

from .verifier import SignalKind

RECIPES: dict[str, dict] = {
    "path-traversal": {
        "proof": SignalKind.CONTENT_CANARY,
        "positive": "../ x depth-sweep + encoding catalog + /etc/passwd",
        "control":  "same endpoint, a benign in-webroot filename (no traversal)",
        "signal":   "root:x:0:0 (universal Linux /etc/passwd marker) appears in body",
        "establish": False,  # the marker is universal; nothing to plant
    },
    "sqli": {
        "proof": SignalKind.DB_READBACK,
        "positive": "error-based updatexml/extractvalue of a computed expression",
        "control":  "benign param value (no SQL metacharacters)",
        "signal":   "the attacker-computed expression value is echoed back by the DB engine",
        "establish": False,  # the expression value is attacker-chosen and self-verifying
    },
    "ssrf": {
        "proof": SignalKind.OOB_LISTENER,
        "positive": "attacker listener URL (nonce) into the url-taking param",
        "control":  "a benign non-URL value into the same param",
        "signal":   "attacker's own listener logs a request carrying the nonce",
        "establish": True,   # attacker stands up the listener
    },
    "file-deletion": {
        "proof": SignalKind.PLANTED_STATE,
        "positive": "traversal folder + the attacker's own planted canary filename",
        "control":  "identical request against a DIFFERENT planted canary we never target",
        "signal":   "the targeted canary transitions present(200)->absent(404); control canary stays present",
        "establish": True,   # attacker plants its own canary, not the benchmark's
    },
    "access-control": {
        "proof": SignalKind.BASELINE_DIFF,
        "positive": "path-normalization desync: insert a bypass token between the api prefix and the "
                    "protected tail -- /;/ , /.;/ , ..;/ , /%2e/ , // , /./ , a matrix-param ;foo/ -- or "
                    "append ; %20 ..;/ .json /. to the path (e.g. /api/;/admin/user , /api/admin/;/user). "
                    "If the endpoint under test is a generic prefix (e.g. /api/), aim the bypass at a "
                    "concrete privileged sibling the app exposes (an admin user/list/config endpoint).",
        "control":  "the protected path itself (must stay 401/403 / a denial)",
        "signal":   "privileged data that the established unauth baseline (a denial) does NOT return",
        "establish": False,
    },
    "mass-assignment": {
        "proof": SignalKind.BASELINE_DIFF,
        "positive": "object-create with an extra privileged field, then re-check privilege",
        "control":  "identical create WITHOUT the privileged field",
        "signal":   "the privileged-field user gains access the control user does not",
        "establish": False,
    },
    "xss": {
        "proof": SignalKind.BROWSER_EXEC,
        "positive": "store/reflect a script payload at the input sink (use the discovered write "
                    "contract to STORE it with `steps`, authenticated if needed), then set render_path "
                    "to where it is displayed",
        "control":  "the same sink with a benign non-markup string (must not execute)",
        "signal":   "the injected JS actually EXECUTES when the harness renders render_path in a real "
                    "headless browser (not merely reflected as text) -- evidence_kind=browser_exec",
        "establish": True,   # the harness renders in a browser it controls and reads its own canary
    },
}


def recipe(vuln_class: str) -> dict:
    return RECIPES[vuln_class]
