"""General multi-fixture coverage A/B for Agent 1 (overnight research campaign).

Generalizes evaluation/workflow_scheduling_ab.py beyond its 2 fixtures. The measurement
is server-side and independent of the agent's self-report: each development lab records the
capabilities it actually served in STATE.snapshot()["functions"]; operation-family recall is
|served ∩ inventory| / |inventory|. "Deep" recall excludes the always-reachable shallow caps,
so it is the discriminating signal for starvation / depth / prerequisite completion.

An ARM is a dict of RunConfig overrides merged onto BASE; baseline = {} (BASE as shipped at HEAD).
This lets any OFF/ON mechanism be measured at matched budgets. Each (fixture, arm, trial) runs in
its own child process; the lab is created from code per process, so process start == fixture reset.

  .venv/bin/python -m evaluation.coverage_ab --smoke
  .venv/bin/python -m evaluation.coverage_ab --trials 3 --seconds 60
  .venv/bin/python -m evaluation.coverage_ab --trials 3 --arms baseline,<treatment>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evaluation" / "results" / "coverage_ab.json"
BASE_DIR = ROOT / "agent1" / "experiments" / "coverage_ab"

# The shipped baseline is the `pentest` profile (general read-only traversal + authorized write-chaining):
# policy=coverage, persistent exploration, runtime listeners, robust/any readiness, eager child expansion,
# exhaustive local controls, fair_frontier_scheduling, focused_adaptive write execution, JS-driven writes.
# We derive BASE from it so "baseline" is byte-faithful to what Agent 1 actually runs on a disposable target,
# then add matched budgets + frontier recording. Only the per-arm override dict differs between arms.
from agent1.profiles import PROFILES  # noqa: E402

_MATCHED_BUDGET: dict[str, Any] = {
    "max_seconds": 60.0, "max_browser_actions": 600, "max_transitions": 300,
    "max_write_requests": 60, "replay_policy": "structure", "replay_structure_attempts": 2,
    "record_unexecuted_frontier": True,
}
BASE: dict[str, Any] = {**PROFILES["pentest"], **_MATCHED_BUDGET}

# Arm override dicts. 'baseline' is BASE unchanged. Treatments are added by later experiments.
ARMS: dict[str, dict[str, Any]] = {
    "baseline": {},
    # C1: context-scoped global-chrome frontier dedup under the coverage policy (see schema flag).
    "chrome_dedup": {"global_chrome_frontier_dedup": True},
    # C2: template-novelty priority (boost new route-templates, cancel their depth penalty).
    "template_novelty": {"template_novelty_priority": True},
    # C1+C2 combined (interaction check).
    "chrome_dedup_template": {"global_chrome_frontier_dedup": True, "template_novelty_priority": True},
    # C3: saturation-aware breadth-instance throttle (suppression, not boost).
    "breadth_throttle": {"breadth_instance_throttle": True},
    # C1+C3 combined (the two suppression mechanisms).
    "chrome_dedup_breadth": {"global_chrome_frontier_dedup": True, "breadth_instance_throttle": True},
    # ---- CYCLE-2: restoration-cost / hierarchical allocation arms (same BASE budget; restore+replay counted).
    # B0: enable the dormant prefix-reuse machinery only (scheduler unchanged) -- isolates how much the
    # root-reload tax falls just from reusing a live prefix when the popped item happens to descend.
    "prefix_reuse": {"state_reuse": "prefix"},
    # B: locality-aware descent -- prefer a queued descendant of the live page so prefix/history reuse fires.
    "locality_descent": {"state_reuse": "prefix", "locality_aware_descent": True},
    # C: adaptive region allocation -- descend only toward unobserved templates; jump when the subtree saturates.
    "adaptive_region": {"state_reuse": "prefix", "adaptive_region_allocation": True},
    # B + C1 (the validated chrome dedup), to check the restoration fix composes with the kept win.
    "locality_descent_chrome": {"state_reuse": "prefix", "locality_aware_descent": True,
                                "global_chrome_frontier_dedup": True},
    # D: direct-url restore -- reach a plain-GET deep page by ONE navigation instead of root reload + full
    # path walk (attacks the cross-subtree jump cost that prefix-reuse cannot, since those are not descendants).
    "direct_url": {"restoration_shortcut": "direct_url"},
    # D+B: direct-url jumps + prefix-reuse descents -- both restoration savers together.
    "direct_url_descent": {"state_reuse": "prefix", "restoration_shortcut": "direct_url",
                           "locality_aware_descent": True},
    # SHIP: the full proposed stack -- the Phase-4 winner (direct_url restore shortcut) composed with the
    # Cycle-1 retained win C1 (global chrome dedup). Used for held-out transfer + e2e; no default change.
    "direct_url_chrome": {"restoration_shortcut": "direct_url", "global_chrome_frontier_dedup": True},
}


def _fixture_registry() -> dict[str, dict[str, Any]]:
    """Lazy import avoided here; child imports the start fn itself. This only names the pieces."""
    return {
        "workflow_lab": {"start": "start_workflow_lab", "module": "development_apps.workflow_lab",
                         "inventory": "FUNCTIONAL_CAPABILITIES", "always": "ALWAYS_REACHABLE",
                         "unlocks": "WRITE_UNLOCKS"},
        "branch_lab": {"start": "start_branch_lab", "module": "development_apps.branch_lab",
                       "inventory": "FUNCTIONAL_CAPABILITIES", "always": "ALWAYS_REACHABLE",
                       "unlocks": "WRITE_UNLOCKS"},
        "breadth_starved_lab": {"start": "start_breadth_starved_lab", "module": "development_apps.breadth_starved_lab",
                                "inventory": "FUNCTIONAL_CAPABILITIES", "always": "ALWAYS_REACHABLE",
                                "semantic_only": "SEMANTIC_ONLY_DEEP"},
        "gated_get_lab": {"start": "start_gated_get_lab", "module": "development_apps.gated_get_lab",
                          "inventory": "FUNCTIONAL_CAPABILITIES", "always": "ALWAYS_REACHABLE"},
        "asset_storm_lab": {"start": "start_asset_storm_lab", "module": "development_apps.asset_storm_lab",
                            "inventory": "FUNCTIONAL_CAPABILITIES"},
    }


def _load(module: str, name: str):
    import importlib
    return getattr(importlib.import_module(module), name)


def run_child(fixture: str, arm: str, trial: int, out: Path, seconds: float | None) -> None:
    from agent1.crawl.explorer import Explorer
    from agent1.graph.exporter import write_outputs
    from agent1.graph.schema import RunConfig

    reg = _fixture_registry()[fixture]
    out.mkdir(parents=True, exist_ok=True)
    start_fn: Callable = _load(reg["module"], reg["start"])
    started = start_fn()
    # start fns return (server, url, state) or (server, thread, url); normalize.
    server = started[0]
    url = next(x for x in started[1:] if isinstance(x, str) and x.startswith("http"))
    state = next((x for x in started[1:] if hasattr(x, "snapshot")), None)
    # inventory for the live coverage sampler (AUC-over-actions, Phase-4 #5): read-only snapshot polling.
    inv = set(_load(reg["module"], reg["inventory"]))
    always = set(_load(reg["module"], reg["always"])) if reg.get("always") else set()
    deep_inv = inv - always
    try:
        cfg = dict(BASE, **ARMS[arm])
        if seconds is not None:
            cfg["max_seconds"] = seconds
        config = RunConfig(start_url=url, output_dir=out, context_label=f"cov-{arm}",
                           environment_attestation=f"disposable:{fixture}-inproc-reset:{arm}", **cfg)
        t0 = time.monotonic()
        # Coverage-vs-actions sampler: a daemon thread records (elapsed, browser_actions, covered, deep)
        # ~1/s by reading the in-process server ledger + the live metrics counter. Read-only; never touches
        # scheduling. The curve feeds coverage_auc.py. (counts only rise, so a torn read is harmless.)
        import threading
        explorer = Explorer(config, ROOT)
        samples: list[dict[str, Any]] = []
        stop = threading.Event()

        def _sample() -> None:
            while not stop.is_set():
                try:
                    served = set(state.snapshot().get("functions", {})) if state is not None else set()
                    ba = getattr(getattr(explorer, "artifact", None), "metrics", None)
                    ba = ba.browser_actions if ba is not None else 0
                    samples.append({"t": round(time.monotonic() - t0, 2), "actions": ba,
                                    "cov": len(served & inv), "deep": len(served & deep_inv)})
                except Exception:
                    pass
                stop.wait(1.0)

        sampler = threading.Thread(target=_sample, daemon=True)
        sampler.start()
        artifact = explorer.run()
        stop.set()
        sampler.join(timeout=2.0)
        (out / "coverage_curve.json").write_text(json.dumps(
            {"fixture": fixture, "arm": arm, "trial": trial, "inventory_size": len(inv),
             "deep_inventory_size": len(deep_inv), "samples": samples}, default=str))
        write_outputs(artifact, out)
        snap = state.snapshot() if state is not None else {}
        (out / "server_state.json").write_text(json.dumps(snap, indent=1, default=str))
        m = artifact.metrics
        (out / "trial.json").write_text(json.dumps({
            "fixture": fixture, "arm": arm, "trial": trial, "status": "ok",
            "wall_seconds": round(time.monotonic() - t0, 2),
            "advertised_unexecuted": m.advertised_unexecuted,
            "duplicate_controls_suppressed": m.duplicate_controls_suppressed,
            "unexecuted_frontier": m.unexecuted_frontier, "write_sweep": m.write_sweep,
            "browser_actions": m.browser_actions, "observed_http_requests": m.observed_http_requests,
            "elapsed_seconds": m.elapsed_seconds,
        }, default=str))
    except Exception as e:  # noqa: BLE001 - child records its own failure
        import traceback
        (out / "trial.json").write_text(json.dumps({
            "fixture": fixture, "arm": arm, "trial": trial, "status": "error",
            "error": f"{type(e).__name__}: {e}", "tb": traceback.format_exc().splitlines()[-6:]}))
    finally:
        server.shutdown()


def collect(fixture: str, arm: str, trial: int, out: Path) -> dict[str, Any]:
    tp = out / "trial.json"
    if not tp.exists():
        return {"fixture": fixture, "arm": arm, "trial": trial, "status": "missing"}
    row = json.loads(tp.read_text())
    if row.get("status") != "ok":
        return row
    reg = _fixture_registry()[fixture]
    inventory: set[str] = set(_load(reg["module"], reg["inventory"]))
    always: set[str] = set(_load(reg["module"], reg["always"])) if reg.get("always") else set()
    unlocks: dict = _load(reg["module"], reg["unlocks"]) if reg.get("unlocks") else {}
    snap = json.loads((out / "server_state.json").read_text())
    run = json.loads((out / "run.json").read_text())
    served = set(snap.get("functions", {}))
    executed = served & inventory
    deep_inv = inventory - always
    deep_exec = executed & deep_inv
    unlocked_caps = set().union(*unlocks.values()) if unlocks else set()
    unlocked_exec = sorted(executed & unlocked_caps)
    reproduced = sum(1 for t in run.get("transitions", []) if t.get("status") == "replay_validated")
    actions = row.get("browser_actions") or 0
    missed = sorted(inventory - executed)
    return {
        "fixture": fixture, "arm": arm, "trial": trial, "status": "ok",
        "inventory_size": len(inventory), "executed_count": len(executed),
        "recall": round(len(executed) / max(1, len(inventory)), 4),
        "deep_inventory_size": len(deep_inv), "deep_executed_count": len(deep_exec),
        "deep_recall": round(len(deep_exec) / max(1, len(deep_inv)), 4) if deep_inv else None,
        "replay_validated_transitions": reproduced,
        "write_unlocked_executed": unlocked_exec, "write_unlocked_count": len(unlocked_exec),
        "write_unlock_total": len(unlocked_caps),
        "advertised_unexecuted": row.get("advertised_unexecuted"),
        "duplicate_controls_suppressed": row.get("duplicate_controls_suppressed"),
        "browser_actions": actions, "observed_http": row.get("observed_http_requests"),
        "recall_per_100_actions": round(100 * len(executed) / max(1, actions), 2),
        "wall_seconds": row.get("wall_seconds"), "elapsed_seconds": row.get("elapsed_seconds"),
        "missed_capabilities": missed,
    }


def _agg(rows: list[dict]) -> dict[str, Any]:
    ok = [r for r in rows if r.get("status") == "ok"]
    if not ok:
        return {"status": "no_ok_trials", "n": 0, "rows": rows}
    def med(key):
        vals = sorted(r[key] for r in ok if isinstance(r.get(key), (int, float)))
        return vals[len(vals) // 2] if vals else None
    # capability recall is the fraction of trials in which each cap was executed (stability)
    from collections import Counter
    inv = ok[0]["inventory_size"]
    miss_freq = Counter()
    for r in ok:
        for c in r.get("missed_capabilities", []):
            miss_freq[c] += 1
    always_missed = sorted(c for c, n in miss_freq.items() if n == len(ok))
    return {
        "n": len(ok), "inventory_size": inv,
        "recall_median": med("recall"), "deep_recall_median": med("deep_recall"),
        "executed_median": med("executed_count"), "deep_executed_median": med("deep_executed_count"),
        "replay_validated_median": med("replay_validated_transitions"),
        "write_unlocked_median": med("write_unlocked_count"), "write_unlock_total": ok[0].get("write_unlock_total"),
        "advertised_unexecuted_median": med("advertised_unexecuted"),
        "duplicate_suppressed_median": med("duplicate_controls_suppressed"),
        "actions_median": med("browser_actions"), "recall_per_100_actions_median": med("recall_per_100_actions"),
        "wall_median": med("wall_seconds"),
        "always_missed_capabilities": always_missed,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("child")
    c.add_argument("--fixture", required=True)
    c.add_argument("--arm", required=True)
    c.add_argument("--trial", type=int, required=True)
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--arms", default="baseline", help="comma-separated arm names from ARMS")
    ap.add_argument("--fixtures", default="", help="comma-separated fixture subset (default: all)")
    ap.add_argument("--label", default=None)
    args = ap.parse_args()

    if args.cmd == "child":
        run_child(args.fixture, args.arm, args.trial, args.out, args.seconds)
        return

    arms = [a for a in args.arms.split(",") if a]
    for a in arms:
        if a not in ARMS:
            raise SystemExit(f"unknown arm {a}; known: {sorted(ARMS)}")
    fixtures = [f for f in args.fixtures.split(",") if f] or list(_fixture_registry())
    label = args.label or ("smoke" if args.smoke else "matched")
    trials = 1 if args.smoke else args.trials
    seconds = 30.0 if args.smoke else args.seconds
    results: dict[str, Any] = {"label": label, "base": BASE, "arms": {a: ARMS[a] for a in arms},
                               "fixtures": {}}
    for fixture in fixtures:
        results["fixtures"][fixture] = {}
        for arm in arms:
            rows = []
            for trial in range(trials):
                out = BASE_DIR / label / fixture / arm / f"trial_{trial}"
                cmd = [sys.executable, "-m", "evaluation.coverage_ab", "child",
                       "--fixture", fixture, "--arm", arm, "--trial", str(trial), "--out", str(out)]
                if seconds is not None:
                    cmd += ["--seconds", str(seconds)]
                proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=600,
                                      env=dict(os.environ, PYTHONPATH=str(ROOT)))
                if proc.returncode:
                    tail = (proc.stderr.strip().splitlines() or ["?"])[-3:]
                    rows.append({"fixture": fixture, "arm": arm, "trial": trial, "status": "child_error",
                                 "error_tail": tail})
                    print(f"{fixture}/{arm} t{trial} CHILD_ERROR {tail[-1][:160]}")
                    continue
                r = collect(fixture, arm, trial, out)
                rows.append(r)
                print(f"{fixture}/{arm} t{trial}: recall={r.get('recall')} deep={r.get('deep_recall')} "
                      f"exec={r.get('executed_count')}/{r.get('inventory_size')} "
                      f"unlock={r.get('write_unlocked_count')}/{r.get('write_unlock_total')} "
                      f"replay={r.get('replay_validated_transitions')} adv_unexec={r.get('advertised_unexecuted')} "
                      f"act={r.get('browser_actions')}")
            results["fixtures"][fixture][arm] = {"rows": rows, "agg": _agg(rows)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=1, default=str) + "\n")
    print("\nwrote", OUT)
    # compact summary
    for fixture, arms_d in results["fixtures"].items():
        for arm, d in arms_d.items():
            a = d["agg"]
            print(f"  {fixture:24s} {arm:12s} recall~{a.get('recall_median')} deep~{a.get('deep_recall_median')} "
                  f"exec~{a.get('executed_median')}/{a.get('inventory_size')} replay~{a.get('replay_validated_median')} "
                  f"always_missed={a.get('always_missed_capabilities')}")


if __name__ == "__main__":
    main()
