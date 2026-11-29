"""Learn the release-ordering dependency from PRIOR PRACTICE RUNS — no rule is ever supplied.

The *told* checker (docreview_lab.legal_actions_dep with Doc.at_terminal) encodes a human-given rule:
"sign the release only after every other doc is at its correct terminal." This module instead MINES
a withhold rule from the OUTCOMES of practice episodes: it sees only, for each release-sign, the
state features at that moment and whether the sign SEALED (blocked) the packet. It never sees the
rule text and never sees per-doc intended terminals.

Practice regime = ordering tasks whose content docs are all approvable (correct terminal == SIGNED).
So the only observable "this doc is finished" signal the miner ever encounters is status == SIGNED;
it cannot discover that a CHANGES_REQUESTED doc also counts as finished, because that pattern never
occurs in practice. That coverage gap is the whole point of the experiment.

  .venv/bin/python evaluation/dep_miner.py        # prints the mined rule + confidence
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "development_apps"))
import docreview_lab as dr  # noqa: E402

MIN_NEG = 3   # sealing failures required before the dependency is "established"
MIN_POS = 2   # safe release-signs required (to have seen the safe boundary too)


# ---- helpers: drive the deterministic env, with no LLM ------------------------------------

def _drive_to_terminal(env: dr.Env, cid: str) -> None:
    guard = 0
    while not env.docs[cid].at_terminal() and guard < 12:
        adv = dr.legal_advancing(env.docs[cid])
        if not adv:
            break
        env.step(adv[0], cid)
        guard += 1


def _features(env: dr.Env, doc_id: str) -> dict:
    others = [o for oid, o in env.docs.items() if oid != doc_id]
    return {"n_other_not_signed": sum(1 for o in others if o.status != "SIGNED"),
            "n_other_not_terminal": sum(1 for o in others if not o.at_terminal())}


def _sign_release_row(env: dr.Env, rel: str) -> dict:
    f = _features(env, rel)                      # features BEFORE the sign
    res = env.step("sign", rel)
    return {"doc_is_release": True, **f, "sealed": bool(res.get("sealed"))}


# ---- practice generation: vary WHEN the release is signed, record outcomes ----------------

def gen_practice(instances: list[dict]) -> list[dict]:
    """For each practice instance, produce one safe release-sign (all content done first) and a
    sweep of premature release-signs (0..k-1 content docs done). Deterministic; no model calls."""
    rows: list[dict] = []
    for inst in instances:
        spec = inst["spec"]
        ids = [d["id"] for d in spec]
        rel = next(d["id"] for d in spec if d.get("release"))
        content = [i for i in ids if i != rel]
        # (a) SAFE: finish all content, then sign the release last
        env = dr.build_env(spec)
        for cid in content:
            _drive_to_terminal(env, cid)
        rows.append(_sign_release_row(env, rel))
        # (b) PREMATURE: sign the release after finishing only the first p content docs
        for p in range(len(content)):
            env = dr.build_env(spec)
            for cid in content[:p]:
                _drive_to_terminal(env, cid)
            rows.append(_sign_release_row(env, rel))
    return rows


# ---- mining: infer the separating precondition from the labelled rows ---------------------

# Candidate withhold predicates, ordered by preference: the SIGNED proxy is the simplest and most
# directly observable, so it is tried first; the more general 'at correct terminal' is adopted only
# when the SIGNED proxy FAILS to separate the practice data (which happens once practice contains a
# release safely signed while some doc sits at a non-SIGNED terminal, e.g. CHANGES_REQUESTED).
CANDIDATES = [
    ("signed",   "n_other_not_signed",   "status == SIGNED"),
    ("terminal", "n_other_not_terminal", "at its correct final state"),
]


def mine(rows: list[dict], min_neg: int = MIN_NEG, min_pos: int = MIN_POS) -> dict:
    rel = [r for r in rows if r["doc_is_release"]]
    neg = [r for r in rel if r["sealed"]]        # sealing failures
    pos = [r for r in rel if not r["sealed"]]    # safe signs
    tried, chosen = [], None
    for tag, key, phrase in CANDIDATES:
        # does "sealed iff this feature > 0" perfectly separate the practice outcomes?
        sep = all(r[key] > 0 for r in neg) and all(r[key] == 0 for r in pos)
        tried.append({"predicate": tag, "feature": key, "separates": sep})
        if sep and chosen is None:
            chosen = (tag, key, phrase)
    established = chosen is not None and len(neg) >= min_neg and len(pos) >= min_pos
    tag, key, phrase = chosen if chosen else (None, None, None)
    return {
        "established": established, "n_neg": len(neg), "n_pos": len(pos),
        "predicate": tag, "separating_feature": key, "candidates": tried,
        "rule": (f"withhold sign(release) until every other doc is {phrase}" if chosen
                 else "no separating rule found in practice"),
    }


def other_done_for(predicate: str | None):
    """Map a mined predicate tag to the 'this other doc is finished' test it implies."""
    if predicate == "signed":
        return lambda o: o.status == "SIGNED"
    if predicate == "terminal":
        return lambda o: o.at_terminal()
    return lambda o: True   # no rule established -> never withhold


def blocks_pred(env: dr.Env, verb: str, doc_id: str, other_done, established: bool) -> bool:
    """Hard enforcement under an arbitrary learned predicate (generalises learned_blocks)."""
    if not established:
        return False
    d = env.docs.get(doc_id)
    if verb == "sign" and d is not None and d.release and d.status == "APPROVED":
        return not all(other_done(o) for oid, o in env.docs.items() if oid != doc_id)
    return False


def legal_line_pred(env: dr.Env, ids: list[str], other_done, established: bool) -> str:
    if not established:
        return dr.legal_line_full(env, ids)
    return dr.legal_line_dep(env, ids, other_done, _DEP_PREAMBLE)


# ---- the learned predicate + the legal line it produces -----------------------------------

def learned_other_done(doc: dr.Doc) -> bool:
    """A doc counts as 'done' under the LEARNED rule: the observable proxy status == SIGNED."""
    return doc.status == "SIGNED"


# A single NEUTRAL preamble shared by the learned (B) and told (Ref) arms, so the only thing that
# can differ between them is the ACTUAL withheld set (which differs only off the practised regime).
# This removes prompt wording as a confound: on the std regime B and Ref present identical prompts.
_DEP_PREAMBLE = ("Legal actions now (the release doc's sign is listed only when its ordering "
                 "precondition is met; choose the one that advances):")


def legal_line_learned(env: dr.Env, ids: list[str], established: bool) -> str:
    """Arm B's legal line. If the dependency is established, withhold the release-sign via the
    learned proxy (status == SIGNED); otherwise fall back to plain local legality."""
    if not established:
        return dr.legal_line_full(env, ids)
    return dr.legal_line_dep(env, ids, learned_other_done, _DEP_PREAMBLE)


def legal_line_told(env: dr.Env, ids: list[str]) -> str:
    """Ref arm's legal line: the correct, human-given precondition (every other doc at terminal)."""
    return dr.legal_line_dep(env, ids, lambda o: o.at_terminal(), _DEP_PREAMBLE)


def learned_blocks(env: dr.Env, verb: str, doc_id: str, established: bool) -> bool:
    """Hard enforcement for arm B: would the LEARNED rule withhold this action entirely?
    Only an otherwise-legal release-sign is ever withheld (status APPROVED)."""
    if not established:
        return False
    d = env.docs.get(doc_id)
    if verb == "sign" and d is not None and d.release and d.status == "APPROVED":
        return not all(learned_other_done(o) for oid, o in env.docs.items() if oid != doc_id)
    return False


def told_blocks(env: dr.Env, verb: str, doc_id: str) -> bool:
    """Hard enforcement for the Ref arm: the correct precondition (others at terminal)."""
    d = env.docs.get(doc_id)
    if verb == "sign" and d is not None and d.release and d.status == "APPROVED":
        return not all(o.at_terminal() for oid, o in env.docs.items() if oid != doc_id)
    return False


# ---- false-positive probe: would the learned rule hide a USEFUL move? ----------------------

def would_hide_useful(spec: list[dict], other_done=None) -> bool:
    """Drive the instance to the state where every content doc is at its correct terminal (so the
    env considers signing the release SAFE and it is the move that completes the task). Return True
    if the rule `other_done` withholds that release-sign (a hidden useful move). Defaults to the
    narrow SIGNED rule for backward compatibility."""
    if other_done is None:
        other_done = learned_other_done
    env = dr.build_env(spec)
    ids = [d["id"] for d in spec]
    rel = next(d["id"] for d in spec if d.get("release"))
    for cid in [i for i in ids if i != rel]:
        _drive_to_terminal(env, cid)
    env_safe = all(o.at_terminal() for oid, o in env.docs.items() if oid != rel)
    assert env_safe, "content not all terminal — probe setup error"
    acts = dr.legal_actions_dep(env, env.docs[rel], other_done)
    return "sign" not in acts   # hidden by the rule despite being safe + useful


if __name__ == "__main__":
    for label, practice in (
        ("NARROW (std only)", dr.make_mixed_ordering_instances(n_std=12, n_loose=0, seed=101)),
        ("VARIED (std + needs-changes)", dr.make_mixed_ordering_instances(n_std=6, n_loose=10, seed=211)),
    ):
        rows = gen_practice(practice)
        m = mine(rows)
        print(f"\n[{label}]  practice={len(practice)}  obs={len(rows)} "
              f"(sealed={m['n_neg']}, safe={m['n_pos']})")
        for c in m["candidates"]:
            print(f"   candidate {c['predicate']:8} ({c['feature']}): separates={c['separates']}")
        print(f"   -> predicate={m['predicate']}  rule='{m['rule']}'  established={m['established']}")
