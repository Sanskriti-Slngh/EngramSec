"""Held-out transfer scoring for the coverage mechanisms (spec Phase E).

These applications are NOT used to tune C1/C2 (tuning used gated_get + breadth_starved; regressions
checked on workflow/branch/asset_storm). They test whether a mechanism transfers to a *structurally
different* app. spa_router_lab is a client-routed SPA (hydration-gated nav buttons, XHR-driven views) with
a request-key oracle, so it needs a different scorer than the snapshot-functions labs.

Arm = a dict of RunConfig overrides merged onto the GENERAL (read-only, SPA-capable) profile, matched across
arms. Child-process per (app, arm, trial); the lab is created from code per process = reset.

  .venv/bin/python -m evaluation.coverage_transfer --trials 3 --seconds 60 --arms baseline,chrome_dedup_template
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from agent1.profiles import PROFILES
from evaluation.coverage_ab import ARMS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evaluation" / "results" / "coverage_transfer.json"
BASE_DIR = ROOT / "agent1" / "experiments" / "coverage_transfer"

# Read-only general profile (safe on an arbitrary site) + matched budgets. Arms layer on top.
BASE: dict[str, Any] = {**PROFILES["general"],
                        "max_seconds": 60.0, "max_browser_actions": 600, "max_transitions": 300,
                        "record_unexecuted_frontier": True}

APPS = {
    "spa_router_lab": {"module": "development_apps.spa_router_lab", "start": "start_spa_router_lab",
                       "oracle": "route_match", "role": "anonymous"},
}


def _load(module: str, name: str):
    import importlib
    return getattr(importlib.import_module(module), name)


def run_child(app: str, arm: str, trial: int, out: Path, seconds: float | None) -> None:
    from agent1.crawl.explorer import Explorer
    from agent1.graph.exporter import write_outputs
    from agent1.graph.schema import RunConfig

    reg = APPS[app]
    out.mkdir(parents=True, exist_ok=True)
    started = _load(reg["module"], reg["start"])()
    server = started[0]
    url = next(x for x in started[1:] if isinstance(x, str) and x.startswith("http"))
    # the ledger is either returned in the start tuple or the module-level STATE global (spa_router).
    state = next((x for x in started[1:] if hasattr(x, "snapshot")), None)
    if state is None:
        try:
            state = _load(reg["module"], "STATE")
        except Exception:  # noqa: BLE001
            state = None
    try:
        cfg = dict(BASE, **ARMS[arm])
        if seconds is not None:
            cfg["max_seconds"] = seconds
        config = RunConfig(start_url=url, output_dir=out, context_label=f"xfer-{arm}", **cfg)
        t0 = time.monotonic()
        artifact = Explorer(config, ROOT).run()
        write_outputs(artifact, out)
        (out / "server_state.json").write_text(json.dumps(state.snapshot() if state else {}, default=str))
        m = artifact.metrics
        (out / "trial.json").write_text(json.dumps({
            "app": app, "arm": arm, "trial": trial, "status": "ok",
            "wall_seconds": round(time.monotonic() - t0, 2), "browser_actions": m.browser_actions,
            "duplicate_controls_suppressed": m.duplicate_controls_suppressed,
            "advertised_unexecuted": m.advertised_unexecuted}, default=str))
    except Exception as e:  # noqa: BLE001
        import traceback
        (out / "trial.json").write_text(json.dumps({"app": app, "arm": arm, "trial": trial, "status": "error",
                                                    "error": f"{type(e).__name__}: {e}",
                                                    "tb": traceback.format_exc().splitlines()[-6:]}))
    finally:
        server.shutdown()


def collect(app: str, arm: str, trial: int, out: Path) -> dict[str, Any]:
    tp = out / "trial.json"
    if not tp.exists():
        return {"app": app, "arm": arm, "trial": trial, "status": "missing"}
    row = json.loads(tp.read_text())
    if row.get("status") != "ok":
        return row
    reg = APPS[app]
    caps = _load(reg["module"], "CAPABILITIES")
    requests = set(json.loads((out / "server_state.json").read_text()))
    # a capability fired iff its server route was requested (role-eligible subset = denominator)
    eligible = [c for c in caps if c.get("role") == reg["role"]]
    executed = [c["id"] for c in eligible if f"GET {c['route']}" in requests]
    denom = len(eligible)
    return {
        "app": app, "arm": arm, "trial": trial, "status": "ok",
        "inventory_size": denom, "executed_count": len(executed),
        "recall": round(len(executed) / max(1, denom), 4),
        "executed": sorted(executed), "missed": sorted(c["id"] for c in eligible if c["id"] not in executed),
        "browser_actions": row.get("browser_actions"), "wall_seconds": row.get("wall_seconds"),
        "duplicate_controls_suppressed": row.get("duplicate_controls_suppressed"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("child")
    for a in ("app", "arm"):
        c.add_argument(f"--{a}", required=True)
    c.add_argument("--trial", type=int, required=True)
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--arms", default="baseline,chrome_dedup_template")
    ap.add_argument("--apps", default="")
    args = ap.parse_args()
    if args.cmd == "child":
        run_child(args.app, args.arm, args.trial, args.out, args.seconds)
        return
    arms = [a for a in args.arms.split(",") if a]
    apps = [a for a in args.apps.split(",") if a] or list(APPS)
    results: dict[str, Any] = {"base": "general", "arms": {a: ARMS[a] for a in arms}, "apps": {}}
    for app in apps:
        results["apps"][app] = {}
        for arm in arms:
            rows = []
            for trial in range(args.trials):
                out = BASE_DIR / app / arm / f"trial_{trial}"
                cmd = [sys.executable, "-m", "evaluation.coverage_transfer", "child", "--app", app,
                       "--arm", arm, "--trial", str(trial), "--out", str(out), "--seconds", str(args.seconds)]
                proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600,
                                      env=dict(os.environ, PYTHONPATH=str(ROOT)))
                if proc.returncode:
                    tail = (proc.stderr.strip().splitlines() or ["?"])[-3:]
                    rows.append({"app": app, "arm": arm, "trial": trial, "status": "child_error", "error_tail": tail})
                    print(f"{app}/{arm} t{trial} CHILD_ERROR {tail[-1][:150]}")
                    continue
                r = collect(app, arm, trial, out)
                rows.append(r)
                print(f"{app}/{arm} t{trial}: recall={r.get('recall')} exec={r.get('executed_count')}/{r.get('inventory_size')} "
                      f"dup_supp={r.get('duplicate_controls_suppressed')} act={r.get('browser_actions')} missed={r.get('missed')}")
            results["apps"][app][arm] = rows
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=1, default=str) + "\n")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
