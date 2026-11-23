"""Cycle-4 harness: structural-similarity vs functional-equivalence, on development_apps/semantic_fixtures.

Measures, per arm x fixture x trial (matched budget / executor / graph / validators):
  distinct functionality recall (served & deep) / semantic recall / template-distinct recall
  operation-FAMILY recall       (distinct families among served deep caps / total families)
  redundant_exploration         (visits to a functionally-equivalent capability beyond the first in its family)
  false_equivalence             (deep caps that remain advertised-but-never-selected = suppressed distinct fn)
  root_reloads / restoration_actions / replay_validated / incorrect_state_merges / unsafe_suppressed
  browser_actions / advertised_unexecuted / wall_seconds  + a 1Hz coverage-vs-time/actions curve

Arms (all preserve C1 + direct_url identically; the semantic mechanisms are separately gated and default OFF):
  A   baseline            current frozen implementation
  B   semantic_features   deterministic generic semantic features (title/heading/nearby text), separate from
                          structural novelty -- NO hardcoded vocabulary
  C   conservative_equiv  retain bounded record-template siblings until evidence shows functional equivalence
                          (a visited representative exposed no distinct child subtree)
  D   learned_semantic    bounded embedding/LLM assessment over OBSERVED text only (gated; reported with cost)

  .venv/bin/python -m evaluation.semantic_ab --trials 5 --seconds 60 --arms A --fixtures twins,synonyms,homonyms,nested,vocab
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from agent1.profiles import PROFILES

ROOT = Path(__file__).resolve().parents[1]
BASE_DIR = ROOT / "agent1" / "experiments" / "semantic_ab"
OUT = ROOT / "evaluation" / "results" / "semantic_ab.json"

_BUDGET = {"max_seconds": 60.0, "max_browser_actions": 600, "max_transitions": 300,
           "record_unexecuted_frontier": True}
# C1 + direct_url ON in every arm (preserve the Cycle-1/2 wins; attributable because identical across arms).
BASE: dict[str, Any] = {**PROFILES["pentest"], **_BUDGET,
                        "global_chrome_frontier_dedup": True, "restoration_shortcut": "direct_url"}

# Constant stash cap across all equivalence arms so the ablation isolates the re-admission POLICY, not the
# ceiling (64 > every fixture's class size, so no sibling is silently dropped -> "unresolved, not deleted").
_EQ = {"conservative_instance_equivalence": True, "conservative_equiv_readmit_cap": 64}
ARMS: dict[str, dict[str, Any]] = {
    # Cycle-4 ITERATE ablation (A/B/C/D) + reference conservative arm (R) + adaptive-probe variant (E).
    "A": {},                                                         # baseline (frozen)
    "R": {**_EQ},                                                    # reference: conservative equivalence (unmetered)
    "B": {**_EQ, "equiv_multiprobe": True},                          # multi-probe only
    "C": {**_EQ, "equiv_budget_guard": True},                        # budget guard only
    "D": {**_EQ, "equiv_multiprobe": True, "equiv_budget_guard": True},               # both (fixed-k)
    "E": {**_EQ, "equiv_multiprobe": True, "equiv_multiprobe_adaptive": True,
          "equiv_budget_guard": True},                              # both (adaptive-k probing)
    # legacy single-feature arms retained for continuity
    "semB": {"semantic_novelty_features": True},
}


def _start(fixture: str):
    # Dispatch across the three fixture families (all return (server, url, state, Truth)): development
    # fixtures (semantic_fixtures + equiv_stress) and the frozen independent-transfer apps (equiv_transfer).
    from development_apps import semantic_fixtures as _sem
    from development_apps import equiv_stress as _stress
    from development_apps import equiv_transfer as _xfer
    for mod in (_sem, _stress, _xfer):
        if fixture in mod._FIXTURES:
            return mod.start_fixture(fixture)
    raise SystemExit(f"unknown fixture {fixture}")


def run_child(fixture: str, arm: str, trial: int, out: Path, seconds: float) -> None:
    from agent1.crawl.explorer import Explorer
    from agent1.graph.exporter import write_outputs
    from agent1.graph.schema import RunConfig
    out.mkdir(parents=True, exist_ok=True)
    server, url, state, truth = _start(fixture)
    inv = set(truth.inventory)
    deep = set(truth.deep_functional)
    tdistinct = set(truth.template_distinct_deep)
    semantic = set(truth.semantic_only_deep)
    families = dict(truth.families)
    try:
        cfg = dict(BASE, **ARMS[arm], max_seconds=seconds)
        config = RunConfig(start_url=url, output_dir=out, context_label=f"sem-{arm}",
                           environment_attestation=f"disposable:{fixture}-inproc-reset:{arm}", **cfg)
        t0 = time.monotonic()
        explorer = Explorer(config, ROOT)
        samples: list[dict] = []
        stop = threading.Event()

        def _sample() -> None:
            while not stop.is_set():
                try:
                    served = set(state.snapshot().get("functions", {}))
                    m = getattr(getattr(explorer, "artifact", None), "metrics", None)
                    ba = m.browser_actions if m is not None else 0
                    fam = {families[c] for c in (served & deep) if c in families}
                    samples.append({"t": round(time.monotonic() - t0, 2), "actions": ba,
                                    "cov": len(served & inv), "deep": len(served & deep), "fam": len(fam)})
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
        served = set(snap.get("functions", {}))
        total_families = len(set(families.values()))
        served_families = {families[c] for c in (served & deep) if c in families}
        # redundant exploration from DISTINCT page visits (restoration re-GETs do not inflate it):
        #  redundant_paths  = distinct page URLs visited that yielded no new capability (mundane-record waste)
        #  family_redundancy = distinct served caps beyond one per functional family (synonym over-exploration)
        distinct_paths = set(snap.get("log_paths", []))
        served_all_families = {families.get(c, c) for c in served}
        redundant_paths = max(0, len(distinct_paths) - len(served))
        family_redundancy = max(0, len(served) - len(served_all_families))
        redundant = redundant_paths + family_redundancy
        # false equivalence: deep caps still advertised-but-unexecuted (suppressed distinct functionality)
        run = json.loads((out / "run.json").read_text())
        adv_targets = {urlsplit((ad.get("control") or {}).get("target") or "").path
                       for ad in run.get("advertisements", [])}
        missed_deep = sorted(deep - served)
        m = artifact.metrics
        (out / "coverage_curve.json").write_text(json.dumps(
            {"fixture": fixture, "arm": arm, "trial": trial, "inventory_size": len(inv),
             "deep_inventory_size": len(deep), "total_families": total_families, "samples": samples},
            default=str))
        (out / "trial.json").write_text(json.dumps({
            "fixture": fixture, "arm": arm, "trial": trial, "status": "ok",
            "wall_seconds": round(time.monotonic() - t0, 2),
            "inventory_size": len(inv), "deep_size": len(deep), "tdistinct_size": len(tdistinct),
            "semantic_size": len(semantic), "total_families": total_families,
            "served_total": len(served & inv), "served_deep": len(served & deep),
            "served_tdistinct": len(served & tdistinct), "served_semantic": len(served & semantic),
            "served_families": len(served_families),
            "redundant_exploration": redundant,
            "redundant_paths": redundant_paths, "family_redundancy": family_redundancy,
            "distinct_paths": len(distinct_paths),
            "missed_deep": missed_deep,
            "root_reloads": getattr(m, "discovery_root_reloads", None),
            "restoration_actions": getattr(m, "restoration_actions", None),
            "replay_validated": getattr(m, "replay_success_numerator", None),
            "replay_denominator": getattr(m, "replay_success_denominator", None),
            "incorrect_state_merges": getattr(m, "incorrect_state_merges", 0),
            "unsafe_restorations_suppressed": getattr(m, "unsafe_restorations_suppressed", 0),
            "browser_actions": m.browser_actions, "advertised_unexecuted": m.advertised_unexecuted,
            "siblings_stashed": getattr(m, "conservative_siblings_stashed", 0),
            "siblings_readmitted": getattr(m, "conservative_siblings_readmitted", 0),
            "classes_expanded": getattr(m, "conservative_classes_expanded", 0),
            "equiv_probes_total": getattr(m, "equiv_probes_total", 0),
            "equiv_classes_homogeneous": getattr(m, "equiv_classes_homogeneous", 0),
            "equiv_classes_paused": getattr(m, "equiv_classes_paused", 0),
            "model_calls": getattr(m, "model_calls", 0),
            "model_input_tokens": getattr(m, "model_input_tokens", 0),
            "model_output_tokens": getattr(m, "model_output_tokens", 0),
            "monetary_cost_usd": getattr(m, "monetary_cost_usd", 0.0),
        }, default=str))
    except Exception as e:  # noqa: BLE001
        import traceback
        (out / "trial.json").write_text(json.dumps({"fixture": fixture, "arm": arm, "trial": trial,
            "status": "error", "error": f"{type(e).__name__}: {e}",
            "tb": traceback.format_exc().splitlines()[-8:]}))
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
    fam = ok[0]["total_families"]
    return {"n": len(ok), "inventory_size": inv, "deep_size": deep, "total_families": fam,
            "recall": _spread([r["served_total"] / max(1, inv) for r in ok]),
            "deep_recall": _spread([r["served_deep"] / max(1, deep) for r in ok]),
            "family_recall": _spread([r["served_families"] / max(1, fam) for r in ok]),
            "semantic_recall": _spread([r["served_semantic"] / max(1, ok[0]["semantic_size"]) for r in ok]),
            "redundant_exploration": _spread([r.get("redundant_exploration") for r in ok]),
            "root_reloads": _spread([r.get("root_reloads") for r in ok]),
            "actions": _spread([r.get("browser_actions") for r in ok]),
            "model_calls": _spread([r.get("model_calls", 0) for r in ok]),
            "cost_usd": _spread([r.get("monetary_cost_usd", 0.0) for r in ok]),
            "incorrect_state_merges": max(r.get("incorrect_state_merges", 0) for r in ok),
            "unsafe_restorations_suppressed": max(r.get("unsafe_restorations_suppressed", 0) for r in ok),
            # C4-ITERATE equivalence-exploration cost/yield: probes/class, novel deep caps per sibling probe
            "siblings_readmitted": _spread([r.get("siblings_readmitted", 0) for r in ok]),
            "equiv_probes_total": _spread([r.get("equiv_probes_total", 0) for r in ok]),
            "probes_per_class": _spread([r.get("equiv_probes_total", 0) / max(1, r.get("classes_expanded", 0) or 1)
                                         for r in ok]),
            "deep_per_probe": _spread([r.get("served_deep", 0) / max(1, r.get("equiv_probes_total", 0) or 1)
                                       for r in ok]),
            "classes_paused": _spread([r.get("equiv_classes_paused", 0) for r in ok]),
            "classes_homogeneous": _spread([r.get("equiv_classes_homogeneous", 0) for r in ok]),
            "missed_deep_intersection": sorted(set.intersection(*[set(r["missed_deep"]) for r in ok]))}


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
    ap.add_argument("--arms", default="A")
    ap.add_argument("--fixtures", default="twins,synonyms,homonyms,nested,vocab")
    ap.add_argument("--label", default="c4sem")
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
                cmd = [sys.executable, "-m", "evaluation.semantic_ab", "child", "--fixture", fx,
                       "--arm", arm, "--trial", str(trial), "--out", str(out), "--seconds", str(args.seconds)]
                # Hard wall at 4x the run budget: a child must self-stop at `seconds`; a longer wall means an
                # environmental stall (e.g. a Playwright call blocked under host load). Kill it and record an
                # error trial rather than letting one stall abort the whole sweep (collect() skips errors).
                wall = max(180.0, args.seconds * 4.0)
                try:
                    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=wall,
                                          env=dict(os.environ, PYTHONPATH=str(ROOT)))
                    tag = "ok" if proc.returncode == 0 else f"ERR {(proc.stderr.strip().splitlines() or ['?'])[-1][:160]}"
                except subprocess.TimeoutExpired:
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "trial.json").write_text(json.dumps({"fixture": fx, "arm": arm, "trial": trial,
                        "status": "error", "error": "wall_timeout"}))
                    tag = f"TIMEOUT>{wall:.0f}s (environmental stall)"
                print(f"{fx}/{arm} t{trial}: {tag}", flush=True)
            agg = collect(fx, arm, args.trials, args.label)
            results["fixtures"][fx][arm] = agg
            d = agg.get("deep_recall") or {}
            f = agg.get("family_recall") or {}
            print(f"  => {fx}/{arm}: deep={d.get('med')} family={f.get('med')} "
                  f"redundant={(agg.get('redundant_exploration') or {}).get('med')} "
                  f"merges={agg.get('incorrect_state_merges')} miss={agg.get('missed_deep_intersection')}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=1, default=str) + "\n")
    print("\nwrote", OUT)


if __name__ == "__main__":
    main()
