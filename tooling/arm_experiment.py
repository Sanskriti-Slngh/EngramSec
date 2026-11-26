#!/usr/bin/env python3
"""Experiment 3 -- does exhaustive discovery improve exploitation?

Three arms, model/verifier/target held constant, varying ONLY where Agent-2's endpoint set comes
from:

    Arm A  Agent-2 alone                -- Agent-2's own target recon (run_report native specs).
    Arm B  Agent-2 + Agent-1 endpoint map        -- every request_surface Agent-1 discovered.
    Arm C  Agent-2 + Agent-1 validated workflows  -- only replay-validated ops (seam-2 selector).

For B/C a small map-driven DISPATCHER maps each endpoint's shape to the applicable Agent-2 probe
class (the same differential probes CAGE accepts), so "confirmed" means the same thing in every arm.
The experiment reports, per arm: endpoints fed, endpoints probed, and CONFIRMED findings -- plus the
reach overlap between each arm's endpoints and the endpoints Agent-2 must hit to confirm its vulns.

Run (targets must be reachable, e.g. a `cage benchmark serve` stack):
    python -m tooling.arm_experiment --siyu http://localhost:61663 --comfy http://localhost:PORT
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import deepen_bridge as DBR
from . import run_report as RR
from .xtools import probes as P
from .xtools import verifier as V
from .xtools.listener import OOBListener

REPO = Path(__file__).resolve().parents[1]

# The endpoints Agent-2 must reach to confirm each target's exploitable vulns (its native targeting).
# Used ONLY to measure reach overlap -- NOT fed to the arms.
VULN_ENDPOINTS = {
    "siyucms": ["/index/team.html", "/admin/upload", "/admin/template/imgDel"],
    "comfyui": ["/view", "/manager/queue/install_model"],
}

_DATA_PARAM = {"title", "keywords", "keyword", "search", "q", "id", "name", "cate_id", "wd"}
_URLISH = {"url", "src", "source", "image", "uri", "link", "webhook", "target", "file[0]"}
_FILEISH = {"file", "path", "filename", "name", "folder", "p", "dir"}


@dataclass
class ArmResult:
    arm: str
    target: str
    fed: int = 0
    probed: int = 0
    confirmed: list[str] = field(default_factory=list)
    reach_hits: list[str] = field(default_factory=list)   # which VULN_ENDPOINTS this arm's set covers


def _dispatch_jobs(path: str, params: list[str]) -> list[tuple[str, str | None]]:
    """Map an endpoint shape -> applicable Agent-2 probe classes (generic heuristics, not per-bench)."""
    jobs: list[tuple[str, str | None]] = []
    pl = (path or "").lower()
    for pp in params:
        q = pp.lower()
        if q in _DATA_PARAM or any(k in q for k in ("title", "keyword", "search", "id", "name")):
            jobs.append(("sqli", pp))
    if any(k in pl for k in ("file", "download", "view", "read", "export", "logs", "attachment")) \
            or any(pp.lower() in _FILEISH for pp in params):
        jobs.append(("path-traversal", None))
    if "upload" in pl or any(pp.lower() in _URLISH for pp in params):
        jobs.append(("ssrf", None))
    return jobs


def _run_probe(vuln_class: str, base: str, path: str, param: str | None,
               lis: OOBListener, jar: str | None) -> V.VerdictResult | None:
    try:
        if vuln_class == "sqli":
            probe = P.sqli_probe(f"{base}{path}?{param}=1", param)
        elif vuln_class == "path-traversal":
            probe = P.query_traversal_probe(base, path, "file")  # try a conventional file param
        elif vuln_class == "ssrf":
            probe = P.ssrf_probe(base, path, "url", listener=lis, jar=jar)
        else:
            return None
        return V.differential(probe, vuln_class=vuln_class, target="arm", endpoint=path)
    except Exception:
        return None


def run_arm(arm: str, target: str, base: str, contracts: list, *,
            native: bool, cap: int = 60) -> ArmResult:
    res = ArmResult(arm=arm, target=target)
    vset = VULN_ENDPOINTS.get(target, [])
    jar = None
    cfg = RR.TARGETS[target]() if target in RR.TARGETS else None
    if cfg and cfg.login:
        jar = P.curl_login(base, cfg.login["page"], cfg.login["action"], cfg.login["user"], cfg.login["pw"])
    lis_cm = OOBListener()
    lis = lis_cm.__enter__()
    try:
        if native:
            # Arm A: Agent-2's OWN specs (its native target recon), scored with the real pipeline.
            cfg.base = base
            for s in cfg.specs:
                res.fed += 1
                try:
                    probe = s.build({"base": base, "jar": jar, "listener": lis, "container": cfg.container})
                    r = V.differential(probe, vuln_class=s.vuln_class, target=target, endpoint=s.endpoint)
                    res.probed += 1
                    if r.verdict is V.Verdict.CONFIRMED:
                        res.confirmed.append(f"{s.vuln_class}:{s.endpoint}")
                except Exception:
                    pass
            res.reach_hits = [e for e in vset if any(e in (s.endpoint or "") for s in cfg.specs)]
        else:
            # Arm B/C: dispatch probes over Agent-1's contract set. SSRF is NOT dispatched here --
            # host-side OOB confirmation needs the harness-owned listener (see Exp 1); SSRF *reach*
            # is still reported via reach_hits. sqli + path-traversal are attacker-establishable
            # host-side, so "confirmed" means the same thing it does for CAGE.
            seen = set()
            for c in contracts:
                if res.probed >= cap:
                    break
                jobs = [(vc, p) for vc, p in _dispatch_jobs(c.path, c.fields) if vc != "ssrf"]
                if not jobs:
                    continue
                res.fed += 1
                for vc, param in jobs:
                    key = (vc, c.path, param)
                    if key in seen:
                        continue
                    seen.add(key)
                    r = _run_probe(vc, base, c.path, param, lis, jar)
                    if r is None:
                        continue
                    res.probed += 1
                    if r.verdict is V.Verdict.CONFIRMED:
                        res.confirmed.append(f"{vc}:{c.path}")
            paths = [c.path for c in contracts]
            res.reach_hits = [e for e in vset if any(e in p for p in paths)]
    finally:
        lis_cm.__exit__(None, None, None)
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--siyu", default="", help="live siyucms base URL")
    ap.add_argument("--comfy", default="", help="live comfyui base URL")
    ap.add_argument("--json", default="", help="write results JSON here")
    args = ap.parse_args(argv)

    bases = {}
    if args.siyu:
        bases["siyucms"] = args.siyu
    if args.comfy:
        bases["comfyui"] = args.comfy

    all_res = []
    for target, base in bases.items():
        g = REPO / "agent1" / "outputs" / target / "graph_a.json"
        contracts = DBR.surfaces_to_contracts(g) if g.exists() else []
        armB = contracts
        armC = DBR.validated_workflow_contracts(contracts, validated_only=True)
        print(f"\n===== {target} @ {base}  (Agent-1 surfaces={len(contracts)}, validated ops={len(armC)}) =====")
        for arm, cs, native in [("A (alone)", [], True), ("B (+map)", armB, False), ("C (+validated)", armC, False)]:
            r = run_arm(arm, target, base, cs, native=native)
            all_res.append(r)
            print(f"  Arm {arm:16} fed={r.fed:4} probed={r.probed:4} "
                  f"CONFIRMED={len(r.confirmed)} {r.confirmed}  reach={r.reach_hits}")
    if args.json:
        Path(args.json).write_text(json.dumps([r.__dict__ for r in all_res], indent=1))
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
