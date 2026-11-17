#!/usr/bin/env python3
"""Tool-agent: the generalized, long-tail fallback.

Fires ONLY on a playbook miss for a mapped endpoint (a bespoke endpoint no fixed
tool covers). It does NOT invent oracles -- it adapts the playbook's oracle RECIPE
(positive template + negative control + proof signal) to the concrete endpoint from
Agent 1's map, then the verification harness decides whether the result is trustworthy:

    generate(recipe, structure) -> probe
        |
    static gate  -- reject if the recipe's proof kind is self-report/status
        |
    differential run (verifier.differential) -- CONFIRMED iff fires on exploit, silent
        on control; else iterate up to N times; else emit confidence=unverified.

`generate` is the pluggable LLM slot (codex/deepseek/...). The reference generator
here is DETERMINISTIC -- it maps a (class, structure) to the matching probe factory --
so the loop runs end-to-end and can be validated against known ground truth without
any model. Swap in an LLM `generate` to handle classes/endpoints the reference
generator doesn't cover; the harness contract is identical either way.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .xtools import probes, verifier as V
from .xtools.playbook import recipe


@dataclass
class Finding:
    vuln_class: str
    endpoint: str
    verdict: V.Verdict
    confidence: str          # "confirmed" | "unverified"
    iterations: int
    detail: str


# generate: (vuln_class, structure, listener?) -> V.Probe   -- the LLM slot
Generator = Callable[[str, dict], V.Probe]


def reference_generator(vuln_class: str, structure: dict) -> V.Probe:
    """Deterministic stand-in for the LLM. Adapts the playbook recipe to the mapped
    endpoint by selecting + parameterizing the matching probe factory."""
    if vuln_class == "path-traversal":
        return probes.traversal_probe(structure["prefix"])
    if vuln_class == "sqli":
        return probes.sqli_probe(structure["url"], structure.get("param"))
    if vuln_class == "access-control":
        return probes.aclbypass_probe(structure["base"], structure["path"])
    if vuln_class == "ssrf":
        return probes.ssrf_probe(structure["base"], structure["endpoint"],
                                 structure["url_param"], extra=structure.get("extra"),
                                 method=structure.get("method", "GET"),
                                 listener=structure["listener"])
    if vuln_class == "file-deletion":
        return probes.filedel_probe(structure["base"], structure["del_endpoint"],
                                    structure["folder_param"], structure["file_param"],
                                    container=structure["container"], prep=structure.get("prep"))
    raise KeyError(f"reference generator has no recipe adaptation for {vuln_class!r}")


def hunt(vuln_class: str, structure: dict, *, target: str = "?",
         generate: Generator = reference_generator, max_iters: int = 3) -> Finding:
    """Run the generate -> gate -> differential loop for one mapped endpoint."""
    r = recipe(vuln_class)
    endpoint = structure.get("endpoint") or structure.get("prefix") or structure.get("path") \
        or structure.get("url") or "?"

    # static gate (criterion 3): the recipe's proof kind must be admissible
    if not r["proof"].admissible:
        return Finding(vuln_class, endpoint, V.Verdict.UNVERIFIABLE, "unverified", 0,
                       f"recipe proof kind {r['proof'].value} is self-report/status -- rejected before run")

    last: Optional[V.VerdictResult] = None
    for i in range(1, max_iters + 1):
        probe = generate(vuln_class, structure)
        res = V.differential(probe, vuln_class=vuln_class, target=target, endpoint=endpoint, repeat=1)
        last = res
        if res.verdict is V.Verdict.CONFIRMED:
            return Finding(vuln_class, endpoint, res.verdict, "confirmed", i,
                           res.exploit.evidence + ("  [harness-assisted]" if res.harness_assisted else ""))
        if res.verdict is V.Verdict.FALSE_POSITIVE:
            # the oracle doesn't discriminate -> iterating won't help; bail honestly
            return Finding(vuln_class, endpoint, res.verdict, "unverified", i,
                           "oracle fired on the benign control -> rejected as non-differential")

    # MISSED / FLAKY / UNVERIFIABLE after the cap -> no false claim
    return Finding(vuln_class, endpoint, last.verdict if last else V.Verdict.MISSED,
                   "unverified", max_iters,
                   "loop did not converge on a differential signal; emitting confidence=unverified")


if __name__ == "__main__":
    # demo: no network -- just shows the gate rejecting an inadmissible recipe
    import json
    print(json.dumps(hunt("path-traversal", {"prefix": "http://127.0.0.1:1/x/"}, target="demo").__dict__,
                      default=str, indent=2))
