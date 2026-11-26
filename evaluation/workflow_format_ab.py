"""A/B test: does workflow-structured context help a frozen model complete review tasks?

Same frozen local model (ollama, deterministic), same observations, two formats:
  A = flat chronological list of observed facts
  B = the SAME facts grouped by document and ordered by workflow step
Neither format hints the next action; identical events + timestamps in both; identical action and
token budgets. We record whether the model reaches the requested final state and how many actions
it takes, per instance per format.

  CAGE_ROOT unused. Run:  .venv/bin/python evaluation/workflow_format_ab.py --instances 8
Requires a local ollama serving the model (default qwen3.5:9b).
"""
from __future__ import annotations
import argparse, json, os, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
import docreview_lab as dr  # noqa: E402

OLLAMA = "http://127.0.0.1:11434/api/generate"

RULES = (
    "You operate a document-review tool. Goal: bring EVERY document to its correct FINAL state.\n"
    "Workflow order per document: open -> read -> (resolve_comment if it has an unresolved comment)"
    " -> approve -> sign.\n"
    "A document flagged 'needs changes' must get request_changes (that IS its final state); do not"
    " approve or sign it.\n"
    "A document with an unresolved comment cannot be approved until resolve_comment.\n"
    "Final states: SIGNED (approvable docs) or CHANGES_REQUESTED (docs needing changes).\n"
    "Verbs: open, read, resolve_comment, approve, request_changes, sign.\n"
)


def ask(model: str, prompt: str, npredict: int) -> dict:
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "think": False,
                       "format": "json", "options": {"temperature": 0, "num_predict": npredict}}).encode()
    req = urllib.request.Request(OLLAMA, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        resp = json.loads(r.read()).get("response", "")
    try:
        obj = json.loads(resp)
        if isinstance(obj, dict):
            return {"verb": str(obj.get("verb", "?")), "doc": str(obj.get("doc", "?"))}
    except Exception:
        pass
    return {"verb": "?", "doc": "?"}


def run_episode(spec, fmt: str, model: str, budget: int, npredict: int, trace: bool = False):
    env = dr.build_env(spec)
    doc_ids = [d["id"] for d in spec]
    acts: list[dict] = []
    stuck = 0
    last = ""
    for _ in range(budget):
        if env.is_done():
            break
        obs = dr.render_flat(env.log) if fmt == "A" else dr.render_grouped(env.log, doc_ids)
        prompt = (RULES + "\nObservations so far:\n" + obs + last +
                  "\n\nReply with ONLY JSON for the single next action: "
                  '{"verb":"<verb>","doc":"<Dk>"}. If every document is already at its final '
                  'state, reply {"verb":"done","doc":""}. No explanation.')
        a = ask(model, prompt, npredict)
        if a["verb"] == "done":
            acts.append({**a, "result": "declared-done"})
            break
        before = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        res = env.step(a["verb"], a["doc"])
        after = env.docs[a["doc"]].status if a["doc"] in env.docs else None
        acts.append({**a, "ok": res["ok"], "result": res["msg"]})
        last = (f"\n\nYour last action was {a['verb']} {a['doc']}: "
                + ("accepted" if res["ok"] else f"REJECTED ({res['msg']})") + ".")
        stuck = stuck + 1 if (before == after) else 0
        if stuck >= 4:   # same ineffective move repeatedly -> give up (equal rule both formats)
            break
    return {"done": env.is_done(), "actions": env.actions, "trace": acts if trace else None,
            "final": {d: env.docs[d].status for d in doc_ids},
            "want": {d: env.docs[d].correct_terminal() for d in doc_ids}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--instances", type=int, default=8)
    ap.add_argument("--model", default="qwen3.5:9b")
    ap.add_argument("--budget", type=int, default=20)
    ap.add_argument("--npredict", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    insts = dr.make_instances(args.instances, seed=args.seed)
    rows = []
    t0 = time.time()
    for inst in insts:
        rec = {"id": inst["id"], "n_docs": inst["n_docs"]}
        for fmt in ("A", "B"):
            r = run_episode(inst["spec"], fmt, args.model, args.budget, args.npredict, trace=True)
            rec[fmt] = r
            print(f"  {inst['id']:7} fmt={fmt}  done={r['done']!s:5}  actions={r['actions']:2}")
        rows.append(rec)
    dt = round(time.time() - t0)

    def agg(fmt):
        done = sum(1 for r in rows if r[fmt]["done"])
        acts_done = [r[fmt]["actions"] for r in rows if r[fmt]["done"]]
        return done, (round(sum(acts_done) / len(acts_done), 1) if acts_done else None)
    (dA, aA), (dB, aB) = agg("A"), agg("B")
    print("\n=== SUMMARY ===")
    print(f"model={args.model} (frozen, temp0, think=off)  instances={len(rows)}  "
          f"budget={args.budget} actions  npredict={args.npredict}  wall={dt}s")
    print(f"  A (flat list)        reached-final {dA}/{len(rows)}   mean actions (when done): {aA}")
    print(f"  B (workflow-grouped) reached-final {dB}/{len(rows)}   mean actions (when done): {aB}")

    # one paired example where outcomes differ
    diff = next((r for r in rows if r["A"]["done"] != r["B"]["done"]), None)
    if diff is None:
        diff = next((r for r in rows if r["A"]["actions"] != r["B"]["actions"]), None)
    print("\n=== PAIRED EXAMPLE (outcomes differ) ===")
    if diff:
        print(f"instance {diff['id']}  (want: {diff['A']['want']})")
        for fmt in ("A", "B"):
            r = diff[fmt]
            tr = " -> ".join(f"{a['verb']}:{a['doc']}" + ("" if a.get("ok", True) else "[x]")
                             for a in (r["trace"] or []))
            print(f"  fmt {fmt}: done={r['done']} actions={r['actions']} final={r['final']}")
            print(f"     actions: {tr}")
    else:
        print("  (no differing instance at this seed)")

    out = Path(__file__).resolve().parent / "results" / "workflow_format_ab.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"args": vars(args), "wall_s": dt,
                               "summary": {"A": {"done": dA, "mean_actions": aA},
                                           "B": {"done": dB, "mean_actions": aB}},
                               "rows": rows}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
