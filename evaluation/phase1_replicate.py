"""Cycle-5 Phase-1: controlled replication of the Cycle-4 equivalence trade-off.

The Cycle-4 ablation ran under external host load. This re-runs the DECISIVE comparison
(baseline / guard-only / adaptive-probe+guard, plus multiprobe-only) under two budget
regimes so the policy effect is separated from machine contention:

  regime=actions   max_browser_actions is the binding budget (max_seconds slack).
                   Coverage-per-fixed-action is LOAD-INVARIANT -> the primary comparison.
  regime=walltime  max_seconds is the binding budget (Cycle-4 setting) -> load-sensitive secondary.

Per (fixture, arm, regime, trial) it records served/deep/family recall, browser_actions,
restoration_actions, wall_seconds, incorrect_state_merges, AND the 1-min host load average at
trial start -> so load is a recorded covariate, not an unexamined confound. Fixtures span families
(breadth_starved, semantic_fixtures, equiv_stress, equiv_transfer); each gets a fresh in-proc reset.

  .venv/bin/python -m evaluation.phase1_replicate --trials 5 --out scratchpad/c5/phase1.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import time
from pathlib import Path
from typing import Any

from agent1.profiles import PROFILES

ROOT = Path(__file__).resolve().parents[1]

_EQ = {"conservative_instance_equivalence": True, "conservative_equiv_readmit_cap": 64}
ARMS: dict[str, dict[str, Any]] = {
    "A": {},                                                                 # frozen baseline
    "B": {**_EQ, "equiv_multiprobe": True},                                  # multi-probe only (no guard)
    "C": {**_EQ, "equiv_budget_guard": True},                                # budget-guard only
    "E": {**_EQ, "equiv_multiprobe": True, "equiv_multiprobe_adaptive": True, "equiv_budget_guard": True},  # combined
}
# C1 + direct_url identical across all arms (as in Cycle-4), so only the equivalence policy varies.
BASE = {**PROFILES["pentest"], "global_chrome_frontier_dedup": True, "restoration_shortcut": "direct_url",
        "record_unexecuted_frontier": True, "max_transitions": 400}

REGIMES = {
    "actions": {"max_browser_actions": 100, "max_seconds": 400.0},   # action-bound (load-invariant)
    "walltime": {"max_browser_actions": 600, "max_seconds": 60.0},   # wall-bound (Cycle-4)
}

# fixtures by family -> loader
def _load(fixture: str):
    if fixture == "breadth_starved_lab":
        from development_apps import breadth_starved_lab as M
        server, url, state = M.start_breadth_starved_lab()
        class T:  # normalise to the Truth-like interface
            deep_functional = set(M.DEEP_FUNCTIONAL); inventory = set(M.FUNCTIONAL_CAPABILITIES)
            families = {c: c for c in M.DEEP_FUNCTIONAL}
        return server, url, state, T()
    from development_apps import semantic_fixtures as SF, equiv_stress as ESt, equiv_transfer as ETr
    for mod in (SF, ESt, ETr):
        if fixture in mod._FIXTURES:
            return mod.start_fixture(fixture)
    raise SystemExit(f"unknown fixture {fixture}")


def _one(fixture: str, arm: str, regime: str, trial: int) -> dict:
    from agent1.crawl.explorer import Explorer
    from agent1.graph.schema import RunConfig
    server, url, state, truth = _load(fixture)
    load0 = os.getloadavg()[0]
    t0 = time.monotonic()
    try:
        cfg = {**BASE, **REGIMES[regime], **ARMS[arm]}
        config = RunConfig(start_url=url, output_dir=ROOT / "scratchpad" / "c5" / "run",
                           context_label=f"c5-{arm}", environment_attestation=f"disposable:{fixture}:{arm}", **cfg)
        m = Explorer(config, ROOT).run().metrics
        snap = state.snapshot()
        served = set(snap.get("functions", {}))
        deep = set(truth.deep_functional)
        fams = {truth.families[d] for d in deep if d in getattr(truth, "families", {})}
        sfam = {truth.families[d] for d in (served & deep) if d in getattr(truth, "families", {})}
        return {"fixture": fixture, "arm": arm, "regime": regime, "trial": trial, "status": "ok",
                "deep_size": len(deep), "served_deep": len(served & deep),
                "family_size": len(fams), "served_family": len(sfam),
                "browser_actions": m.browser_actions,
                "restoration_actions": getattr(m, "restoration_actions", None),
                "root_reloads": getattr(m, "discovery_root_reloads", None),
                "probes": getattr(m, "equiv_probes_total", 0),
                "siblings_readmitted": getattr(m, "conservative_siblings_readmitted", 0),
                "incorrect_state_merges": getattr(m, "incorrect_state_merges", 0),
                "wall_seconds": round(time.monotonic() - t0, 2), "load_start": round(load0, 2)}
    except Exception as e:  # noqa: BLE001
        import traceback
        return {"fixture": fixture, "arm": arm, "regime": regime, "trial": trial, "status": "error",
                "error": f"{type(e).__name__}: {e}", "tb": traceback.format_exc().splitlines()[-5:]}
    finally:
        server.shutdown()


def _spread(xs):
    v = sorted(x for x in xs if isinstance(x, (int, float)))
    if not v:
        return None
    return {"min": v[0], "med": round(st.median(v), 4), "max": v[-1],
            "std": round(st.pstdev(v), 4) if len(v) > 1 else 0.0}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--arms", default="A,B,C,E")
    ap.add_argument("--regimes", default="actions,walltime")
    ap.add_argument("--fixtures",
                    default="breadth_starved_lab,equivflood,twins,clusters,vocab,portal")
    ap.add_argument("--out", type=Path, default=ROOT / "scratchpad" / "c5" / "phase1.json")
    args = ap.parse_args()
    arms = [a for a in args.arms.split(",") if a]
    regimes = [r for r in args.regimes.split(",") if r]
    fixtures = [f for f in args.fixtures.split(",") if f]
    rows: list[dict] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for regime in regimes:
        for fx in fixtures:
            for arm in arms:
                for t in range(args.trials):
                    r = _one(fx, arm, regime, t)
                    rows.append(r)
                    tag = r.get("status")
                    if tag == "ok":
                        print(f"{regime:8s} {fx:16s} {arm:2s} t{t}: deep={r['served_deep']}/{r['deep_size']} "
                              f"fam={r['served_family']}/{r['family_size']} act={r['browser_actions']} "
                              f"probes={r['probes']} load={r['load_start']} {r['wall_seconds']}s", flush=True)
                    else:
                        print(f"{regime:8s} {fx:16s} {arm:2s} t{t}: ERROR {r.get('error')}", flush=True)
                    args.out.write_text(json.dumps(rows, indent=1))  # checkpoint after each run
    # aggregate medians
    agg: dict[str, Any] = {}
    for regime in regimes:
        agg[regime] = {}
        for fx in fixtures:
            agg[regime][fx] = {}
            for arm in arms:
                ok = [r for r in rows if r["status"] == "ok" and r["regime"] == regime
                      and r["fixture"] == fx and r["arm"] == arm]
                if not ok:
                    continue
                agg[regime][fx][arm] = {
                    "n": len(ok),
                    "deep_recall": _spread([r["served_deep"] / max(1, r["deep_size"]) for r in ok]),
                    "family_recall": _spread([r["served_family"] / max(1, r["family_size"]) for r in ok]),
                    "actions": _spread([r["browser_actions"] for r in ok]),
                    "probes": _spread([r["probes"] for r in ok]),
                    "wall_seconds": _spread([r["wall_seconds"] for r in ok]),
                    "load_start": _spread([r["load_start"] for r in ok]),
                    "merges": max(r["incorrect_state_merges"] for r in ok),
                }
    args.out.write_text(json.dumps({"rows": rows, "agg": agg}, indent=1))
    print("\nwrote", args.out)


if __name__ == "__main__":
    main()
