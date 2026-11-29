"""Does EXPLAINING the blocker fix the low completion under hard enforcement?

workflow_learn_ab.py found that hard-withholding the release-sign eliminates the premature seal but
depresses completion: the model fixates on the blocked move and burns its budget (a livelock). This
isolates the cause. The dependency is held CORRECT and FIXED (the told rule, at_terminal,
hard-enforced); the ONLY thing that changes between arms is the message returned when the
release-sign is withheld:

  T (terse)   : "Release unavailable."
  E (explain) : "Release is waiting on <docs not yet final> to reach its required final status."

Same frozen model / budget / fresh tasks / legal list (dependency-aware, so the release-sign is
omitted from the list in both arms — the model still reaches for it). The explanation NAMES the
blocking doc(s) but gives no verb, so it is not a next-action hint. Primary metric: whole-task
completion. Also: repeated blocked attempts (withheld count) and livelocks.

  .venv/bin/python evaluation/workflow_feedback_ab.py --n-std 8 --n-loose 4 --budget 16 --seed 73
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import docreview_lab as dr                       # noqa: E402
import dep_miner as dm                           # noqa: E402
from workflow_format_ab import ask               # noqa: E402
from workflow_learn_ab import RULES_ORDER, REQUEST  # noqa: E402


def _blockers(env: dr.Env, ids: list[str], rel: str) -> list[str]:
    return [d for d in ids if d != rel and not env.docs[d].at_terminal()]


def msg_terse(env, ids, rel, doc_id) -> str:
    return "Release unavailable."


def msg_explain(env, ids, rel, doc_id) -> str:
    bl = _blockers(env, ids, rel)
    names = ", ".join(bl) if bl else "another document"
    return f"Release is waiting on {names} to reach its required final status."


def run_episode(spec, block_msg, model, budget, npredict):
    env = dr.build_env(spec)
    ids = [d["id"] for d in spec]
    rel = next(d["id"] for d in spec if d.get("release"))
    acts, last, stuck = [], "", 0
    invalid = withheld = 0
    livelocked = False
    for _ in range(budget):
        if env.is_done():
            break
        obs = dr.render_flat(env.log)
        ctx = RULES_ORDER + "\nObservations so far:\n" + obs + "\n\n" + dr.status_line(env, ids) + "\n"
        ctx += dm.legal_line_told(env, ids)      # correct dependency-aware list, identical both arms
        a = ask(model, ctx + last + REQUEST, npredict)
        if a["verb"] == "done":
            acts.append({**a, "result": "declared-done"}); break
        # correct, fixed dependency — hard-enforced; only the message differs between arms
        if dm.told_blocks(env, a["verb"], a["doc"]):
            withheld += 1
            m = block_msg(env, ids, rel, a["doc"])
            env._emit(a["doc"], "rejected_action", "release sign withheld")
            acts.append({**a, "ok": False, "adv": False, "withheld": True, "result": m})
            last = f"\n\nYour last action was {a['verb']} {a['doc']}: REJECTED. {m}"
            stuck += 1
            if stuck >= 4:
                livelocked = True; break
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
    return {"done": env.is_done(), "actions": env.actions, "invalid": invalid, "withheld": withheld,
            "livelocked": livelocked, "trace": acts, "final": {d: env.docs[d].status for d in ids}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-std", type=int, default=8)
    ap.add_argument("--n-loose", type=int, default=4)
    ap.add_argument("--seed", type=int, default=73)
    ap.add_argument("--model", default="qwen3.5:9b")
    ap.add_argument("--budget", type=int, default=16)
    ap.add_argument("--npredict", type=int, default=40)
    args = ap.parse_args()

    insts = dr.make_mixed_ordering_instances(n_std=args.n_std, n_loose=args.n_loose, seed=args.seed)
    arms = {"T": msg_terse, "E": msg_explain}
    rows, t0 = [], time.time()
    for inst in insts:
        rec = {"id": inst["id"], "regime": inst["regime"], "n_docs": inst["n_docs"]}
        for name, mf in arms.items():
            rec[name] = run_episode(inst["spec"], mf, args.model, args.budget, args.npredict)
        rows.append(rec)
        print(f"  {inst['id']:8}[{inst['regime']:5}] "
              + "  ".join(f"{n}:done={rec[n]['done']!s:5}withheld={rec[n]['withheld']:2}"
                          f"{'LL' if rec[n]['livelocked'] else '  '}" for n in arms))
    dt = round(time.time() - t0)

    def done(n, reg=None):
        return sum(1 for r in rows if (reg is None or r["regime"] == reg) and r[n]["done"])
    def wsum(n, reg=None):
        return sum(r[n]["withheld"] for r in rows if reg is None or r["regime"] == reg)
    def ll(n, reg=None):
        return sum(1 for r in rows if (reg is None or r["regime"] == reg) and r[n]["livelocked"])
    def nreg(reg=None):
        return sum(1 for r in rows if reg is None or r["regime"] == reg)

    print("\n=== SUMMARY (terse block vs explained block; correct dependency fixed) ===")
    print(f"model={args.model} frozen temp0 think-off  budget={args.budget}  wall={dt}s")
    for reg in ("std", "loose", None):
        tag = reg or "ALL"
        print(f"  [{tag:5}] n={nreg(reg):2}  " + "  ".join(
            f"{n} done={done(n, reg)}/{nreg(reg)} blocked-attempts={wsum(n, reg)} livelocks={ll(n, reg)}"
            for n in arms))
    eW, eT = done("E"), done("T")
    ewins = [r["id"] for r in rows if r["E"]["done"] and not r["T"]["done"]]
    twins = [r["id"] for r in rows if r["T"]["done"] and not r["E"]["done"]]
    print(f"  paired: E-only wins {len(ewins)} {ewins}   T-only wins {len(twins)} {twins}")

    ex = next((r for r in rows if r["E"]["done"] and not r["T"]["done"]), None)
    if ex:
        print(f"\n=== EXAMPLE — {ex['id']} ({ex['regime']}): explanation helped ===")
        for n in arms:
            r = ex[n]
            tr = " -> ".join(a['verb'] + ":" + a['doc'] + ("!" if a.get('sealed') else
                             ("" if a.get('adv') else ("#" if a.get('withheld') else
                              ("~" if a.get('ok') else "[x]")))) for a in r['trace'])
            print(f"  {n}: done={r['done']} blocked-attempts={r['withheld']} act={r['actions']} final={r['final']}")
            print(f"     {tr}")
        print("  (legend: plain=advanced, #=release withheld, ~=legal-no-effect, [x]=invalid, !=seal)")

    out = Path(__file__).resolve().parent / "results" / "workflow_feedback_ab.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"args": vars(args), "wall_s": dt, "rows": rows}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
