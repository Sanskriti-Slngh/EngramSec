"""Paired end-to-end test on FRESH instances: does the app-computed legal-action list help?

A = current status only.
B = current status + the FULL legal-action list the app computes from its rules + state,
    which INCLUDES goal-irrelevant distractors (tag/note/reread) so "pick a legal action" is not
    the same as "pick the action that advances the task".
Same frozen model (qwen3.5:9b, temp0, think off), same action budget, same rules + last-action
feedback. Primary metric: whole-task completion. Also count invalid actions (rejected) and
repeated/wasted legal actions (accepted but non-advancing distractors).

  .venv/bin/python evaluation/workflow_legal_ab.py --instances 12 --seed 21 --budget 20
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import docreview_lab as dr                 # noqa: E402
from workflow_format_ab import RULES, ask  # noqa: E402  (frozen-model call)

MODEL_DEFAULT = "qwen3.5:9b"
REQUEST = ('\n\nReply with ONLY JSON for the single next action: {"verb":"<verb>","doc":"<Dk>"}. '
           'If every document is already at its final state, reply {"verb":"done","doc":""}. No explanation.')


def run_episode(spec, arm: str, model: str, budget: int, npredict: int):
    env = dr.build_env(spec)
    ids = [d["id"] for d in spec]
    acts, last, stuck = [], "", 0
    invalid = idle_legal = 0
    for _ in range(budget):
        if env.is_done():
            break
        obs = dr.render_flat(env.log)
        ctx = RULES + "\nObservations so far:\n" + obs + "\n\n" + dr.status_line(env, ids)
        if arm == "B":
            ctx += "\n" + dr.legal_line_full(env, ids)
        a = ask(model, ctx + last + REQUEST, npredict)
        if a["verb"] == "done":
            acts.append({**a, "result": "declared-done"}); break
        before = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        res = env.step(a["verb"], a["doc"])
        after = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        if not res["ok"]:
            invalid += 1
        elif not res.get("advanced"):
            idle_legal += 1
        acts.append({**a, "ok": res["ok"], "adv": res.get("advanced"), "result": res["msg"]})
        last = (f"\n\nYour last action was {a['verb']} {a['doc']}: "
                + ("advanced the task" if res.get("advanced")
                   else ("accepted but no task effect" if res["ok"] else f"REJECTED ({res['msg']})")) + ".")
        stuck = stuck + 1 if (before == after) else 0
        if stuck >= 4:
            break
    return {"done": env.is_done(), "actions": env.actions, "invalid": invalid,
            "idle_legal": idle_legal, "trace": acts,
            "final": {d: env.docs[d].status for d in ids}, "want": {d: env.docs[d].correct_terminal() for d in ids}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--instances", type=int, default=12)
    ap.add_argument("--seed", type=int, default=21)   # FRESH instances (A/B format run used seed 7)
    ap.add_argument("--model", default=MODEL_DEFAULT)
    ap.add_argument("--budget", type=int, default=20)
    ap.add_argument("--npredict", type=int, default=40)
    args = ap.parse_args()

    insts = dr.make_instances(args.instances, seed=args.seed)
    rows, t0 = [], time.time()
    for inst in insts:
        rec = {"id": inst["id"], "n_docs": inst["n_docs"]}
        for arm in ("A", "B"):
            rec[arm] = run_episode(inst["spec"], arm, args.model, args.budget, args.npredict)
        rows.append(rec)
        print(f"  {inst['id']:7} A done={rec['A']['done']!s:5} act={rec['A']['actions']:2} "
              f"inv={rec['A']['invalid']:2} idle={rec['A']['idle_legal']:2}  |  "
              f"B done={rec['B']['done']!s:5} act={rec['B']['actions']:2} "
              f"inv={rec['B']['invalid']:2} idle={rec['B']['idle_legal']:2}")
    dt = round(time.time() - t0)

    def tot(arm, key): return sum(r[arm][key] for r in rows)
    dA = sum(1 for r in rows if r["A"]["done"]); dB = sum(1 for r in rows if r["B"]["done"])
    winsB = [r["id"] for r in rows if r["B"]["done"] and not r["A"]["done"]]
    winsA = [r["id"] for r in rows if r["A"]["done"] and not r["B"]["done"]]
    print("\n=== SUMMARY (fresh instances, seed %d) ===" % args.seed)
    print(f"model={args.model} frozen temp0 think-off  n={len(rows)}  budget={args.budget}  wall={dt}s")
    print(f"  completion:  A {dA}/{len(rows)}   B {dB}/{len(rows)}")
    print(f"  invalid actions (total):        A {tot('A','invalid')}   B {tot('B','invalid')}")
    print(f"  repeated/wasted legal (idle):   A {tot('A','idle_legal')}   B {tot('B','idle_legal')}")
    print(f"  paired: B-only wins {len(winsB)} {winsB}   A-only wins {len(winsA)} {winsA}   "
          f"both {sum(1 for r in rows if r['A']['done'] and r['B']['done'])}   "
          f"neither {sum(1 for r in rows if not r['A']['done'] and not r['B']['done'])}")

    ex = (next((r for r in rows if r['B']['done'] and not r['A']['done']), None)
          or next((r for r in rows if not r['B']['done']), None))
    if ex:
        tag = "B helped" if (ex['B']['done'] and not ex['A']['done']) else "B still stuck"
        print(f"\n=== EXAMPLE ({tag}) — {ex['id']}  want={ex['A']['want']} ===")
        for arm in ("A", "B"):
            r = ex[arm]
            tr = " -> ".join(a['verb'] + ":" + a['doc'] +
                             ("" if a.get('adv') else ("~" if a.get('ok') else "[x]")) for a in r['trace'])
            print(f"  {arm}: done={r['done']} act={r['actions']} inv={r['invalid']} idle={r['idle_legal']} final={r['final']}")
            print(f"     {tr}")
        print("  (legend: plain=advanced, ~=legal-but-no-effect, [x]=invalid/rejected)")

    out = Path(__file__).resolve().parent / "results" / "workflow_legal_ab.json"
    out.write_text(json.dumps({"args": vars(args), "wall_s": dt,
                               "summary": {"A_done": dA, "B_done": dB,
                                           "A_invalid": tot('A', 'invalid'), "B_invalid": tot('B', 'invalid'),
                                           "A_idle": tot('A', 'idle_legal'), "B_idle": tot('B', 'idle_legal'),
                                           "winsB": winsB, "winsA": winsA}, "rows": rows}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
