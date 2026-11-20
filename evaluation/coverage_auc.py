"""Phase-4 #5: area under the coverage-versus-actions (and versus-time) curve.

Reads the per-trial coverage_curve.json written by coverage_ab.run_child (the live sampler) and
integrates the coverage fraction over a COMMON budget so arms are compared at equal spend, not at
each arm's own endpoint. For each fixture/arm (median over trials):

  AUC_actions   mean normalized coverage over [0, A] browser-actions, A = the smallest final action
                count across the fixture's arms (compare all arms over the same action budget).
  AUC_time      mean normalized coverage over [0, T] seconds, T = the smallest run length.
  final_cov     coverage fraction at the deadline (the curve endpoint).

A higher AUC at equal budget = coverage reached FASTER (the restoration-cost claim). Reported for the
full inventory and for the deep (non-always-reachable) subset.

  .venv/bin/python -m evaluation.coverage_auc --label c2deep
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from evaluation.coverage_ab import ARMS, BASE_DIR


def _step_auc(samples: list[dict], xkey: str, ykey: str, denom: int, x_cap: float) -> float:
    """Trapezoidal area under a monotone step curve y(x) over [0, x_cap], normalized to [0,1] by
    (x_cap * denom). Coverage is a step function (rises when a cap is first served); we hold the last
    value between samples. Samples beyond x_cap are clipped; the last value is extended to x_cap."""
    if denom <= 0 or x_cap <= 0:
        return 0.0
    pts = sorted(((float(s[xkey]), float(s[ykey])) for s in samples), key=lambda p: p[0])
    if not pts:
        return 0.0
    area = 0.0
    prev_x, prev_y = 0.0, 0.0
    for x, y in pts:
        x = min(x, x_cap)
        if x <= prev_x:
            prev_y = max(prev_y, y)
            continue
        area += prev_y * (x - prev_x)   # hold previous (step) value across the gap
        prev_x, prev_y = x, max(prev_y, y)
        if prev_x >= x_cap:
            break
    if prev_x < x_cap:
        area += prev_y * (x_cap - prev_x)
    return round(area / (x_cap * denom), 4)


def _med(xs: list[float]) -> float:
    return round(statistics.median(xs), 4) if xs else 0.0


def analyze(label: str, arms: list[str]) -> dict[str, Any]:
    root = BASE_DIR / label
    out: dict[str, Any] = {"label": label, "fixtures": {}}
    if not root.exists():
        out["error"] = f"no results at {root}"
        return out
    for fx_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        fx = fx_dir.name
        # load all curves for this fixture
        curves: dict[str, list[dict]] = {}
        for arm in arms:
            adir = fx_dir / arm
            if not adir.exists():
                continue
            rows = []
            for td in sorted(adir.glob("trial_*")):
                cp = td / "coverage_curve.json"
                if cp.exists():
                    c = json.loads(cp.read_text())
                    if c.get("samples"):
                        rows.append(c)
            if rows:
                curves[arm] = rows
        if not curves:
            continue
        # common budgets = smallest final action / time across arms (median per arm, then min)
        def final(c: dict, key: str) -> float:
            return max((float(s[key]) for s in c["samples"]), default=0.0)
        a_cap = min(_med([final(c, "actions") for c in rows]) for rows in curves.values())
        t_cap = min(_med([final(c, "t") for c in rows]) for rows in curves.values())
        out["fixtures"][fx] = {"action_budget": a_cap, "time_budget": round(t_cap, 1), "arms": {}}
        for arm, rows in curves.items():
            inv = rows[0]["inventory_size"]
            dinv = rows[0]["deep_inventory_size"]
            auc_a = [_step_auc(c["samples"], "actions", "cov", inv, a_cap) for c in rows]
            auc_t = [_step_auc(c["samples"], "t", "cov", inv, t_cap) for c in rows]
            auc_ad = [_step_auc(c["samples"], "actions", "deep", dinv, a_cap) for c in rows]
            fin = [max((s["cov"] for s in c["samples"]), default=0) / max(1, inv) for c in rows]
            out["fixtures"][fx]["arms"][arm] = {
                "trials": len(rows),
                "auc_actions": _med(auc_a), "auc_time": _med(auc_t),
                "auc_actions_deep": _med(auc_ad), "final_cov": _med(fin),
            }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="c2deep")
    ap.add_argument("--arm", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    arms = [args.arm] if args.arm else list(ARMS)
    res = analyze(args.label, arms)
    if args.json:
        print(json.dumps(res, indent=1))
        return
    print("=" * 90)
    print(f"COVERAGE AUC-over-actions/-time  (label={args.label})   [median over trials, equal budget]")
    print("=" * 90)
    for fx, d in res.get("fixtures", {}).items():
        print(f"\n### {fx}   [action_budget={d['action_budget']:.0f}  time_budget={d['time_budget']:.0f}s]")
        base = d["arms"].get("baseline", {})
        for arm, a in d["arms"].items():
            da = ""
            if base and arm != "baseline":
                da = f"  (Δauc_a={a['auc_actions']-base['auc_actions']:+.3f}, Δfinal={a['final_cov']-base['final_cov']:+.3f})"
            print(f"  {arm:24s} auc_actions={a['auc_actions']:.3f} auc_time={a['auc_time']:.3f} "
                  f"auc_deep={a['auc_actions_deep']:.3f} final={a['final_cov']:.3f}{da}")
    outp = BASE_DIR / f"coverage_auc_{args.label}.json"
    outp.write_text(json.dumps(res, indent=1))
    print(f"\nwrote {outp}")


if __name__ == "__main__":
    main()
