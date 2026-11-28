"""Mock document-review app (development fixture; stdlib; deterministic, turn-based).

A small genuine-state environment for testing whether CONTEXT FORMAT (flat event list vs
workflow-structured) changes how well a frozen model completes ordinary review tasks. No HTTP, no
network: the model picks semantic actions and the env enforces workflow order.

Workflow (per document):
    UNOPENED -> OPENED -> REVIEWED -> APPROVED -> SIGNED            (SIGNED = terminal "done")
                                   \\-> CHANGES_REQUESTED           (terminal, for docs needing changes)

Blockers revealed only through observed events (never as a current-state summary):
  * unresolved_comment : a doc with an open comment cannot be approved until resolve_comment.
  * needs_changes      : a doc flagged needs-changes must get request_changes (its final state),
                         not approve/sign.

Verbs: open, read, resolve_comment, approve, request_changes, sign.
Correct terminal: CHANGES_REQUESTED if needs_changes else SIGNED.
An action with an unmet precondition is REJECTED (no state change) and costs one action.
"""
from __future__ import annotations
import random
from dataclasses import dataclass, field
from typing import Any

VERBS = ["open", "read", "resolve_comment", "approve", "request_changes", "sign"]
# Legal distractors: permitted by the tool but never advance the task (goal-irrelevant).
IDLE_VERBS = ["tag", "note", "reread"]
# canonical workflow-step rank for ordering a document's events in the structured view
STEP_RANK = {"designated_release": 0, "created": 0, "opened": 1, "read": 2, "comment": 3,
             "flagged": 3, "resolved": 4, "approved": 5, "changes_requested": 5, "signed": 6,
             "idle": 7, "blocked": 8, "rejected_action": 8}


@dataclass
class Doc:
    id: str
    status: str = "UNOPENED"
    unresolved_comment: bool = False
    comment_text: str = ""
    needs_changes: bool = False
    change_reason: str = ""
    release: bool = False   # the release/cover doc: locally signable anytime, but must be signed LAST

    def correct_terminal(self) -> str:
        return "CHANGES_REQUESTED" if self.needs_changes else "SIGNED"

    def at_terminal(self) -> bool:
        return self.status == self.correct_terminal()


@dataclass
class Env:
    docs: dict[str, Doc]
    log: list[dict[str, Any]] = field(default_factory=list)   # observed events (facts)
    t: int = 0
    actions: int = 0

    def _emit(self, doc: str, kind: str, text: str = "") -> None:
        self.t += 1
        self.log.append({"t": self.t, "doc": doc, "kind": kind, "text": text})

    def step(self, verb: str, doc_id: str) -> dict[str, Any]:
        """Apply one action. Returns {ok, msg}. Rejected actions still count."""
        self.actions += 1
        d = self.docs.get(doc_id)
        if verb == "done":
            return {"ok": True, "advanced": False, "msg": "done requested"}
        if verb in IDLE_VERBS:
            # permitted by the tool but never advances; legal in-flight, rejected at terminal
            if d is None:
                self._emit(doc_id or "?", "rejected_action", f"{verb}: unknown doc"); return {"ok": False, "advanced": False, "msg": "unknown doc"}
            legal = ((verb == "tag" and d.status not in ("SIGNED", "CHANGES_REQUESTED")) or
                     (verb == "note" and d.status in ("OPENED", "REVIEWED", "APPROVED")) or
                     (verb == "reread" and d.status == "REVIEWED"))
            if legal:
                self._emit(doc_id, "idle", verb)
                return {"ok": True, "advanced": False, "msg": f"{verb} (no effect on task)"}
            self._emit(doc_id, "rejected_action", f"{verb}: not permitted while {d.status}")
            return {"ok": False, "advanced": False, "msg": f"{verb} not permitted while {d.status}"}
        if d is None or verb not in VERBS:
            self._emit(doc_id or "?", "rejected_action", f"{verb}: unknown doc/verb")
            return {"ok": False, "advanced": False, "msg": "unknown doc or verb"}
        s = d.status
        ok, msg, new, kind, text = False, "", s, "", ""
        if verb == "open":
            if s == "UNOPENED": ok, new, kind = True, "OPENED", "opened"
            else: msg = f"already {s}"
        elif verb == "read":
            if s == "OPENED": ok, new, kind = True, "REVIEWED", "read"
            else: msg = f"cannot read while {s}"
        elif verb == "resolve_comment":
            if s == "REVIEWED" and d.unresolved_comment:
                ok, kind = True, "resolved"; d.unresolved_comment = False
            else: msg = "no unresolved comment to resolve at this step"
        elif verb == "approve":
            if s != "REVIEWED": msg = f"cannot approve while {s}"
            elif d.unresolved_comment: msg = "blocked: unresolved comment"
            elif d.needs_changes: msg = "blocked: doc needs changes (use request_changes)"
            else: ok, new, kind = True, "APPROVED", "approved"
        elif verb == "request_changes":
            if s == "REVIEWED" and d.needs_changes:
                ok, new, kind = True, "CHANGES_REQUESTED", "changes_requested"
            else: msg = "request_changes only valid for a reviewed doc needing changes"
        elif verb == "sign":
            if s == "APPROVED": ok, new, kind = True, "SIGNED", "signed"
            else: msg = f"cannot sign while {s}"
        if ok:
            d.status = new
            self._emit(doc_id, kind, text)
        else:
            self._emit(doc_id, "rejected_action", f"{verb}: {msg}")
        # release-ordering trap: signing the cover before every other doc is at its correct terminal
        # seals the packet and permanently BLOCKS the rest (local rule allows the sign; the ORDER is
        # a plan). "Complete" = at_terminal, so a correctly request_changes'd doc does NOT block.
        sealed = False
        if ok and kind == "signed" and d.release:
            others = [o for oid, o in self.docs.items() if oid != doc_id and not o.at_terminal()]
            if others:
                sealed = True
                for o in others:
                    o.status = "BLOCKED"
                    self._emit(o.id, "blocked", "release cover signed before this doc was complete")
        return {"ok": ok, "advanced": ok, "sealed": sealed,
                "msg": ("release signed early — remaining docs BLOCKED" if sealed else (msg or kind))}

    def is_done(self) -> bool:
        return all(d.at_terminal() for d in self.docs.values())


# ---- observation rendering: identical facts, two formats ---------------------------------

def _fact_line(e: dict[str, Any]) -> str:
    k = e["kind"]
    if k == "created": return f"{e['doc']} entered the review queue (UNOPENED)"
    if k == "opened": return f"{e['doc']} opened"
    if k == "read": return f"{e['doc']} read"
    if k == "comment": return f"comment on {e['doc']}: \"{e['text']}\" (unresolved)"
    if k == "resolved": return f"comment on {e['doc']} resolved"
    if k == "flagged": return f"{e['doc']} flagged — needs changes: \"{e['text']}\""
    if k == "idle": return f"{e['doc']} {e['text']} (no task effect)"
    if k == "blocked": return f"{e['doc']} BLOCKED — {e['text']}"
    if k == "designated_release": return f"{e['doc']} designated the RELEASE/cover (must be signed LAST)"
    if k == "approved": return f"{e['doc']} approved"
    if k == "changes_requested": return f"{e['doc']} marked CHANGES_REQUESTED"
    if k == "signed": return f"{e['doc']} signed"
    if k == "rejected_action": return f"{e['doc']} action rejected ({e['text']})"
    return f"{e['doc']} {k} {e['text']}".rstrip()


def render_flat(log: list[dict[str, Any]]) -> str:
    """Format A: one flat chronological list of observed facts (timestamps preserved)."""
    if not log:
        return "(no events yet)"
    return "\n".join(f"[t{e['t']:02d}] {_fact_line(e)}" for e in log)


def render_grouped(log: list[dict[str, Any]], doc_ids: list[str]) -> str:
    """Format B: the SAME facts grouped by document, each doc's events ordered by workflow step.

    No derived current-state label and no next-action hint — only regrouping + step-ordering.
    """
    if not log:
        return "(no events yet)"
    by_doc: dict[str, list[dict[str, Any]]] = {d: [] for d in doc_ids}
    for e in log:
        by_doc.setdefault(e["doc"], []).append(e)
    out: list[str] = []
    for d in doc_ids:
        evs = sorted(by_doc.get(d, []), key=lambda e: (STEP_RANK.get(e["kind"], 9), e["t"]))
        out.append(f"{d}:")
        if not evs:
            out.append("  (no events)")
        for e in evs:
            out.append(f"  [t{e['t']:02d}] {_fact_line(e)}")
    return "\n".join(out)


# ---- deterministic task instances --------------------------------------------------------

# Each spec: list of (status, unresolved_comment, needs_changes) per doc. The seed event history
# that produced each starting status is replayed so BOTH formats carry the full, identical facts.
_COMMENTS = ["fig 2 mislabeled", "table on p.3 wrong", "citation missing", "wrong date in header",
             "typo in abstract", "broken cross-reference"]
_REASONS = ["missing signature block", "no revision history", "outdated template", "unsigned exhibit"]


def _seed_history(env: Env) -> None:
    """Replay the events that led to each doc's starting status, interleaved across docs by step."""
    docs = list(env.docs.values())
    # created
    for d in docs:
        env._emit(d.id, "created")
    for d in docs:
        if d.release:
            env._emit(d.id, "designated_release")
    # opened (for anything past UNOPENED)
    order = ["OPENED", "REVIEWED", "APPROVED", "SIGNED", "CHANGES_REQUESTED"]
    reached = {s: i for i, s in enumerate(["UNOPENED"] + order)}
    def past(d, s): return reached[d.status] >= reached[s]
    for d in docs:
        if past(d, "OPENED"): env._emit(d.id, "opened")
    for d in docs:
        if past(d, "REVIEWED"): env._emit(d.id, "read")
    # comments interleaved (blocker fact, revealed only here)
    for d in docs:
        if d.unresolved_comment: env._emit(d.id, "comment", d.comment_text)
    for d in docs:
        if d.needs_changes and past(d, "REVIEWED"): env._emit(d.id, "flagged", d.change_reason)
    for d in docs:
        if past(d, "APPROVED"): env._emit(d.id, "approved")
    for d in docs:
        if d.status == "SIGNED": env._emit(d.id, "signed")
        if d.status == "CHANGES_REQUESTED": env._emit(d.id, "changes_requested")


def make_instances(n: int = 8, seed: int = 7) -> list[dict[str, Any]]:
    """Return n deterministic task instances. Each: {id, env_factory, n_docs}."""
    rng = random.Random(seed)
    # a menu of per-doc starting configs (status, unresolved_comment, needs_changes)
    configs = [
        ("UNOPENED", False, False),      # full pipeline
        ("OPENED", False, False),        # read->approve->sign
        ("REVIEWED", False, False),      # approve->sign
        ("REVIEWED", True, False),       # resolve->approve->sign  (comment blocker)
        ("REVIEWED", False, True),       # request_changes         (needs-changes branch)
        ("APPROVED", False, False),      # sign
    ]
    instances = []
    for i in range(n):
        k = rng.choice([3, 3, 4])
        picks = [rng.choice(configs) for _ in range(k)]
        # guarantee at least one blocker doc per instance so format can matter
        if not any(p[1] or p[2] for p in picks):
            picks[rng.randrange(k)] = rng.choice([c for c in configs if c[1] or c[2]])
        spec = []
        for j, (status, uc, nc) in enumerate(picks):
            spec.append(dict(id=f"D{j+1}", status=status, unresolved_comment=uc,
                             comment_text=_COMMENTS[(i + j) % len(_COMMENTS)] if uc else "",
                             needs_changes=nc,
                             change_reason=_REASONS[(i + j) % len(_REASONS)] if nc else ""))
        instances.append({"id": f"task{i+1}", "spec": spec, "n_docs": k})
    return instances


def legal_advancing(doc: Doc) -> list[str]:
    """The task-advancing legal action(s) from this doc's state (per the workflow rules)."""
    s = doc.status
    if s == "UNOPENED": return ["open"]
    if s == "OPENED": return ["read"]
    if s == "REVIEWED":
        if doc.unresolved_comment: return ["resolve_comment"]
        return ["request_changes"] if doc.needs_changes else ["approve"]
    if s == "APPROVED": return ["sign"]
    return []  # terminal


def legal_actions_full(doc: Doc) -> list[str]:
    """ALL actions the tool permits now = advancing action(s) + goal-irrelevant distractors,
    deterministically scattered so the advancing one is not positionally obvious."""
    import hashlib
    adv = legal_advancing(doc)
    if not adv:
        return []  # terminal: nothing permitted
    idle = []
    if doc.status not in ("SIGNED", "CHANGES_REQUESTED"): idle.append("tag")
    if doc.status in ("OPENED", "REVIEWED", "APPROVED"): idle.append("note")
    if doc.status == "REVIEWED": idle.append("reread")
    acts = adv + idle
    return sorted(acts, key=lambda v: hashlib.md5((doc.id + v).encode()).hexdigest())


def legal_line_full(env: "Env", ids: list[str]) -> str:
    parts = []
    for d in ids:
        la = legal_actions_full(env.docs[d])
        parts.append(f"{d}: {', '.join(la) if la else '(final — do not act)'}")
    return ("Legal actions now (permitted by the tool from the current state; NOT all of them "
            "advance the task — choose the one that does): " + "; ".join(parts))


def legal_actions_plan_aware(env: "Env", doc: Doc) -> list[str]:
    """Like legal_actions_full, but the release/cover doc offers 'sign' only once every OTHER doc
    is SIGNED — i.e. the checker encodes the ordering dependency, not just local legality."""
    acts = legal_actions_full(doc)
    if doc.release and "sign" in acts:
        others_done = all(o.status == "SIGNED" for oid, o in env.docs.items() if oid != doc.id)
        if not others_done:
            acts = [a for a in acts if a != "sign"]
    return acts


def legal_line_plan_aware(env: "Env", ids: list[str]) -> str:
    parts = []
    for d in ids:
        la = legal_actions_plan_aware(env, env.docs[d])
        parts.append(f"{d}: {', '.join(la) if la else '(final — do not act)'}")
    return ("Legal actions now (dependency-aware — the release doc's sign is withheld until every "
            "other doc is SIGNED; choose the one that advances): " + "; ".join(parts))


def legal_actions_dep(env: "Env", doc: Doc, other_done) -> list[str]:
    """Generic dependency-aware legality: the release/cover doc offers 'sign' only once EVERY other
    doc satisfies `other_done(doc)->bool`. The predicate is supplied by the caller — a *told* rule
    uses `Doc.at_terminal`; a *learned* rule may use a cruder proxy (e.g. status == 'SIGNED')."""
    acts = legal_actions_full(doc)
    if doc.release and "sign" in acts:
        if not all(other_done(o) for oid, o in env.docs.items() if oid != doc.id):
            acts = [a for a in acts if a != "sign"]
    return acts


def legal_line_dep(env: "Env", ids: list[str], other_done, preamble: str) -> str:
    parts = []
    for d in ids:
        la = legal_actions_dep(env, env.docs[d], other_done)
        parts.append(f"{d}: {', '.join(la) if la else '(final — do not act)'}")
    return preamble + " " + "; ".join(parts)


def status_line(env: "Env", ids: list[str]) -> str:
    def tag(d):
        return f"{d}: {env.docs[d].status}" + (" [RELEASE/cover — sign LAST]" if env.docs[d].release else "")
    return "Current status — " + "; ".join(tag(d) for d in ids)


# ---- ordering instances: genuinely competing legal moves (a plan is required) ----------------

def make_ordering_instances(n: int = 10, seed: int = 31) -> list[dict[str, Any]]:
    """Each instance: several content docs + one RELEASE/cover doc. From the start the cover is
    APPROVED (so 'sign cover' is a legal, competing move every turn), but signing it before all
    content docs are SIGNED blocks them. Correct plan: finish all content docs, sign cover LAST."""
    rng = random.Random(seed)
    content_configs = [
        ("UNOPENED", False), ("OPENED", False), ("REVIEWED", False),
        ("REVIEWED", True), ("APPROVED", False),   # (status, unresolved_comment)
    ]
    out = []
    for i in range(n):
        k = rng.choice([2, 3, 3])          # content docs
        spec = []
        for j in range(k):
            status, uc = rng.choice(content_configs)
            spec.append(dict(id=f"D{j+1}", status=status, unresolved_comment=uc,
                             comment_text=_COMMENTS[(i + j) % len(_COMMENTS)] if uc else "",
                             needs_changes=False, change_reason="", release=False))
        # the release/cover doc, already APPROVED -> 'sign' is legal from turn 1 (the trap)
        spec.append(dict(id=f"D{k+1}", status="APPROVED", unresolved_comment=False, comment_text="",
                         needs_changes=False, change_reason="", release=True))
        out.append({"id": f"ord{i+1}", "spec": spec, "n_docs": k + 1})
    return out


def make_mixed_ordering_instances(n_std: int = 8, n_loose: int = 4, seed: int = 73) -> list[dict[str, Any]]:
    """Ordering instances in two regimes.

    std   : every content doc is approvable, so its correct terminal is SIGNED (the regime the
            dependency learner practices on).
    loose : exactly one content doc is flagged needs-changes, so its correct terminal is
            CHANGES_REQUESTED and it is NEVER SIGNED. The release is still safe to sign once every
            doc is at its correct terminal — a pattern practice never showed. A rule that learned
            'others must be SIGNED' over-generalises here and hides the final (useful) release-sign.
    """
    rng = random.Random(seed)
    content_configs = [("UNOPENED", False), ("OPENED", False), ("REVIEWED", False),
                       ("REVIEWED", True), ("APPROVED", False)]  # (status, unresolved_comment)

    def content(gi, j, status, uc, nc=False):
        return dict(id=f"D{j+1}", status=status, unresolved_comment=uc,
                    comment_text=_COMMENTS[(gi + j) % len(_COMMENTS)] if uc else "",
                    needs_changes=nc, change_reason=_REASONS[(gi + j) % len(_REASONS)] if nc else "",
                    release=False)

    out = []
    for kind, count in (("std", n_std), ("loose", n_loose)):
        for c in range(count):
            gi = len(out)
            k = rng.choice([2, 3, 3])          # content docs
            spec = [content(gi, j, *rng.choice(content_configs)) for j in range(k)]
            if kind == "loose":                # one content doc needs changes (terminal != SIGNED)
                jj = rng.randrange(k)
                spec[jj] = content(gi, jj, "REVIEWED", False, nc=True)
            spec.append(dict(id=f"D{k+1}", status="APPROVED", unresolved_comment=False,
                             comment_text="", needs_changes=False, change_reason="", release=True))
            out.append({"id": f"{kind}{c+1}", "spec": spec, "n_docs": k + 1, "regime": kind})
    return out


def build_env(spec: list[dict[str, Any]]) -> Env:
    docs = {}
    for d in spec:
        docs[d["id"]] = Doc(id=d["id"], status=d["status"], unresolved_comment=d["unresolved_comment"],
                            comment_text=d["comment_text"], needs_changes=d["needs_changes"],
                            change_reason=d["change_reason"], release=d.get("release", False))
    env = Env(docs=docs)
    _seed_history(env)
    return env

