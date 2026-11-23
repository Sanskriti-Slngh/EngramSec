"""Phase-4/5 (Cycle-3): can a DETERMINISTIC deep-hub descent recover the Category-2 residual that the
baseline frontier leaves, on the tuning fixture AND on held-out structural variants -- i.e. is an LLM
planner needed at all?

Phase-3 provenance proved the breadth_starved deep residual is 100% Category 2 (observed-but-never-selected)
plus 2 Category-5 restoration failures (which direct_url fixes). None is Category 1 (never observed) or
Category 4 (missing multi-step sequence). So the hypothesis under test is: a deterministic descent that
re-prioritises already-OBSERVED deep-hub controls closes the gap, and no multi-step LLM reasoning is
required to DISCOVER the functionality.

Arms (matched budget; same executor/graph/validators; restoration+replay counted):
  A  baseline                 current deterministic frontier
  B  template_novelty         deterministic dependency-guided descent (template_novelty_priority)
  D  direct_url               restoration-shortcut only (fixes the Cat-5 return-path failures)
  BD template_novelty+direct  the composition (scheduling fix + restoration fix)

Fixtures: the tuning instance (breadth_starved_lab) and two HELD-OUT structural variants (atlas, orchard)
from breadth_starved_variants -- different hub names/arity/depth, release positions, nav order, item counts.
Baseline does NOT saturate them (budget-starved), so a transfer-benefit is measurable (not a 1.0-vs-1.0).

  .venv/bin/python -m evaluation.deep_descent --trials 5 --seconds 60 --arms A,B,D,BD --fixtures breadth_starved_lab,atlas,orchard
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from agent1.profiles import PROFILES

ROOT = Path(__file__).resolve().parents[1]
BASE_DIR = ROOT / "agent1" / "experiments" / "deep_descent"
OUT = ROOT / "evaluation" / "results" / "deep_descent.json"

_BUDGET = {"max_seconds": 60.0, "max_browser_actions": 600, "max_transitions": 300,
           "record_unexecuted_frontier": True}
BASE: dict[str, Any] = {**PROFILES["pentest"], **_BUDGET}

# C4-ITERATE: the equivalence-policy ablation holds C1 (global_chrome_frontier_dedup) + direct_url restoration
# IDENTICAL across all policy arms, so the only difference is the sibling re-admission policy. `_D` = that
# matched base; `_EQ` adds conservative equivalence at a constant stash cap.
_D = {"restoration_shortcut": "direct_url", "global_chrome_frontier_dedup": True}
_EQ = {**_D, "conservative_instance_equivalence": True, "conservative_equiv_readmit_cap": 64}
ARMS: dict[str, dict[str, Any]] = {
    "A": {},                                                         # frozen default
    "B": {"template_novelty_priority": True},
    "D": {"restoration_shortcut": "direct_url"},
    "BD": {"template_novelty_priority": True, "restoration_shortcut": "direct_url"},
    # legacy Cycle-4 conservative arms (single-probe, unmetered) kept for continuity:
    "C": {"conservative_instance_equivalence": True},
    "CD": {"conservative_instance_equivalence": True, "restoration_shortcut": "direct_url"},
    # Cycle-4 ITERATE ablation (matched C1+direct_url): Ad baseline, R reference, B2 multi-probe, C2 budget
    # guard, D2 both (fixed-k), E2 both (adaptive-k).
    "Ad": {**_D},
    "R": {**_EQ},
    "B2": {**_EQ, "equiv_multiprobe": True},
    "C2": {**_EQ, "equiv_budget_guard": True},
    "D2": {**_EQ, "equiv_multiprobe": True, "equiv_budget_guard": True},
    "E2": {**_EQ, "equiv_multiprobe": True, "equiv_multiprobe_adaptive": True, "equiv_budget_guard": True},
}


def _start(fixture: str):
    """Return (server, url, state, inv, always, deep, tdistinct, semantic) for either the Stage-0 fixture
    or a held-out variant, normalising the two start signatures + truth sources."""
    if fixture == "breadth_starved_lab":
        from development_apps import breadth_starved_lab as M
        server, url, state = M.start_breadth_starved_lab()
        return (server, url, state, set(M.FUNCTIONAL_CAPABILITIES), set(M.ALWAYS_REACHABLE),
                set(M.DEEP_FUNCTIONAL), set(M.TEMPLATE_DISTINCT_DEEP), set(M.SEMANTIC_ONLY_DEEP))
    from development_apps.breadth_starved_variants import start_variant
    server, url, state, truth = start_variant(fixture)
    return (server, url, state, set(truth.inventory), set(truth.always_reachable),
            set(truth.deep_functional), set(truth.template_distinct_deep), set(truth.semantic_only_deep))


def run_child(fixture: str, arm: str, trial: int, out: Path, seconds: float) -> None:
    from agent1.crawl.explorer import Explorer
    from agent1.graph.exporter import write_outputs
    from agent1.graph.schema import RunConfig
    out.mkdir(parents=True, exist_ok=True)
    server, url, state, inv, always, deep, tdistinct, semantic = _start(fixture)
    try:
        cfg = dict(BASE, **ARMS[arm], max_seconds=seconds)
        config = RunConfig(start_url=url, output_dir=out, context_label=f"deep-{arm}",
                           environment_attestation=f"disposable:{fixture}-inproc-reset:{arm}", **cfg)
        t0 = time.monotonic()
        import threading
        explorer = Explorer(config, ROOT)
        samples: list[dict] = []
        stop = threading.Event()

        def _sample() -> None:
            while not stop.is_set():
                try:
                    served = set(state.snapshot().get("functions", {}))
                    m = getattr(getattr(explorer, "artifact", None), "metrics", None)
                    ba = m.browser_actions if m is not None else 0
                    samples.append({"t": round(time.monotonic() - t0, 2), "actions": ba,
                                    "cov": len(served & inv), "deep": len(served & deep)})
                except Exception:
                    pass
                stop.wait(1.0)

        sampler = threading.Thread(target=_sample, daemon=True)
        sampler.start()
        artifact = explorer.run()
        stop.set(); sampler.join(timeout=2.0)
        write_outputs(artifact, out)
        snap = state.snapshot()
        (out / "server_state.json").write_text(json.dumps(snap, default=str))
        (out / "coverage_curve.json").write_text(json.dumps(
            {"fixture": fixture, "arm": arm, "trial": trial, "inventory_size": len(inv),
             "deep_inventory_size": len(deep), "samples": samples}, default=str))
        m = artifact.metrics
        served = set(snap.get("functions", {}))
        (out / "trial.json").write_text(json.dumps({
            "fixture": fixture, "arm": arm, "trial": trial, "status": "ok",
            "wall_seconds": round(time.monotonic() - t0, 2),
            "inventory_size": len(inv), "deep_size": len(deep), "tdistinct_size": len(tdistinct),
            "semantic_size": len(semantic),
            "served_total": len(served & inv), "served_deep": len(served & deep),
            "served_tdistinct": len(served & tdistinct), "served_semantic": len(served & semantic),
            "missed_deep": sorted(deep - served),
            "root_reloads": getattr(m, "discovery_root_reloads", None),
            "restoration_actions": getattr(m, "restoration_actions", None),
            "replay_validated": getattr(m, "replay_success_numerator", None),
            "replay_denominator": getattr(m, "replay_success_denominator", None),
            "incorrect_state_merges": getattr(m, "incorrect_state_merges", 0),
            "unsafe_restorations_suppressed": getattr(m, "unsafe_restorations_suppressed", 0),
            "browser_actions": m.browser_actions, "advertised_unexecuted": m.advertised_unexecuted,
            "siblings_readmitted": getattr(m, "conservative_siblings_readmitted", 0),
            "classes_expanded": getattr(m, "conservative_classes_expanded", 0),
            "equiv_probes_total": getattr(m, "equiv_probes_total", 0),
            "equiv_classes_homogeneous": getattr(m, "equiv_classes_homogeneous", 0),
            "equiv_classes_paused": getattr(m, "equiv_classes_paused", 0),
        }, default=str))
    except Exception as e:  # noqa: BLE001
        import traceback
        (out / "trial.json").write_text(json.dumps({"fixture": fixture, "arm": arm, "trial": trial,
            "status": "error", "error": f"{type(e).__name__}: {e}",
            "tb": traceback.format_exc().splitlines()[-6:]}))
    finally:
        server.shutdown()


def _spread(xs: list[float]) -> dict | None:
    v = sorted(x for x in xs if isinstance(x, (int, float)))
    if not v:
        return None
    return {"min": v[0], "med": round(st.median(v), 4), "max": v[-1],
            "std": round(st.pstdev(v), 4) if len(v) > 1 else 0.0}


def collect(fixture: str, arm: str, trials: int, label: str) -> dict:
    rows = []
    for t in range(trials):
        tp = BASE_DIR / label / fixture / arm / f"trial_{t}" / "trial.json"
        if tp.exists():
            rows.append(json.loads(tp.read_text()))
    ok = [r for r in rows if r.get("status") == "ok"]
    if not ok:
        return {"status": "no_ok", "rows": rows}
    inv, deep = ok[0]["inventory_size"], ok[0]["deep_size"]
    td, sem = ok[0]["tdistinct_size"], ok[0]["semantic_size"]
    return {"n": len(ok), "inventory_size": inv, "deep_size": deep,
            "recall": _spread([r["served_total"] / max(1, inv) for r in ok]),
            "deep_recall": _spread([r["served_deep"] / max(1, deep) for r in ok]),
            "tdistinct_recall": _spread([r["served_tdistinct"] / max(1, td) for r in ok]),
            "semantic_recall": _spread([r["served_semantic"] / max(1, sem) for r in ok]),
            "root_reloads": _spread([r.get("root_reloads") for r in ok]),
            "replay_validated": _spread([r.get("replay_validated") for r in ok]),
            "actions": _spread([r.get("browser_actions") for r in ok]),
            "incorrect_state_merges": max(r.get("incorrect_state_merges", 0) for r in ok),
            "unsafe_restorations_suppressed": max(r.get("unsafe_restorations_suppressed", 0) for r in ok),
            "siblings_readmitted": _spread([r.get("siblings_readmitted", 0) for r in ok]),
            "equiv_probes_total": _spread([r.get("equiv_probes_total", 0) for r in ok]),
            "classes_paused": _spread([r.get("equiv_classes_paused", 0) for r in ok])}


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("child")
    for a in ("fixture", "arm"):
        c.add_argument(f"--{a}", required=True)
    c.add_argument("--trial", type=int, required=True)
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--arms", default="A,B,D,BD")
    ap.add_argument("--fixtures", default="breadth_starved_lab,atlas,orchard")
    ap.add_argument("--label", default="c3deep")
    args = ap.parse_args()
    if args.cmd == "child":
        run_child(args.fixture, args.arm, args.trial, args.out, args.seconds)
        return
    arms = [a for a in args.arms.split(",") if a]
    fixtures = [f for f in args.fixtures.split(",") if f]
    for a in arms:
        if a not in ARMS:
            raise SystemExit(f"unknown arm {a}; known {list(ARMS)}")
    results: dict[str, Any] = {"label": args.label, "arms": {a: ARMS[a] for a in arms}, "fixtures": {}}
    for fx in fixtures:
        results["fixtures"][fx] = {}
        for arm in arms:
            for trial in range(args.trials):
                out = BASE_DIR / args.label / fx / arm / f"trial_{trial}"
                cmd = [sys.executable, "-m", "evaluation.deep_descent", "child", "--fixture", fx,
                       "--arm", arm, "--trial", str(trial), "--out", str(out), "--seconds", str(args.seconds)]
                proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600,
                                      env=dict(os.environ, PYTHONPATH=str(ROOT)))
                tag = "ok" if proc.returncode == 0 else f"ERR {(proc.stderr.strip().splitlines() or ['?'])[-1][:120]}"
                print(f"{fx}/{arm} t{trial}: {tag}")
            agg = collect(fx, arm, args.trials, args.label)
            results["fixtures"][fx][arm] = agg
            d = agg.get("deep_recall") or {}
            td = agg.get("tdistinct_recall") or {}
            se = agg.get("semantic_recall") or {}
            print(f"  => {fx}/{arm}: deep={d.get('med')} tdistinct={td.get('med')} semantic={se.get('med')} "
                  f"reloads={(agg.get('root_reloads') or {}).get('med')} merges={agg.get('incorrect_state_merges')}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=1, default=str) + "\n")
    print("\nwrote", OUT)


if __name__ == "__main__":
    main()
