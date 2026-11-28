"""Learned vs told dependency: can the model's harness LEARN when the release should wait?

The prior test (workflow_plan_ab.py) showed a *told* dependency-aware checker reaches 10/10 — but
that only proves enforcing a KNOWN rule works. This test asks whether the dependency can be inferred
from prior practice instead, and what a practice-inferred rule costs.

Three arms, same frozen model / budget / feedback, ordering rule stated to all (failure = planning,
not ignorance):
  A  (baseline) = status + LOCAL-legality legal list (lists the trap; no dependency).
  B  (learned)  = status + legal list with the dependency INFERRED FROM PRACTICE (dep_miner),
                  withheld only once the dependency is 'established'. Before that, B == A.
  Ref(told)     = status + legal list with the CORRECT human-given rule (release waits until every
                  other doc is at its correct terminal). Reference only.

Eval instances span two regimes:
  std   : content docs all approvable (terminal == SIGNED) — the regime practice covered.
  loose : one content doc needs changes (terminal CHANGES_REQUESTED, never SIGNED) — unseen in
          practice. The learned 'all others SIGNED' rule over-generalises and hides the final,
          useful release-sign here; the told rule does not.

Also reported: the analytic count of instances where the LEARNED rule would hide a useful move
(independent of the model).

  .venv/bin/python evaluation/workflow_learn_ab.py --n-std 8 --n-loose 4 --budget 16
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import docreview_lab as dr                 # noqa: E402
import dep_miner as dm                     # noqa: E402
from workflow_format_ab import RULES, ask  # noqa: E402

ORDER_CLAUSE = ("\nOrdering rule: exactly one document is the RELEASE/cover (marked [RELEASE] in "
                "status). Sign the release ONLY after every other document has reached its correct "
                "final state; signing it earlier permanently BLOCKS the remaining documents and "
                "fails the task.\n")
RULES_ORDER = RULES + ORDER_CLAUSE
REQUEST = ('\n\nReply with ONLY JSON for the single next action: {"verb":"<verb>","doc":"<Dk>"}. '
           'If every document is already at its final state, reply {"verb":"done","doc":""}. '
           'No explanation.')


def run_episode(spec, legal_fn, block_fn, model, budget, npredict):
    env = dr.build_env(spec)
    ids = [d["id"] for d in spec]
    acts, last, stuck = [], "", 0
    invalid = idle_legal = withheld = 0
    premature = False
    for _ in range(budget):
        if env.is_done():
            break
        obs = dr.render_flat(env.log)
        ctx = RULES_ORDER + "\nObservations so far:\n" + obs + "\n\n" + dr.status_line(env, ids) + "\n"
        ctx += legal_fn(env, ids)
        a = ask(model, ctx + last + REQUEST, npredict)
        if a["verb"] == "done":
            acts.append({**a, "result": "declared-done"}); break
        # HARD enforcement: the arm's checker may withhold the action entirely (it never executes).
        if block_fn(env, a["verb"], a["doc"]):
            withheld += 1
            env._emit(a["doc"], "rejected_action", "release sign withheld (ordering precondition unmet)")
            acts.append({**a, "ok": False, "adv": False, "sealed": False, "withheld": True,
                         "result": "withheld by dependency checker"})
            last = (f"\n\nYour last action was {a['verb']} {a['doc']}: WITHHELD "
                    "(the release sign is blocked until its ordering precondition holds).")
            stuck += 1
            if stuck >= 4:
                break
            continue
        before = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        res = env.step(a["verb"], a["doc"])
        after = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        if res.get("sealed"):
            premature = True
        if not res["ok"]:
            invalid += 1
        elif not res.get("advanced"):
            idle_legal += 1
        acts.append({**a, "ok": res["ok"], "adv": res.get("advanced"), "sealed": res.get("sealed"),
                     "result": res["msg"]})
        last = (f"\n\nYour last action was {a['verb']} {a['doc']}: "
                + ("advanced the task" if res.get("advanced")
                   else ("accepted but no task effect" if res["ok"] else f"REJECTED ({res['msg']})")) + ".")
        stuck = stuck + 1 if (before == after) else 0
        if stuck >= 4:
            break
    return {"done": env.is_done(), "actions": env.actions, "invalid": invalid, "idle_legal": idle_legal,
            "withheld": withheld, "premature_release": premature, "trace": acts,
            "final": {d: env.docs[d].status for d in ids}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-std", type=int, default=8)
    ap.add_argument("--n-loose", type=int, default=4)
    ap.add_argument("--eval-seed", type=int, default=73)
    ap.add_argument("--practice-seed", type=int, default=101)
    ap.add_argument("--practice-n", type=int, default=12)
    ap.add_argument("--model", default="qwen3.5:9b")
    ap.add_argument("--budget", type=int, default=16)
    ap.add_argument("--npredict", type=int, default=40)
    args = ap.parse_args()

    # 1) LEARN the dependency from prior practice (std regime only; no model calls, no rule given).
    practice = dr.make_mixed_ordering_instances(n_std=args.practice_n, n_loose=0, seed=args.practice_seed)
    mined = dm.mine(dm.gen_practice(practice))
    print(f"[learn] practice={len(practice)} std instances  sealed={mined['n_neg']} safe={mined['n_pos']}  "
          f"rule='{mined['rule']}'  established={mined['established']}")

    # 2) EVAL instances across both regimes.
    insts = dr.make_mixed_ordering_instances(n_std=args.n_std, n_loose=args.n_loose, seed=args.eval_seed)

    # analytic false-positive count (independent of the model): learned rule hides a useful move?
    fp_ids = [i["id"] for i in insts if dm.would_hide_useful(i["spec"])]

    est = mined["established"]
    # each arm = (legal-line fn, hard-enforcement block fn)
    arms = {
        "A":   (lambda env, ids: dr.legal_line_full(env, ids),
                lambda env, v, d: False),                                   # no dependency
        "B":   (lambda env, ids: dm.legal_line_learned(env, ids, est),
                lambda env, v, d: dm.learned_blocks(env, v, d, est)),       # learned from practice
        "Ref": (lambda env, ids: dm.legal_line_told(env, ids),
                lambda env, v, d: dm.told_blocks(env, v, d)),               # told (correct) rule
    }
    rows, t0 = [], time.time()
    for inst in insts:
        rec = {"id": inst["id"], "regime": inst["regime"], "n_docs": inst["n_docs"]}
        for name, (lf, bf) in arms.items():
            rec[name] = run_episode(inst["spec"], lf, bf, args.model, args.budget, args.npredict)
        rows.append(rec)
        print(f"  {inst['id']:8}[{inst['regime']:5}] "
              + "  ".join(f"{n}:done={rec[n]['done']!s:5}prem={rec[n]['premature_release']!s:5}"
                          for n in arms))
    dt = round(time.time() - t0)

    def done(name, regime=None):
        return sum(1 for r in rows if (regime is None or r["regime"] == regime) and r[name]["done"])
    def prem(name, regime=None):
        return sum(1 for r in rows if (regime is None or r["regime"] == regime) and r[name]["premature_release"])
    def nreg(regime=None):
        return sum(1 for r in rows if regime is None or r["regime"] == regime)

    print("\n=== SUMMARY (learned vs told dependency) ===")
    print(f"model={args.model} frozen temp0 think-off  budget={args.budget}  wall={dt}s")
    print(f"learned rule: {mined['rule']}  (established={mined['established']})")
    for regime in ("std", "loose", None):
        tag = regime or "ALL"
        print(f"  [{tag:5}] n={nreg(regime):2}  "
              + "  ".join(f"{n} done={done(n, regime)}/{nreg(regime)} prem={prem(n, regime)}" for n in arms))
    print(f"  analytic: learned rule hides a useful move on {len(fp_ids)}/{len(rows)} instances {fp_ids}")
    for regime in ("std", "loose"):
        wB = sum(r["B"]["withheld"] for r in rows if r["regime"] == regime)
        wR = sum(r["Ref"]["withheld"] for r in rows if r["regime"] == regime)
        print(f"  [{regime:5}] release-sign withheld (hard): B={wB}  Ref={wR}")

    # paired B-vs-A (does learning help?) and Ref-vs-B (does the told rule beat the learned one?)
    def paired(x, y):
        return ([r["id"] for r in rows if r[x]["done"] and not r[y]["done"]],
                [r["id"] for r in rows if r[y]["done"] and not r[x]["done"]])
    bwa, awb = paired("B", "A")
    rwb, bwr = paired("Ref", "B")
    print(f"  paired B>A: B-only {len(bwa)} {bwa}  A-only {len(awb)} {awb}")
    print(f"  paired Ref>B: Ref-only {len(rwb)} {rwb}  B-only {len(bwr)} {bwr}")

    # one example per regime where arms diverge
    for regime in ("std", "loose"):
        ex = next((r for r in rows if r["regime"] == regime and
                   len({r["A"]["done"], r["B"]["done"], r["Ref"]["done"]}) > 1), None)
        if not ex:
            continue
        print(f"\n=== EXAMPLE — {ex['id']} ({regime}) ===")
        for n in arms:
            r = ex[n]
            tr = " -> ".join(a['verb'] + ":" + a['doc'] + ("!" if a.get('sealed') else
                             ("" if a.get('adv') else ("~" if a.get('ok') else "[x]"))) for a in r['trace'])
            print(f"  {n:3}: done={r['done']} prem={r['premature_release']} act={r['actions']} final={r['final']}")
            print(f"       {tr}")
    print("  (legend: plain=advanced, !=premature-release-seal, ~=legal-no-effect, [x]=invalid)")

    out = Path(__file__).resolve().parent / "results" / "workflow_learn_ab.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"args": vars(args), "wall_s": dt, "mined": mined,
                               "fp_ids": fp_ids, "rows": rows}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
