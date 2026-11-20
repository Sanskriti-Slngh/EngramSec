"""Phase-2 budget-accounting analyzer (read-only, behavior-neutral).

Answers "where does the exploration budget actually go?" from the SAME run artifacts a
coverage_ab run already dumps (no live instrumentation, no scheduling change). For each
fixture/arm, over trials, it attributes the action and wall-time budget to categories and
reports what remained unresolved at the deadline:

  ACTION SPLIT
    new_region / revisit        a transition whose RESULT route-template was first-seen vs already-seen
    new_family / dup_instance   result route-TEMPLATE first-seen (new operation family) vs a further
                                INSTANCE of an already-seen list template (redundant breadth)
    shallow / deep              source workflow-path depth <=1 vs >=2 (deep = behind >=2 hops)
    restoration / replay        metrics.restoration_actions, metrics.replay_browser_actions
    inference                   metrics.model_calls / monetary_cost_usd (0 on offline dev fixtures)

  TIME SPLIT (wall)             per-transition (ended_at-started_at) bucketed by the same category,
                                plus readiness / listener / restoration ms from metrics.

  AT DEADLINE                   exit reason, functional_unresolved, terminal-frontier item count, and
                                how many stranded items reach a route-template NEVER observed
                                (= deep surface reachable-earlier with the same budget).

  REACHABLE-EARLIER             actions spent on dup_instance+revisit breadth vs the restoration cost
                                of the cheapest stranded deep template -> a provable "could have been
                                reached earlier at the same total budget" count.

  .venv/bin/python -m evaluation.coverage_budget                       # label=matched, all arms
  .venv/bin/python -m evaluation.coverage_budget --label matched --arm baseline
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from evaluation.coverage_ab import ARMS, BASE_DIR

EXHAUSTED = {"frontier_exhausted", "no_frontier", "exploration_complete", "frontier_empty"}


def _template(path_or_url: str) -> str:
    """Collapse a path/url to a route-template: numeric / long-id segments -> {id}."""
    p = urlsplit(path_or_url).path or path_or_url
    segs = []
    for s in [s for s in p.split("/") if s]:
        segs.append("{id}" if (s.isdigit() or (len(s) >= 12 and any(c.isdigit() for c in s))) else s)
    return "/" + "/".join(segs)


def _dt(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def _target_of(action: Any) -> str:
    if isinstance(action, dict):
        return action.get("target") or action.get("frame_url") or ""
    return ""


def account_trial(run: dict) -> dict[str, Any]:
    """Attribute one trial's budget. Read-only; never mutates run."""
    m = run.get("metrics", {}) or {}
    transitions = run.get("transitions", []) or []

    # Result route-template first-seen ordering drives new_region / new_family.
    seen_templates: set[str] = set()
    seen_routes: set[str] = set()  # concrete result path (instance-level)
    act = Counter()      # action-attributed transition counts
    secs = defaultdict(float)
    dup_instance_actions = 0

    for t in transitions:
        status = t.get("status")
        if status not in {"observed", "replay_validated", "failed"}:
            continue
        # result identity
        result_obs = t.get("result_observation_id")
        # recover the result url from the matching observation
        # (fall back to the action target when absent)
        res_url = ""
        for o in run.get("observations", []):
            if o.get("id") == result_obs:
                res_url = o.get("url", "")
                break
        if not res_url:
            res_url = _target_of(t.get("action"))
        tmpl = _template(res_url)
        route = urlsplit(res_url).path or res_url
        depth = len(t.get("workflow_path") or [])

        dur = 0.0
        a, b = _dt(t.get("started_at")), _dt(t.get("ended_at"))
        if a is not None and b is not None and b >= a:
            dur = b - a

        new_family = tmpl not in seen_templates
        new_region = route not in seen_routes
        if new_family:
            act["new_family"] += 1
            secs["new_family"] += dur
        else:
            # a further instance of a template we've already sampled = redundant breadth
            if route not in seen_routes:
                act["dup_instance"] += 1
                secs["dup_instance"] += dur
                dup_instance_actions += 1
            else:
                act["revisit"] += 1
                secs["revisit"] += dur
        if new_region:
            act["new_region"] += 1
        else:
            act["revisit_region"] += 1
        act["deep" if depth >= 2 else "shallow"] += 1
        secs["deep" if depth >= 2 else "shallow"] += dur

        seen_templates.add(tmpl)
        seen_routes.add(route)

    # terminal frontier
    uf = m.get("unexecuted_frontier") or {}
    items = uf.get("items", []) if isinstance(uf, dict) else []
    # a stranded item whose target template was NEVER observed = deep surface reachable by reorder
    observed_templates = {_template(o.get("url", "")) for o in run.get("observations", [])}
    stranded_deep = [it for it in items
                     if _template(it.get("target_path", "")) not in observed_templates]

    return {
        "browser_actions": m.get("browser_actions", 0),
        "restoration_actions": m.get("restoration_actions", 0),
        "replay_browser_actions": m.get("replay_browser_actions", 0),
        "model_calls": m.get("model_calls", 0),
        "monetary_cost_usd": m.get("monetary_cost_usd", 0.0),
        "new_family": act["new_family"], "dup_instance": act["dup_instance"],
        "revisit": act["revisit"], "new_region": act["new_region"],
        "revisit_region": act["revisit_region"],
        "shallow": act["shallow"], "deep": act["deep"],
        "dup_instance_actions": dup_instance_actions,
        "secs": {k: round(v, 2) for k, v in secs.items()},
        "readiness_ms": (m.get("passive_readiness_wait_ms", 0) or 0)
                        + (m.get("interactive_readiness_wait_ms", 0) or 0),
        "listener_ms": m.get("listener_observation_ms", 0) or 0,
        "functional_unresolved": m.get("functional_unresolved", 0),
        "exit_reason": uf.get("discovery_exit_reason") if isinstance(uf, dict) else None,
        "frontier_items": len(items),
        "stranded_deep": len(stranded_deep),
        "stranded_deep_cheapest_steps": (min(
            (len((it.get("target_path") or "/").strip("/").split("/")) for it in stranded_deep),
            default=0)),
    }


def _med(rows: list[dict], key: str) -> float:
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return round(statistics.median(vals), 2) if vals else 0.0


def analyze(label: str, arms: list[str]) -> dict[str, Any]:
    root = BASE_DIR / label
    out: dict[str, Any] = {"label": label, "fixtures": {}}
    if not root.exists():
        out["error"] = f"no results at {root}"
        return out
    fixtures = sorted(p.name for p in root.iterdir() if p.is_dir())
    for fx in fixtures:
        out["fixtures"][fx] = {}
        for arm in arms:
            adir = root / fx / arm
            if not adir.exists():
                continue
            rows = []
            for trial_dir in sorted(adir.glob("trial_*")):
                rp = trial_dir / "run.json"
                tp = trial_dir / "trial.json"
                if not (rp.exists() and tp.exists()):
                    continue
                if json.loads(tp.read_text()).get("status") != "ok":
                    continue
                rows.append(account_trial(json.loads(rp.read_text())))
            if not rows:
                continue
            ba = _med(rows, "browser_actions")
            restor = _med(rows, "restoration_actions")
            replay = _med(rows, "replay_browser_actions")
            dup = _med(rows, "dup_instance")
            nf = _med(rows, "new_family")
            deep = _med(rows, "deep")
            shallow = _med(rows, "shallow")
            stranded = _med(rows, "stranded_deep")
            dup_actions = _med(rows, "dup_instance_actions")
            cheapest = _med(rows, "stranded_deep_cheapest_steps")
            # reachable-earlier: could the dup-instance breadth budget have paid for the
            # cheapest stranded deep template's restoration?
            reachable_earlier = bool(stranded > 0 and cheapest > 0 and dup_actions >= cheapest)
            out["fixtures"][fx][arm] = {
                "trials": len(rows),
                "browser_actions_med": ba,
                "restoration_actions_med": restor,
                "replay_actions_med": replay,
                "productive_med": round(ba - restor - replay, 2),
                "inference_calls_med": _med(rows, "model_calls"),
                "cost_usd_med": _med(rows, "monetary_cost_usd"),
                "new_family_med": nf, "dup_instance_med": dup, "revisit_med": _med(rows, "revisit"),
                "new_region_med": _med(rows, "new_region"),
                "shallow_med": shallow, "deep_med": deep,
                "deep_share": round(deep / max(1, deep + shallow), 3),
                "functional_unresolved_med": _med(rows, "functional_unresolved"),
                "frontier_items_med": _med(rows, "frontier_items"),
                "stranded_deep_med": stranded,
                "dup_instance_actions_med": dup_actions,
                "stranded_cheapest_steps_med": cheapest,
                "reachable_earlier_at_same_budget": reachable_earlier,
                "exit_reason": Counter(r["exit_reason"] for r in rows).most_common(1)[0][0],
            }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="matched")
    ap.add_argument("--arm", default=None, help="restrict to one arm")
    ap.add_argument("--json", action="store_true", help="dump JSON only")
    args = ap.parse_args()
    arms = [args.arm] if args.arm else list(ARMS)
    res = analyze(args.label, arms)
    if args.json:
        print(json.dumps(res, indent=1))
        return
    print("=" * 94)
    print(f"BUDGET ACCOUNTING  (label={args.label})   [read-only; medians over trials]")
    print("=" * 94)
    for fx, arms_d in res["fixtures"].items():
        print(f"\n### {fx}")
        for arm, d in arms_d.items():
            print(f"  [{arm}] exit={d['exit_reason']} actions={d['browser_actions_med']:.0f} "
                  f"(restore={d['restoration_actions_med']:.0f} replay={d['replay_actions_med']:.0f} "
                  f"productive={d['productive_med']:.0f} | inference_calls={d['inference_calls_med']:.0f})")
            print(f"      families: new={d['new_family_med']:.0f} dup_instance={d['dup_instance_med']:.0f} "
                  f"revisit={d['revisit_med']:.0f} | depth: shallow={d['shallow_med']:.0f} "
                  f"deep={d['deep_med']:.0f} (deep_share={d['deep_share']:.2f})")
            print(f"      at deadline: unresolved={d['functional_unresolved_med']:.0f} "
                  f"frontier={d['frontier_items_med']:.0f} stranded_deep={d['stranded_deep_med']:.0f} "
                  f"| reachable_earlier@same_budget={d['reachable_earlier_at_same_budget']} "
                  f"(dup_breadth={d['dup_instance_actions_med']:.0f} vs cheapest_deep={d['stranded_cheapest_steps_med']:.0f} steps)")
    outp = BASE_DIR / label_file(args.label)
    outp.write_text(json.dumps(res, indent=1))
    print(f"\nwrote {outp}")


def label_file(label: str) -> str:
    return f"coverage_budget_{label}.json"


if __name__ == "__main__":
    main()
