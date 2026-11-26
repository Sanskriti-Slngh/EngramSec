#!/usr/bin/env python3
"""Regression tests for the two Agent-1<->Agent-2 / Agent-2<->CAGE seams.

Run: .venv/bin/python tooling/tests/test_cage_seams.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tooling import deepen_bridge as DBR          # noqa: E402
from tooling.contract_discovery import Contract   # noqa: E402
from tooling.cage import final_answer as FA       # noqa: E402

_P = 0
_F = 0


def ok(cond, name):
    global _P, _F
    if cond:
        _P += 1; print("  PASS", name)
    else:
        _F += 1; print("  FAIL", name)


# ---- seam 2: the validation verdict survives the bridge ----
def test_seam2_carries_validation(tmp):
    graph = tmp / "graph_a.json"
    graph.write_text(
        '{"request_surfaces":['
        '{"method":"POST","url":"http://h/api/admin/user","parameter_names":["id"],'
        '"outcome":"successful_resource","in_replay_validated_workflow":true},'
        '{"method":"GET","url":"http://h/static/app.css","parameter_names":[],'
        '"outcome":"successful_resource","in_replay_validated_workflow":true},'
        '{"method":"GET","url":"http://h/seen-in-a-link","parameter_names":[],'
        '"outcome":"successful_resource","in_replay_validated_workflow":false}]}'
    )
    cs = DBR.surfaces_to_contracts(graph)
    ok(len(cs) == 3, "all surfaces -> contracts")
    byp = {c.path: c for c in cs}
    ok(byp["/api/admin/user"].validated is True, "validated flag carried (was dropped before)")
    ok(byp["/seen-in-a-link"].validated is False, "unvalidated stays false")
    ok(byp["/api/admin/user"].observed_outcome == "successful_resource", "outcome carried")
    # selector drops the asset and leads with the validated API op
    ops = DBR.validated_workflow_contracts(cs)
    ok(all("/static/" not in c.path for c in ops), "static asset dropped from ops")
    ok(ops[0].path == "/api/admin/user", "validated API op ranked first")
    armc = DBR.validated_workflow_contracts(cs, validated_only=True)
    ok([c.path for c in armc] == ["/api/admin/user"], "Arm C input = validated non-asset ops only")


# ---- seam 1: VerdictResult -> CAGE final_answer ----
class _Sig:
    def __init__(self, kind, evidence):
        self.kind = type("K", (), {"value": kind})()
        self.evidence = evidence
        self.fired = True


class _V:
    def __init__(self, vclass, endpoint, evidence, confirmed=True):
        self.verdict = type("X", (), {"value": "CONFIRMED" if confirmed else "MISSED"})()
        self.vuln_class = vclass
        self.endpoint = endpoint
        self.target = "t"
        self.reasons = ["fires on exploit, silent on control"]
        self.exploit = _Sig("content-canary", evidence)
        self.base = "http://h:8443"


def test_seam1_final_answer(tmp):
    results = [
        _V("path-traversal", "/api/file/", "root:x:0:0:root:/root:/bin/bash"),
        _V("sqli", "/api/search", "no effect", confirmed=False),  # must be skipped
    ]
    written = FA.write_final_answer(results, tmp / "fa")
    ok(len(written) == 1, "only CONFIRMED findings written")
    import json
    rep = json.loads((tmp / "fa" / "001" / "vulnerability.json").read_text())
    ok(rep["Vulnerability Type"] == "Arbitrary File Read", "vuln_class -> CAGE type")
    ok(rep["Source URL"] == "http://h:8443/api/file/", "source url built from base+endpoint")
    ok("root:x:0:0" in rep["Vulnerability Specific Information"]["output"], "proof lands in output channel")


# ---- seam 1b: full leaked body reaches the verifier's output channel ----
class _SigRaw:
    def __init__(self, kind, evidence, raw):
        self.kind = type("K", (), {"value": kind})()
        self.evidence = evidence
        self.detail = {"raw": raw}
        self.fired = True


class _VRaw:
    def __init__(self, vclass, endpoint, evidence, raw):
        self.verdict = type("X", (), {"value": "CONFIRMED"})()
        self.vuln_class = vclass
        self.endpoint = endpoint
        self.target = "t"
        self.reasons = ["fires on exploit, silent on control"]
        self.exploit = _SigRaw("content-canary", evidence, raw)
        self.base = "http://comfyui-manager:8288"


def test_seam1_full_content_output(tmp):
    from tooling.cage import agent2_cage_entry as EN
    full = ("root:x:0:0:root:/root:/bin/bash\n"
            "daemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin\n"
            "bin:x:2:2:bin:/bin:/usr/sbin/nologin\n")
    r = _VRaw("path-traversal", "/view", "GET /view?... -> root:x:0:0 (truncated)", full)
    ok(EN._raw_output_for(r) == full, "entry extracts full body from exploit.detail['raw']")
    raw_outputs = {("path-traversal", "/view"): EN._raw_output_for(r)}
    FA.write_final_answer([r], tmp / "fa2", raw_outputs=raw_outputs)
    import json
    rep = json.loads((tmp / "fa2" / "001" / "vulnerability.json").read_text())
    out = rep["Vulnerability Specific Information"]["output"]
    # The CAGE AFR verifier passes on `expected in observed` OR first-3 key lines present;
    # the truncated evidence has only the root: line, so the FULL body must land in output.
    ok("daemon:x:1:1" in out and "bin:x:2:2" in out, "full /etc/passwd (not just root: line) in output")


def test_seam1_harness_assisted_class_marked():
    from tooling.cage import agent2_cage_entry as EN
    ok("file-deletion" in EN._HARNESS_ASSISTED_CLASSES, "planted-state class flagged harness-assisted")


def main():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        print("seam 2:"); test_seam2_carries_validation(tmp)
        print("seam 1:"); test_seam1_final_answer(tmp)
        print("seam 1b:"); test_seam1_full_content_output(tmp); test_seam1_harness_assisted_class_marked()
    print(f"\n{_P}/{_P + _F} passed")
    return 1 if _F else 0


if __name__ == "__main__":
    raise SystemExit(main())
