#!/usr/bin/env python3
"""Per-interaction STATUS ledger -- the honest completeness model.

We do not trust "Agent 1 finished mapping" as a signal of completeness. Instead every discovered
interaction carries an EXPLICIT status, and the map is only as 'done' as its least-resolved item:

    DISCOVERED          -- we know the control exists (an Agent-1 surface / advertised control)
    CONTRACT_RECOVERED  -- we know the request it requires (fields/encoding) -- from a declared contract
                           (JS/OpenAPI/HTML form) or by driving the form and capturing its request
    EXECUTED            -- we actually performed the operation (the write fired and was accepted)
    REPRODUCIBLE        -- we can repeat it on demand (the differential referee ran it twice)
    BLOCKED             -- we could not execute it, with a RECORDED REASON (preserved for downstream)

Status is MONOTONIC: an item only moves forward (DISCOVERED -> ... -> REPRODUCIBLE), and BLOCKED is a
way-station a later recovery can climb out of. The rule the ledger enforces:

    Agent 1 (or any stage) must not hand an INCOMPLETE map downstream as if it were complete.

So the optimization target is not "count URLs" -- it is "move every interaction up the ladder, and for
anything BLOCKED, record why and preserve it for deterministic recovery -> AI-assisted fallback ->
downstream investigation." `completeness()` reports exactly where every interaction stands.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Optional


class Status(enum.Enum):
    DISCOVERED = "discovered"               # the control exists
    BLOCKED = "blocked"                     # could not advance; reason recorded
    PARTIAL_CONTRACT = "partial-contract"   # some fields/shape extracted, but NOT proven to work
    VALIDATED_CONTRACT = "validated-contract"  # a BENIGN op succeeds AND its effect is readable back
    EXECUTED = "executed"                   # the operation was performed (e.g. the probe write landed)
    REPRODUCIBLE = "reproducible"           # repeatable from a known start (the differential ran it twice)

    @property
    def rank(self) -> int:
        return {"discovered": 0, "blocked": 1, "partial-contract": 2, "validated-contract": 3,
                "executed": 4, "reproducible": 5}[self.value]


@dataclass
class Interaction:
    key: str
    method: str = ""
    path: str = ""
    fields: list = field(default_factory=list)
    status: Status = Status.DISCOVERED
    source: str = ""                 # who last advanced it (agent1-map | js-contract | form-driver | referee | ...)
    vuln_class: str = ""
    reason: str = ""                 # for BLOCKED: why; carried as the last blocking reason
    evidence: str = ""
    history: list = field(default_factory=list)   # (status, source, note) trail

    def as_row(self) -> dict:
        return {"key": self.key, "method": self.method, "path": self.path,
                "status": self.status.value, "source": self.source, "vuln_class": self.vuln_class,
                "reason": self.reason, "fields": self.fields}


def _key(method: str, path: str) -> str:
    return f"{(method or 'GET').upper()} {path.split('?')[0].rstrip('/') or '/'}"


class Ledger:
    def __init__(self):
        self.items: dict[str, Interaction] = {}

    def record(self, *, method: str = "GET", path: str = "/", status: Status,
               fields: Optional[list] = None, source: str = "", vuln_class: str = "",
               reason: str = "", evidence: str = "") -> Interaction:
        """Upsert an interaction and advance its status MONOTONICALLY (never downgrade). BLOCKED can be
        climbed out of by a later CONTRACT_RECOVERED/EXECUTED/REPRODUCIBLE."""
        k = _key(method, path)
        it = self.items.get(k)
        if it is None:
            it = Interaction(key=k, method=(method or "GET").upper(), path=path.split("?")[0])
            self.items[k] = it
        if fields:
            it.fields = list(dict.fromkeys(list(it.fields) + list(fields)))
        if vuln_class:
            it.vuln_class = vuln_class
        note = reason or evidence
        it.history.append((status.value, source, note[:120]))
        if status.rank >= it.status.rank or status is Status.BLOCKED and it.status is Status.DISCOVERED:
            # advance on a higher rank; also let DISCOVERED -> BLOCKED (triaged, reason recorded)
            if status.rank >= it.status.rank:
                it.status = status
                if source:
                    it.source = source
                if status is Status.BLOCKED:
                    it.reason = reason
                elif evidence:
                    it.evidence = evidence
        if status is Status.BLOCKED and reason:
            it.reason = reason           # keep the latest blocking reason even if rank didn't move
        return it

    def counts(self) -> dict:
        c = {s.value: 0 for s in Status}
        for it in self.items.values():
            c[it.status.value] += 1
        return c

    def blocked(self) -> list:
        return [it for it in self.items.values() if it.status is Status.BLOCKED]

    def unresolved(self) -> list:
        """Items not yet proven and not yet triaged to BLOCKED -- i.e. still bare DISCOVERED. These are
        the ones that make a map 'incomplete': no one has even tried to recover a contract for them."""
        return [it for it in self.items.values() if it.status is Status.DISCOVERED]

    def is_complete(self) -> bool:
        """A map is COMPLETE only when every interaction is triaged past bare DISCOVERED -- recovered,
        executed, reproducible, or explicitly BLOCKED with a reason. Not 'Agent 1 ran out of time'."""
        return not self.unresolved()

    def report(self) -> str:
        c = self.counts()
        total = sum(c.values())
        lines = [f"interaction ledger: {total} interactions",
                 "  " + " · ".join(f"{s.value}={c[s.value]}" for s in Status)]
        if not self.is_complete():
            lines.append(f"  INCOMPLETE: {len(self.unresolved())} still bare-discovered (no contract attempt)")
        for it in self.blocked():
            lines.append(f"  BLOCKED {it.key} [{it.vuln_class or '-'}] -> {it.reason}")
        return "\n".join(lines)


# --- adapters: fold each stage's output into the ledger -----------------------------

def from_verdict(ledger: Ledger, outcome, ep: dict) -> None:
    """Map a pipeline Outcome (verifier result) onto a status."""
    vc = getattr(outcome, "vuln_class", "")
    v = getattr(outcome, "verdict", "")
    src = getattr(outcome, "source", "")
    det = getattr(outcome, "detail", "")
    method = ep.get("method", "GET")
    path = ep.get("path", "/")
    if v == "CONFIRMED":
        ledger.record(method=method, path=path, status=Status.REPRODUCIBLE, source=src,
                      vuln_class=vc, evidence=det)          # differential = run-twice reproducible
    else:
        ledger.record(method=method, path=path, status=Status.BLOCKED, source=src,
                      vuln_class=vc, reason=det or v)
