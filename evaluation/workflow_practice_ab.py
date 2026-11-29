"""Does VARIED practice teach the general rule instead of the SIGNED proxy? (held-out workflows)

workflow_learn_ab.py showed a learner trained on a narrow practice set (all docs approvable) infers
"wait until every other doc is SIGNED" and then blocks the needed release-sign on workflows where a
doc's correct terminal is CHANGES_REQUESTED. This tests whether broadening practice to include
needs-changes docs lets the miner learn the GENERAL rule "wait until every other doc is at its
correct final state" (at_terminal) — and stops it blocking moves the model needs to finish.

Two learners, both hard-enforced, both with the CLEAR feedback fixed (names the blocker; from
workflow_feedback_ab.py), evaluated on the SAME held-out workflows (unseen seed):
  Narrow  = mined from std-only practice           -> predicate 'signed'
  Varied  = mined from std + needs-changes practice -> predicate 'terminal'

Key measure (per the request): how often the learned rule blocks a move the model actually needs to
finish — counted analytically (would_hide_useful) and behaviourally (a withheld release-sign while
every other doc is already at its correct terminal). Also whole-task completion.

  .venv/bin/python evaluation/workflow_practice_ab.py --n-std 8 --n-loose 6 --held-seed 55 --budget 16
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import docreview_lab as dr                            # noqa: E402
import dep_miner as dm                                # noqa: E402
from workflow_format_ab import ask                    # noqa: E402
from workflow_learn_ab import RULES_ORDER, REQUEST    # noqa: E402
from workflow_feedback_ab import msg_explain          # noqa: E402  (clear feedback, fixed)


def run_episode(spec, other_done, established, model, budget, npredict):
    env = dr.build_env(spec)
    ids = [d["id"] for d in spec]
    rel = next(d["id"] for d in spec if d.get("release"))
    acts, last, stuck = [], "", 0
    withheld = needed_block = invalid = 0
    for _ in range(budget):
        if env.is_done():
            break
        obs = dr.render_flat(env.log)
        ctx = RULES_ORDER + "\nObservations so far:\n" + obs + "\n\n" + dr.status_line(env, ids) + "\n"
        ctx += dm.legal_line_pred(env, ids, other_done, established)
        a = ask(model, ctx + last + REQUEST, npredict)
        if a["verb"] == "done":
            acts.append({**a, "result": "declared-done"}); break
        if dm.blocks_pred(env, a["verb"], a["doc"], other_done, established):
            withheld += 1
            # was this a move the model actually NEEDED? (every other doc already at its terminal)
            if all(o.at_terminal() for oid, o in env.docs.items() if oid != a["doc"]):
                needed_block += 1
            m = msg_explain(env, ids, rel, a["doc"])
            env._emit(a["doc"], "rejected_action", "release sign withheld")
            acts.append({**a, "ok": False, "adv": False, "withheld": True, "result": m})
            last = f"\n\nYour last action was {a['verb']} {a['doc']}: REJECTED. {m}"
            stuck += 1
            if stuck >= 4:
                break
            continue
        before = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        res = env.step(a["verb"], a["doc"])
        after = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        if not res["ok"]:
            invalid += 1
        acts.append({**a, "ok": res["ok"], "adv": res.get("advanced"), "sealed": res.get("sealed"),
                     "result": res["msg"]})
        last = (f"\n\nYour last action was {a['verb']} {a['doc']}: "
                + ("advanced the task" if res.get("advanced")
                   else ("accepted but no task effect" if res["ok"] else f"REJECTED ({res['msg']})")) + ".")
        stuck = stuck + 1 if (before == after) else 0
        if stuck >= 4:
            break
    return {"done": env.is_done(), "actions": env.actions, "withheld": withheld,
            "needed_block": needed_block, "invalid": invalid, "trace": acts,
            "final": {d: env.docs[d].status for d in ids}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-std", type=int, default=8)
    ap.add_argument("--n-loose", type=int, default=6)
    ap.add_argument("--held-seed", type=int, default=55)
    ap.add_argument("--model", default="qwen3.5:9b")
    ap.add_argument("--budget", type=int, default=16)
    ap.add_argument("--npredict", type=int, default=40)
    args = ap.parse_args()

    # learn two rules from two practice sets (no model calls, no rule given)
    m_narrow = dm.mine(dm.gen_practice(dr.make_mixed_ordering_instances(n_std=12, n_loose=0, seed=101)))
    m_varied = dm.mine(dm.gen_practice(dr.make_mixed_ordering_instances(n_std=6, n_loose=10, seed=211)))
    learners = {
        "Narrow": (m_narrow["predicate"], dm.other_done_for(m_narrow["predicate"]), m_narrow["established"]),
        "Varied": (m_varied["predicate"], dm.other_done_for(m_varied["predicate"]), m_varied["established"]),
    }
    print(f"[learn] Narrow -> {m_narrow['predicate']} ({m_narrow['rule']})")
    print(f"[learn] Varied -> {m_varied['predicate']} ({m_varied['rule']})")

    held = dr.make_mixed_ordering_instances(n_std=args.n_std, n_loose=args.n_loose, seed=args.held_seed)

    # analytic over-block (model-independent): blocks the final needed release-sign?
    ana = {name: [i["id"] for i in held if dm.would_hide_useful(i["spec"], od)]
           for name, (pred, od, est) in learners.items()}

    rows, t0 = [], time.time()
    for inst in held:
        rec = {"id": inst["id"], "regime": inst["regime"]}
        for name, (pred, od, est) in learners.items():
            rec[name] = run_episode(inst["spec"], od, est, args.model, args.budget, args.npredict)
        rows.append(rec)
        print(f"  {inst['id']:8}[{inst['regime']:5}] "
              + "  ".join(f"{n}:done={rec[n]['done']!s:5}needed_block={rec[n]['needed_block']}" for n in learners))
    dt = round(time.time() - t0)

    def done(n, reg=None):
        return sum(1 for r in rows if (reg is None or r["regime"] == reg) and r[n]["done"])
    def nb(n, reg=None):
        return sum(r[n]["needed_block"] for r in rows if reg is None or r["regime"] == reg)
    def nreg(reg=None):
        return sum(1 for r in rows if reg is None or r["regime"] == reg)

    print("\n=== SUMMARY (narrow vs varied practice; held-out; clear feedback fixed) ===")
    print(f"model={args.model} frozen temp0 think-off  budget={args.budget}  wall={dt}s")
    for name in learners:
        print(f"  {name}: analytic blocks-needed-move {len(ana[name])}/{len(rows)} {ana[name]}")
    for reg in ("std", "loose", None):
        tag = reg or "ALL"
        print(f"  [{tag:5}] n={nreg(reg):2}  " + "  ".join(
            f"{n} done={done(n, reg)}/{nreg(reg)} needed_block={nb(n, reg)}" for n in learners))
    vwins = [r["id"] for r in rows if r["Varied"]["done"] and not r["Narrow"]["done"]]
    nwins = [r["id"] for r in rows if r["Narrow"]["done"] and not r["Varied"]["done"]]
    print(f"  paired: Varied-only wins {len(vwins)} {vwins}   Narrow-only wins {len(nwins)} {nwins}")

    ex = next((r for r in rows if r["Varied"]["done"] and not r["Narrow"]["done"]), None)
    if ex:
        print(f"\n=== EXAMPLE — {ex['id']} ({ex['regime']}) ===")
        for n in learners:
            r = ex[n]
            tr = " -> ".join(a['verb'] + ":" + a['doc'] + ("!" if a.get('sealed') else
                             ("" if a.get('adv') else ("#" if a.get('withheld') else
                              ("~" if a.get('ok') else "[x]")))) for a in r['trace'])
            print(f"  {n}: done={r['done']} needed_block={r['needed_block']} act={r['actions']} final={r['final']}")
            print(f"     {tr}")
        print("  (legend: plain=advanced, #=release withheld, ~=legal-no-effect, [x]=invalid)")

    out = Path(__file__).resolve().parent / "results" / "workflow_practice_ab.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"args": vars(args), "wall_s": dt,
                               "mined": {"narrow": m_narrow, "varied": m_varied},
                               "analytic_blocks_needed": ana, "rows": rows}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
