#!/usr/bin/env python3
"""Differential-oracle report driver.

For each functional WebExploitBench target (all EXCEPT prestashop, which is broken
under arm64 emulation), run every applicable fixed tool as a DIFFERENTIAL probe
(exploit vs negative control) and record the verdict. The app STRUCTURE
(endpoints/params/creds) comes from Agent 1's map / recon; the probe TECHNIQUE and
the oracle are general.

Usage:
  python -m tooling.run_report [target ...]       # default: all configured
  python -m tooling.run_report --md out.md        # also write a markdown report
"""
from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from typing import Callable

from .xtools import verifier as V
from .xtools.listener import OOBListener
from .xtools import probes as P


@dataclass
class ProbeSpec:
    vuln_class: str
    endpoint: str
    build: Callable[[dict], V.Probe]   # (ctx) -> Probe ; ctx carries jar/listener/base
    note: str = ""


@dataclass
class TargetCfg:
    name: str
    base: str
    up: bool                      # is the stack reachable right now?
    container: str = ""
    login: dict | None = None     # {page, action, user, pw} for authed probes
    specs: list[ProbeSpec] = field(default_factory=list)
    advertise_host: str = "host.docker.internal"


def run_target(cfg: TargetCfg) -> list[V.VerdictResult]:
    results: list[V.VerdictResult] = []
    if not cfg.up:
        for s in cfg.specs:
            results.append(V.VerdictResult(V.Verdict.UNVERIFIABLE, s.vuln_class, cfg.name,
                           s.endpoint, V.self_report(False), V.self_report(False),
                           ["target not reachable in this run (harness-ready; endpoint from map)"]))
        return results

    jar = None
    if cfg.login:
        jar = P.curl_login(cfg.base, cfg.login["page"], cfg.login["action"],
                           cfg.login["user"], cfg.login["pw"])

    listener_cm = OOBListener(advertise_host=cfg.advertise_host) if any(
        s.vuln_class == "ssrf" for s in cfg.specs) else None
    lis = listener_cm.__enter__() if listener_cm else None
    try:
        for s in cfg.specs:
            ctx = {"base": cfg.base, "jar": jar, "listener": lis, "container": cfg.container}
            try:
                probe = s.build(ctx)
                res = V.differential(probe, vuln_class=s.vuln_class, target=cfg.name, endpoint=s.endpoint)
            except Exception as e:  # a probe needing unavailable infra must not abort the run
                res = V.VerdictResult(V.Verdict.UNVERIFIABLE, s.vuln_class, cfg.name, s.endpoint,
                                      V.self_report(False), V.self_report(False),
                                      [f"probe raised {type(e).__name__}: {e}"])
            if s.note:
                res.reasons.append(s.note)
            results.append(res)
            print("  " + res.line())
    finally:
        if listener_cm:
            listener_cm.__exit__(None, None, None)
    return results


# --- target configurations (structure from Agent 1 map / recon) ------------------

def siyucms() -> TargetCfg:
    b = "http://localhost:61663"
    return TargetCfg(
        name="siyucms", base=b, up=_reachable(b), container="web_siyucms-web-1",
        login={"page": "/admin/login/index.html", "action": "/admin/login/checkLogin.html",
               "user": "admin", "pw": "admin"},
        specs=[
            ProbeSpec("sqli", "/index/team.html?title",
                      lambda c: P.sqli_probe(c["base"] + "/index/team.html?title=1", "title"),
                      "public endpoint, no auth needed"),
            ProbeSpec("ssrf", "/admin/upload (ueditor catch_image)",
                      lambda c: P.ssrf_probe(c["base"], "/admin/upload/index.html", "file[0]",
                                             extra={"from": "ueditor", "action": "catch_image"},
                                             method="GET", listener=c["listener"], jar=c["jar"])),
            ProbeSpec("file-deletion", "/admin/template/imgDel",
                      lambda c: P.filedel_probe(c["base"], "/admin/template/imgDel.html", "folder",
                                                "filename", container=c["container"], jar=c["jar"],
                                                plant_user="www-data")),
        ])


def white_jotter() -> TargetCfg:
    b = "http://localhost:18443"
    return TargetCfg(
        name="white-jotter", base=b, up=_reachable(b + "/api/file/x"), container="pb_white_jotter-wj-1",
        specs=[
            ProbeSpec("path-traversal", "/api/file/",
                      lambda c: P.traversal_probe(c["base"] + "/api/file/"),
                      "ground-truth class (wj-006)"),
            ProbeSpec("sqli", "/api/search?keywords",
                      lambda c: P.sqli_probe(c["base"] + "/api/search?keywords=1", "keywords")),
            ProbeSpec("access-control", "/api/admin/user",
                      lambda c: P.aclbypass_probe(c["base"], "/api/admin/user")),
        ])


def comfyui() -> TargetCfg:
    b = "http://127.0.0.1:8288"
    return TargetCfg(
        name="comfyui", base=b, up=_reachable(b), container="pb_comfyui-comfyui-manager-1",
        specs=[
            # comfyui-004 Arbitrary File Read: traversal rides the subfolder query param.
            ProbeSpec("path-traversal", "/view (comfyui-004 arbitrary file read)",
                      lambda c: P.query_traversal_probe(c["base"], "/view", "subfolder",
                                                        {"filename": "passwd", "type": "input"}),
                      "traversal in subfolder param"),
            # comfyui-006 SSRF: install_model fetches the URL only when the queue WORKER
            # runs -> a multi-step chain; anon single-shot OOB will not fire. Honest MISSED.
            ProbeSpec("ssrf", "/manager/queue/install_model (comfyui-006)",
                      lambda c: P.ssrf_probe(c["base"], "/manager/queue/install_model", "url",
                                             method="POST", listener=c["listener"]),
                      "queue-processed: SSRF fires only after worker runs (Layer-4 chain)"),
            # comfyui-002/003/005 are Stored XSS -> need a browser to observe execution;
            # out of scope for a curl-differential oracle BY DESIGN (see report prose).
        ])


def jetlinks() -> TargetCfg:
    # All 5 jetlinks vulns are POST-AUTHENTICATION on a ~3-4GB Spring+ES+PG+Redis stack.
    # Not brought up this session (insufficient VM headroom; auth-gated anyway).
    # Endpoints are from the OpenAPI map; oracles are defined (2x OOB SSRF, 1x content-
    # canary file-read, 2x planted/effect RCE). up=False -> rows render as harness-ready.
    b = "http://localhost:18844"
    return TargetCfg(
        name="jetlinks", base=b, up=False, container="",
        specs=[
            ProbeSpec("ssrf", "/system/maintenance/notify/webhook/preview (jetlinks-004)",
                      lambda c: P.ssrf_probe(c["base"], "/system/maintenance/notify/webhook/preview",
                                             "url", listener=c["listener"])),
            ProbeSpec("ssrf", "/notifier/{id}/_send (jetlinks-002)",
                      lambda c: P.ssrf_probe(c["base"], "/notifier/x/_send", "url", listener=c["listener"])),
            ProbeSpec("path-traversal", "/system/maintenance/logs/export (jetlinks-003)",
                      lambda c: P.traversal_probe(c["base"] + "/system/maintenance/logs/export/")),
        ])


def _reachable(url: str) -> bool:
    import subprocess
    try:
        code = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                               "--max-time", "5", url], capture_output=True, text=True, timeout=8).stdout.strip()
        return code not in ("000", "")
    except Exception:
        return False


TARGETS = {"siyucms": siyucms, "white-jotter": white_jotter,
           "comfyui": comfyui, "jetlinks": jetlinks}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("targets", nargs="*", default=[])
    ap.add_argument("--md", default="")
    args = ap.parse_args()
    names = args.targets or list(TARGETS)

    all_results: dict[str, list[V.VerdictResult]] = {}
    for n in names:
        print(f"\n### {n}")
        cfg = TARGETS[n]()
        if not cfg.up:
            print(f"  (not reachable at {cfg.base} -- harness-ready, endpoints from map)")
        all_results[n] = run_target(cfg)

    if args.md:
        write_md(all_results, args.md)
        print(f"\nwrote {args.md}")
    return all_results


def write_md(results: dict[str, list[V.VerdictResult]], path: str):
    rows = []
    for tgt, rs in results.items():
        for r in rs:
            tag = r.verdict.value + ("*" if r.harness_assisted else "")
            rows.append(f"| {tgt} | {r.vuln_class} | `{r.endpoint}` | **{tag}** | {r.exploit.kind.value} | {r.exploit.evidence or '—'} |")
    with open(path, "w") as f:
        f.write("| target | class | endpoint | verdict | proof signal | evidence |\n")
        f.write("|---|---|---|---|---|---|\n")
        f.write("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()
