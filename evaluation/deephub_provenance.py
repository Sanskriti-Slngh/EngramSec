"""Phase-3 (Cycle-3): deep-hub failure provenance for breadth_starved_lab.

For every DEEP functional capability the run missed, reconstruct the EARLIEST PROVEN BLOCKING STEP from
the run artifacts and classify it into one of the spec's 7 categories. breadth_starved_lab is GET-only,
plainly-linked, no auth/writes/JS/restoration gating (by construction), so categories 3/5/6/7 are
STRUCTURALLY impossible here and any such classification would signal an instrument bug. The live question
is 1 (never observed) vs 2 (observed, never selected) vs 4 (lacked the correct multi-step sequence).

Evidence used (read-only, from run.json + server_state.json):
  served     = server-side executed ledger (capability -> hit)  -> what was MISSED
  executed   = set of transition action.targets (URLs actually popped+run)
  advertised = {target -> [labels]} from `advertisements` (record_unexecuted_frontier): controls that were
               OBSERVED (link parsed, enqueued) but never selected. This is the Category-2 witness.

Classification per missed deep cap (walk the ancestor chain to the earliest blocking edge A->B, A reached):
  - B was executed but cap still missed   -> ANOMALY (instrument/analysis bug)
  - B in advertised                       -> CATEGORY 2 (observed, never selected)   [earliest = A->B]
      * if B carries a distinguishing LABEL the ranker ignored (e.g. "Release" vs "Note" on /updates),
        we additionally tag semantic_signal=True -- a tell a semantic ranker could exploit.
  - B not advertised and A executed        -> CATEGORY 1 (never observed despite parent visit: parse/enqueue gap)
  - earliest unreached ancestor is deep    -> CATEGORY 4 only if the chain needs >=2 UNreached hops where an
      intermediate is itself only reachable after visiting a NON-ancestor (a genuine sequence). In this
      fixture no cap needs that, so Cat-4 should be ~0 -- its absence is itself the finding.

  .venv/bin/python -m evaluation.deephub_provenance --label c2final --arm baseline
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from development_apps.breadth_starved_lab import (
    ALWAYS_REACHABLE, DEEP_FUNCTIONAL, OPS, REPORTS, SETTINGS, RELEASE_IDS, SEMANTIC_ONLY_DEEP,
    TEMPLATE_DISTINCT_DEEP,
)

BASE_DIR = Path(__file__).resolve().parents[1] / "agent1" / "experiments" / "coverage_ab"


def _cap_to_path() -> dict[str, str]:
    """Deterministic capability-id -> URL path, from the fixture topology."""
    m: dict[str, str] = {}
    for t, views in REPORTS.items():
        m[f"reports_{t}"] = f"/reports/{t}"
        for v in views:
            m[f"reports_{t}_{v}"] = f"/reports/{t}/{v}"
    for a, subs in SETTINGS.items():
        m[f"settings_{a}"] = f"/settings/{a}"
        for s in subs:
            m[f"settings_{a}_{s}"] = f"/settings/{a}/{s}"
    for o, subs in OPS.items():
        m[f"ops_{o}"] = f"/ops/{o}"
        for s in subs:
            m[f"ops_{o}_{s}"] = f"/ops/{o}/{s}"
    for i in RELEASE_IDS:
        m[f"release_{i}_changelog"] = f"/updates/{i}/changelog"
    return m


def _parent(path: str) -> str | None:
    """Earliest-blocking-step parent edge. For a changelog the parent is the release ITEM page (that is the
    only page carrying the changelog link); for a hub child it is the hub index / type page."""
    parts = [p for p in path.split("/") if p]
    if path.endswith("/changelog"):            # /updates/<id>/changelog -> /updates/<id>
        return "/" + "/".join(parts[:-1])
    if len(parts) >= 2:
        return "/" + "/".join(parts[:-1])      # drop the last segment
    return "/"


def analyze_run(run_dir: Path) -> dict:
    run = json.loads((run_dir / "run.json").read_text())
    snap = json.loads((run_dir / "server_state.json").read_text())
    served = set(snap.get("functions", {}))
    cap_path = _cap_to_path()

    # executed targets (popped + run) and advertised-but-unexecuted controls (observed, not selected)
    executed_paths: set[str] = set()
    for tr in run.get("transitions", []):
        tgt = (tr.get("action") or {}).get("target")
        if tgt:
            executed_paths.add(urlsplit(tgt).path or "/")
    advertised: dict[str, list[str]] = {}
    for ad in run.get("advertisements", []):
        c = ad.get("control", {})
        tgt = c.get("target")
        if tgt:
            advertised.setdefault(urlsplit(tgt).path or "/", []).append(c.get("label", ""))

    # Category-5 witness: a transition that TARGETED the cap's URL but FAILED on restoration/return-path
    # reconstruction (the page was selected, but state restoration could not land the GET -> cap not served).
    restoration_failed: dict[str, str] = {}
    for tr in run.get("transitions", []):
        tgt = (tr.get("action") or {}).get("target")
        if not tgt:
            continue
        p = urlsplit(tgt).path or "/"
        err = tr.get("error") or ""
        if tr.get("status") == "failed" and ("return-path" in err or "restorat" in err.lower()):
            restoration_failed[p] = err

    missed = sorted((DEEP_FUNCTIONAL) - served)
    rows = []
    for cap in missed:
        path = cap_path[cap]
        if path in restoration_failed:   # CATEGORY 5: reached/selected but restoration failed to land it
            rows.append({"cap": cap, "path": path, "category": "5_restoration_failed",
                         "earliest_block": f"selected {path} -> restoration failed",
                         "blocking_advertised": True, "blocking_labels": [],
                         "evidence": restoration_failed[path][:80], "semantic_signal": False,
                         "kind": "semantic" if cap in SEMANTIC_ONLY_DEEP else "template_distinct"})
            continue
        # walk down to the earliest blocking edge A->B: deepest ancestor A that WAS executed, B its child toward cap
        chain = []
        parts = [p for p in path.split("/") if p]
        for i in range(1, len(parts) + 1):
            chain.append("/" + "/".join(parts[:i]))
        # ancestors from root to cap; find first node not executed
        blocking_b = None
        reached_a = "/"
        for node in chain:
            if node in executed_paths:
                reached_a = node
                continue
            blocking_b = node
            break
        if blocking_b is None:
            rows.append({"cap": cap, "path": path, "category": "ANOMALY_executed_but_missed",
                         "earliest_block": f"{reached_a}->(all executed)", "semantic_signal": False})
            continue
        labels = advertised.get(blocking_b, [])
        is_release_item = blocking_b.startswith("/updates/") and blocking_b.count("/") == 2
        semantic = any("release" in (l or "").lower() for l in labels) or (
            is_release_item and any("release" in (l or "").lower() for l in advertised.get(blocking_b, [])))
        if blocking_b in advertised:
            cat = "2_observed_never_selected"
        elif reached_a in executed_paths and _parent(blocking_b) == reached_a:
            cat = "1_never_observed_parse_gap"
        else:
            cat = "1_never_observed"
        rows.append({"cap": cap, "path": path, "category": cat,
                     "earliest_block": f"{reached_a} -> {blocking_b}",
                     "blocking_advertised": blocking_b in advertised,
                     "blocking_labels": sorted(set(l for l in labels if l))[:3],
                     "semantic_signal": bool(semantic),
                     "kind": "semantic" if cap in SEMANTIC_ONLY_DEEP else "template_distinct"})
    return {"run_dir": str(run_dir), "deep_total": len(DEEP_FUNCTIONAL), "deep_served": len(served & DEEP_FUNCTIONAL),
            "deep_missed": len(missed), "rows": rows}


def analyze(label: str, arm: str) -> dict:
    root = BASE_DIR / label / "breadth_starved_lab" / arm
    trials = sorted(root.glob("trial_*"))
    if not trials:
        return {"error": f"no trials at {root}"}
    from collections import Counter
    cat_freq: Counter = Counter()
    kind_cat: Counter = Counter()
    semantic_caps: Counter = Counter()
    per_trial = []
    example_rows = {}
    for td in trials:
        if not (td / "run.json").exists():
            continue
        r = analyze_run(td)
        per_trial.append({"trial": td.name, "deep_missed": r["deep_missed"],
                          "cats": dict(Counter(x["category"] for x in r["rows"]))})
        for x in r["rows"]:
            cat_freq[x["category"]] += 1
            kind_cat[(x.get("kind", "?"), x["category"])] += 1
            if x.get("semantic_signal"):
                semantic_caps[x["cap"]] += 1
            example_rows.setdefault(x["category"], x)
    n = len(per_trial)
    return {"label": label, "arm": arm, "n_trials": n,
            "category_counts_total": dict(cat_freq),
            "category_per_trial_avg": {k: round(v / max(1, n), 2) for k, v in cat_freq.items()},
            "by_kind": {f"{k[0]}::{k[1]}": v for k, v in sorted(kind_cat.items())},
            "semantic_signal_caps": dict(semantic_caps),
            "per_trial": per_trial, "examples": example_rows}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="c2final")
    ap.add_argument("--arm", default="baseline")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = analyze(args.label, args.arm)
    if args.json:
        print(json.dumps(res, indent=1))
        return
    print("=" * 84)
    print(f"DEEP-HUB PROVENANCE  breadth_starved_lab  label={args.label} arm={args.arm}  "
          f"(deep inventory={len(DEEP_FUNCTIONAL)}: {len(TEMPLATE_DISTINCT_DEEP)} template-distinct + "
          f"{len(SEMANTIC_ONLY_DEEP)} semantic)")
    print("=" * 84)
    print(f"trials={res['n_trials']}")
    print("\nearliest-blocking-step category (avg per trial):")
    for k, v in sorted(res["category_per_trial_avg"].items()):
        print(f"  {k:34s} {v}")
    print("\nby capability kind:")
    for k, v in res["by_kind"].items():
        print(f"  {k:52s} {v}")
    print("\nsemantic-signal caps (a 'Release' label the deterministic ranker ignored):")
    print(f"  {sorted(res['semantic_signal_caps'])}")
    print("\nexample evidence rows:")
    for cat, x in res["examples"].items():
        print(f"  [{cat}] {x['cap']}: earliest_block={x['earliest_block']} "
              f"advertised={x.get('blocking_advertised')} labels={x.get('blocking_labels')} "
              f"semantic={x.get('semantic_signal')}")
    outp = BASE_DIR / f"deephub_provenance_{args.label}_{args.arm}.json"
    outp.write_text(json.dumps(res, indent=1))
    print(f"\nwrote {outp}")


if __name__ == "__main__":
    main()
