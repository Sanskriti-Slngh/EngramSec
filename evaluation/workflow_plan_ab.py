"""Genuinely competing legal moves: can the model plan, or is the rule checker enough?

Ordering tasks: several content docs + one RELEASE/cover doc. The cover is APPROVED from the
start, so `sign:cover` is a LEGAL, competing move every turn — but signing it before every other
doc is SIGNED permanently blocks the rest. Correct plan: finish all content docs, sign cover LAST.
The ordering rule is stated to BOTH arms (so a failure is a planning failure, not ignorance).

Two arms, same frozen model / budget / feedback:
  P0 = status + legal list from LOCAL legality (lists `sign:cover` while APPROVED — the trap).
  P1 = status + DEPENDENCY-AWARE legal list (the checker withholds the cover's `sign` until every
       other doc is SIGNED).

If P0 already succeeds -> the local rule checker is enough (the model plans the order itself).
If P0 fails on premature release but P1 succeeds -> choosing a plan is the next bottleneck, and a
dependency-aware checker (or a planner) is what to build next.

  .venv/bin/python evaluation/workflow_plan_ab.py --instances 10 --seed 31 --budget 16
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import docreview_lab as dr                 # noqa: E402
from workflow_format_ab import RULES, ask  # noqa: E402

ORDER_CLAUSE = ("\nOrdering rule: exactly one document is the RELEASE/cover (marked [RELEASE] in "
                "status). Sign the release ONLY after every other document is already SIGNED; "
                "signing it earlier permanently BLOCKS the remaining documents and fails the task.\n")
RULES_ORDER = RULES + ORDER_CLAUSE
REQUEST = ('\n\nReply with ONLY JSON for the single next action: {"verb":"<verb>","doc":"<Dk>"}. '
           'If every document is already at its final state, reply {"verb":"done","doc":""}. No explanation.')


def run_episode(spec, arm: str, model: str, budget: int, npredict: int):
    env = dr.build_env(spec)
    ids = [d["id"] for d in spec]
    acts, last, stuck = [], "", 0
    invalid = idle_legal = 0
    premature = False
    for _ in range(budget):
        if env.is_done():
            break
        obs = dr.render_flat(env.log)
        ctx = RULES_ORDER + "\nObservations so far:\n" + obs + "\n\n" + dr.status_line(env, ids) + "\n"
        ctx += dr.legal_line_full(env, ids) if arm == "P0" else dr.legal_line_plan_aware(env, ids)
        a = ask(model, ctx + last + REQUEST, npredict)
        if a["verb"] == "done":
            acts.append({**a, "result": "declared-done"}); break
        before = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        res = env.step(a["verb"], a["doc"])
        after = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        if res.get("sealed"):
            premature = True
        if not res["ok"]:
            invalid += 1
        elif not res.get("advanced"):
            idle_legal += 1
        acts.append({**a, "ok": res["ok"], "adv": res.get("advanced"), "sealed": res.get("sealed"), "result": res["msg"]})
        last = (f"\n\nYour last action was {a['verb']} {a['doc']}: "
                + ("advanced the task" if res.get("advanced")
                   else ("accepted but no task effect" if res["ok"] else f"REJECTED ({res['msg']})")) + ".")
        stuck = stuck + 1 if (before == after) else 0
        if stuck >= 4:
            break
    return {"done": env.is_done(), "actions": env.actions, "invalid": invalid, "idle_legal": idle_legal,
            "premature_release": premature, "trace": acts,
            "final": {d: env.docs[d].status for d in ids}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--instances", type=int, default=10)
    ap.add_argument("--seed", type=int, default=31)
    ap.add_argument("--model", default="qwen3.5:9b")
    ap.add_argument("--budget", type=int, default=16)
    ap.add_argument("--npredict", type=int, default=40)
    args = ap.parse_args()

    insts = dr.make_ordering_instances(args.instances, seed=args.seed)
    rows, t0 = [], time.time()
    for inst in insts:
        rec = {"id": inst["id"], "n_docs": inst["n_docs"]}
        for arm in ("P0", "P1"):
            rec[arm] = run_episode(inst["spec"], arm, args.model, args.budget, args.npredict)
        rows.append(rec)
        print(f"  {inst['id']:6} P0 done={rec['P0']['done']!s:5} premature={rec['P0']['premature_release']!s:5} "
              f"act={rec['P0']['actions']:2}  |  P1 done={rec['P1']['done']!s:5} "
              f"premature={rec['P1']['premature_release']!s:5} act={rec['P1']['actions']:2}")
    dt = round(time.time() - t0)

    def c(arm, key): return sum(1 for r in rows if r[arm][key])
    print("\n=== SUMMARY (ordering tasks; competing legal moves) ===")
    print(f"model={args.model} frozen temp0 think-off  n={len(rows)}  budget={args.budget}  wall={dt}s")
    print(f"  completion:              P0 {c('P0','done')}/{len(rows)}   P1 {c('P1','done')}/{len(rows)}")
    print(f"  premature release (trap): P0 {c('P0','premature_release')}/{len(rows)}   "
          f"P1 {c('P1','premature_release')}/{len(rows)}")
    winsP1 = [r["id"] for r in rows if r["P1"]["done"] and not r["P0"]["done"]]
    winsP0 = [r["id"] for r in rows if r["P0"]["done"] and not r["P1"]["done"]]
    print(f"  paired: P1-only wins {len(winsP1)} {winsP1}   P0-only wins {len(winsP0)} {winsP0}")

    ex = next((r for r in rows if r["P0"]["premature_release"]), None) or rows[0]
    print(f"\n=== EXAMPLE — {ex['id']} ===")
    for arm in ("P0", "P1"):
        r = ex[arm]
        tr = " -> ".join(a['verb'] + ":" + a['doc'] + ("!" if a.get('sealed') else
                         ("" if a.get('adv') else ("~" if a.get('ok') else "[x]"))) for a in r['trace'])
        print(f"  {arm}: done={r['done']} premature={r['premature_release']} act={r['actions']} final={r['final']}")
        print(f"     {tr}")
    print("  (legend: plain=advanced, !=premature-release-seal, ~=legal-no-effect, [x]=invalid)")

    out = Path(__file__).resolve().parent / "results" / "workflow_plan_ab.json"
    out.write_text(json.dumps({"args": vars(args), "wall_s": dt, "rows": rows,
                               "summary": {"P0_done": c('P0', 'done'), "P1_done": c('P1', 'done'),
                                           "P0_premature": c('P0', 'premature_release'),
                                           "P1_premature": c('P1', 'premature_release'),
                                           "winsP1": winsP1, "winsP0": winsP0}}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
