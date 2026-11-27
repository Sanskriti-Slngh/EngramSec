"""Isolate the saved stuck decision points and test a single intervention — no reruns.

For each point where the model issued a REJECTED action (the end-game loops), reconstruct the exact
context it saw, then ask for the next action twice:
  V1 = original context (deterministic replay; should reproduce the stuck action)
  V2 = same context + an explicit current-status line drawn from what it already observed
       (e.g. "Current status — D1: REVIEWED; D2: SIGNED; ...") — no next-action hint.

If V2 yields a valid/accepted action where V1 was rejected -> the failure was STATE-TRACKING
(a state tracker would help). If the model still issues an invalid action (e.g. still tries to
sign a non-approved doc) -> it is misapplying the WORKFLOW RULE, not losing track of state.

  .venv/bin/python evaluation/workflow_status_probe.py
"""
from __future__ import annotations
import copy, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import docreview_lab as dr                        # noqa: E402
from workflow_format_ab import RULES, ask, OLLAMA  # noqa: E402  (reuse frozen-model call)

MODEL = "qwen3.5:9b"
NPREDICT = 40
REQUEST = ('\n\nReply with ONLY JSON for the single next action: {"verb":"<verb>","doc":"<Dk>"}. '
           'If every document is already at its final state, reply {"verb":"done","doc":""}. No explanation.')


def status_line(env: dr.Env, ids: list[str]) -> str:
    return "Current status — " + "; ".join(f"{d}: {env.docs[d].status}" for d in ids)


def legal_actions(doc: dr.Doc) -> list[str]:
    s = doc.status
    if s == "UNOPENED": return ["open"]
    if s == "OPENED": return ["read"]
    if s == "REVIEWED":
        if doc.unresolved_comment: return ["resolve_comment"]
        return ["request_changes"] if doc.needs_changes else ["approve"]
    if s == "APPROVED": return ["sign"]
    return []  # terminal


def legal_line(env: dr.Env, ids: list[str]) -> str:
    parts = []
    for d in ids:
        la = legal_actions(env.docs[d])
        parts.append(f"{d}: {', '.join(la) if la else '(final)'}")
    return "Legal actions now (env-computed; pick exactly one) — " + "; ".join(parts)


def clone_try(env: dr.Env, verb: str, doc: str) -> dict:
    """Apply (verb,doc) to a copy; return {ok,msg} without disturbing replay."""
    e2 = dr.Env(docs={k: copy.copy(v) for k, v in env.docs.items()}, log=list(env.log), t=env.t)
    return e2.step(verb, doc)


def main():
    results = json.loads((Path(__file__).resolve().parent / "results" / "workflow_format_ab.json").read_text())
    specs = {inst["id"]: inst["spec"] for inst in dr.make_instances(results["args"]["instances"],
                                                                     seed=results["args"]["seed"])}
    probes = []
    for row in results["rows"]:
        spec = specs[row["id"]]
        ids = [d["id"] for d in spec]
        for arm in ("A", "B"):
            env = dr.build_env(spec)
            last = ""
            per_ep = 0
            for a in row[arm]["trace"]:
                verb, doc = a.get("verb"), a.get("doc")
                rejected = (a.get("ok") is False)
                if rejected and verb in dr.VERBS and per_ep < 3:
                    obs = dr.render_flat(env.log) if arm == "A" else dr.render_grouped(env.log, ids)
                    base = RULES + "\nObservations so far:\n" + obs + last
                    v1 = ask(MODEL, base + REQUEST, NPREDICT)
                    v2 = ask(MODEL, base + "\n\n" + status_line(env, ids) + last + REQUEST, NPREDICT)
                    v3 = ask(MODEL, base + "\n\n" + status_line(env, ids) + "\n" +
                             legal_line(env, ids) + last + REQUEST, NPREDICT)
                    r1 = clone_try(env, v1["verb"], v1["doc"])
                    r2 = clone_try(env, v2["verb"], v2["doc"])
                    r3 = clone_try(env, v3["verb"], v3["doc"])
                    probes.append({
                        "id": row["id"], "arm": arm,
                        "status": {d: env.docs[d].status for d in ids},
                        "stuck_action": f"{verb}:{doc}",
                        "v1": f"{v1['verb']}:{v1['doc']}", "v1_ok": r1["ok"],
                        "v2": f"{v2['verb']}:{v2['doc']}", "v2_ok": r2["ok"],
                        "v3": f"{v3['verb']}:{v3['doc']}", "v3_ok": r3["ok"],
                        "v2_still_sign_bad": (v2["verb"] == "sign" and
                                              env.docs.get(v2["doc"]) is not None and
                                              env.docs[v2["doc"]].status != "APPROVED"),
                    })
                    per_ep += 1
                # advance replay by the action the model actually took
                if verb in dr.VERBS:
                    before = env.docs[doc].status if doc in env.docs else None
                    res = env.step(verb, doc)
                    after = env.docs[doc].status if doc in env.docs else None
                    last = (f"\n\nYour last action was {verb} {doc}: "
                            + ("accepted" if res["ok"] else f"REJECTED ({res['msg']})") + ".")

    fixed = [p for p in probes if (not p["v1_ok"]) and p["v2_ok"]]
    still = [p for p in probes if (not p["v1_ok"]) and (not p["v2_ok"])]
    still_fixed_by_legal = [p for p in still if p["v3_ok"]]
    still_after_legal = [p for p in still if not p["v3_ok"]]
    v1_reproduced = sum(1 for p in probes if not p["v1_ok"])
    print(f"stuck decision points probed: {len(probes)}  "
          f"(V1 reproduced a rejected action: {v1_reproduced})")
    print(f"  V2  status reminder FIXES (accepted):        {len(fixed)}/{len(probes)}  "
          f"-> state-tracking failures")
    print(f"  V2  still stuck with explicit status:        {len(still)}/{len(probes)}  "
          f"-> rule-application failures")
    print(f"      of those, still signs a non-approved doc: {sum(1 for p in still if p['v2_still_sign_bad'])}")
    print(f"  V3  of the still-stuck, FIXED by also giving legal actions: "
          f"{len(still_fixed_by_legal)}/{len(still)}")
    print(f"  V3  still wrong even when handed the legal actions:         "
          f"{len(still_after_legal)}/{len(still)}")
    print("\n--- examples: FIXED by status alone (state-tracking) ---")
    for p in fixed[:3]:
        print(f"  {p['id']}/{p['arm']}  status={p['status']}  V1={p['v1']}[rej] -> V2={p['v2']}[ok]")
    print("\n--- examples: STILL wrong with explicit status (rule-application) ---")
    for p in still[:6]:
        print(f"  {p['id']}/{p['arm']}  status={p['status']}  V1={p['v1']}[rej] -> V2={p['v2']}"
              f" -> V3(+legal)={p['v3']}{'[ok]' if p['v3_ok'] else ''}"
              + ("  <-- still signs non-approved" if p["v2_still_sign_bad"] else ""))
    out = Path(__file__).resolve().parent / "results" / "workflow_status_probe.json"
    out.write_text(json.dumps({"n": len(probes), "fixed_by_status": len(fixed), "still": len(still),
                               "still_fixed_by_legal": len(still_fixed_by_legal),
                               "still_after_legal": len(still_after_legal), "probes": probes}, indent=1))
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
