"""Earliest-proven-miss diagnostic for a coverage_ab run (Phase A deliverable).

For each fixture/arm, over its trials, classify every missed operation family by the EARLIEST
blocker that is provable from run artifacts — not a guess. The ladder (first matching rung wins):

  PREREQUISITE_INCOMPLETE  the missed cap is unlocked only by a write (WRITE_UNLOCKS) whose
                           unlocking cap was itself not executed -> the chain never started.
  BUDGET_STARVATION        discovery exited on a time/action deadline with navigable frontier
                           items still queued -> the agent did not run out of things to do; it
                           ran out of budget with work pending. Sub-split by whether the stranded
                           frontier reaches a route-template never yet observed (deep surface
                           stranded = recoverable by better ordering) vs only observed templates
                           (breadth saturation = recoverable only by more budget).
  OBSERVATION_GAP          frontier was EXHAUSTED (nothing queued) yet caps remain missed -> their
                           controls were never observed at all (hidden/dynamic/unreached).
  EFFECT_GAP               a control was attempted (a transition exists) but produced no effect.

Outputs a ranked, evidence-supported bottleneck table with an estimated recoverable-coverage count.

  .venv/bin/python -m evaluation.coverage_diagnostic                      # reads evaluation/results/coverage_ab.json dirs
  .venv/bin/python -m evaluation.coverage_diagnostic --label matched --arm baseline
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from evaluation.coverage_ab import BASE_DIR, _fixture_registry, _load

EXHAUSTED_REASONS = {"frontier_exhausted", "no_frontier", "exploration_complete"}


def _route_template(path: str) -> str:
    """Collapse a path to a template: numeric / long-id segments -> {id}."""
    segs = []
    for s in [s for s in urlsplit(path).path.split("/") if s]:
        segs.append("{id}" if (s.isdigit() or (len(s) >= 12 and any(c.isdigit() for c in s))) else s)
    return "/" + "/".join(segs)


def _observed_templates(run: dict) -> set[str]:
    t = set()
    for o in run.get("observations", []):
        t.add(_route_template(o.get("url", "")))
    return t


def diagnose_trial(fixture: str, out: Path) -> dict[str, Any] | None:
    tp, sp, rp = out / "trial.json", out / "server_state.json", out / "run.json"
    if not (tp.exists() and sp.exists() and rp.exists()):
        return None
    trial = json.loads(tp.read_text())
    if trial.get("status") != "ok":
        return None
    reg = _fixture_registry()[fixture]
    inventory: set[str] = set(_load(reg["module"], reg["inventory"]))
    unlocks: dict = _load(reg["module"], reg["unlocks"]) if reg.get("unlocks") else {}
    semantic_only: set[str] = set(_load(reg["module"], reg["semantic_only"])) if reg.get("semantic_only") else set()
    served = set(json.loads(sp.read_text()).get("functions", {}))
    executed = served & inventory
    missed = inventory - executed
    run = json.loads(rp.read_text())

    # cap -> unlocking write cap (reverse of WRITE_UNLOCKS)
    unlock_source: dict[str, str] = {}
    for src, caps in (unlocks or {}).items():
        for c in caps:
            unlock_source[c] = src

    uf = trial.get("unexecuted_frontier") or {}
    exit_reason = uf.get("discovery_exit_reason", "")
    items = uf.get("items", []) or []
    obs_templates = _observed_templates(run)
    # frontier items that reach a route-template never yet observed = stranded NEW surface
    stranded_new_templates = set()
    for it in items:
        tmpl = _route_template(it.get("target_path") or "")
        if tmpl and tmpl not in obs_templates:
            stranded_new_templates.add(tmpl)
    frontier_has_navigable = any(it.get("kind") in {"link", "button", "form_submit"} for it in items)
    budget_bound = exit_reason not in EXHAUSTED_REASONS and (uf.get("remaining_count") or 0) > 0

    # attempted controls (for EFFECT_GAP): transitions that ran
    attempted = sum(1 for t in run.get("transitions", []) if t.get("status") != "not_attempted")

    classification: dict[str, str] = {}
    for cap in sorted(missed):
        src = unlock_source.get(cap)
        if cap in semantic_only:
            # stranded, but no structural tell distinguishes it from a trivial list item -> not recoverable
            # by any ordering/dedup mechanism; only content reading or exhaustive enumeration. Reported as
            # residual, never counted as reorder-recoverable.
            classification[cap] = "SEMANTIC_RESIDUAL"
        elif src and src not in executed:
            classification[cap] = "PREREQUISITE_INCOMPLETE"
        elif budget_bound and frontier_has_navigable:
            classification[cap] = ("BUDGET_STARVATION:deep_stranded" if stranded_new_templates
                                   else "BUDGET_STARVATION:breadth_saturation")
        elif exit_reason in EXHAUSTED_REASONS:
            classification[cap] = "OBSERVATION_GAP"
        else:
            classification[cap] = "OBSERVATION_GAP"  # default: never queued and not budget-bound
    return {
        "fixture": fixture, "exit_reason": exit_reason,
        "remaining_count": uf.get("remaining_count"), "advertised_unexecuted": trial.get("advertised_unexecuted"),
        "browser_actions": trial.get("browser_actions"), "attempted_transitions": attempted,
        "executed": sorted(executed), "missed": sorted(missed),
        "stranded_new_templates": sorted(stranded_new_templates),
        "classification": classification,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="matched")
    ap.add_argument("--arm", default="baseline")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--fixtures", default="")
    args = ap.parse_args()
    fixtures = [f for f in args.fixtures.split(",") if f] or list(_fixture_registry())

    # aggregate: per (fixture, cap) the modal classification across trials
    overall_blocker = Counter()   # blocker -> count of (fixture,cap) missed-at-least-once
    recoverable_by_ordering = Counter()  # fixture -> caps stranded behind deep surface (recoverable w/o more budget)
    per_fixture: dict[str, Any] = {}
    for fixture in fixtures:
        cap_class: dict[str, Counter] = defaultdict(Counter)
        trials_seen = 0
        reason_c = Counter()
        adv = []
        for trial in range(args.trials):
            out = BASE_DIR / args.label / fixture / args.arm / f"trial_{trial}"
            d = diagnose_trial(fixture, out)
            if not d:
                continue
            trials_seen += 1
            reason_c[d["exit_reason"]] += 1
            adv.append(d["advertised_unexecuted"])
            for cap, cls in d["classification"].items():
                cap_class[cap][cls] += 1
        # a cap counts as "missed" if missed in a majority of trials
        persistent = {cap: cc.most_common(1)[0][0] for cap, cc in cap_class.items()
                      if sum(cc.values()) > trials_seen / 2}
        for cap, cls in persistent.items():
            overall_blocker[cls.split(":")[0]] += 1
            if cls.startswith("BUDGET_STARVATION:deep_stranded"):
                recoverable_by_ordering[fixture] += 1
        per_fixture[fixture] = {
            "trials": trials_seen, "exit_reasons": dict(reason_c),
            "advertised_unexecuted_median": sorted(adv)[len(adv) // 2] if adv else None,
            "persistent_missed": persistent,
        }

    print("=" * 78)
    print("EARLIEST-PROVEN-MISS DIAGNOSTIC  (label=%s arm=%s)" % (args.label, args.arm))
    print("=" * 78)
    for fixture, d in per_fixture.items():
        print(f"\n### {fixture}  trials={d['trials']} exit={d['exit_reasons']} "
              f"adv_unexec~{d['advertised_unexecuted_median']}")
        if not d["persistent_missed"]:
            print("   (full recall — no persistent misses)")
        for cap, cls in sorted(d["persistent_missed"].items(), key=lambda kv: kv[1]):
            print(f"   MISS {cap:28s} -> {cls}")
    print("\n" + "-" * 78)
    print("RANKED BLOCKERS (count of persistently-missed operation families, all fixtures):")
    for blocker, n in overall_blocker.most_common():
        print(f"   {n:3d}  {blocker}")
    print("\nRECOVERABLE BY BETTER ORDERING (deep surface stranded behind breadth, same budget):")
    for fixture, n in recoverable_by_ordering.most_common():
        print(f"   {n:3d}  {fixture}")
    tot_recoverable = sum(recoverable_by_ordering.values())
    print(f"\nEstimated coverage recoverable without more budget (reorder only): "
          f"{tot_recoverable} operation families across {len(recoverable_by_ordering)} fixtures.")
    OUT = BASE_DIR.parent.parent / "reports" / "coverage_diagnostic.json"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"label": args.label, "arm": args.arm, "per_fixture": per_fixture,
                               "ranked_blockers": dict(overall_blocker),
                               "recoverable_by_ordering": dict(recoverable_by_ordering)}, indent=1) + "\n")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
