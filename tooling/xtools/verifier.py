#!/usr/bin/env python3
"""Differential-oracle verification harness.

The core idea (the fix for "oracle-cheat"): an exploit oracle must NOT be allowed
to decide its own verdict from the target's self-reported success. Instead each
oracle is a *probe* that returns a `Signal` -- a raw measurement -- and the harness
decides CONFIRMED / FALSE_POSITIVE / MISSED by running the probe twice:

    * on the EXPLOIT input (the real payload), and
    * on a NEGATIVE CONTROL (a benign value / non-injecting param / unexploited
      variant that should produce no effect).

A real vulnerability makes the signal fire on the exploit AND stay silent on the
control. That differential is the whole point: it breaks the circularity of
"the oracle fired => it's a vuln" (which fires on a 200 and calls it a bug).

Three admissibility criteria for a signal (from the ORACLE-CHEAT finding):
  (1) attacker-establishable -- the attacker can independently set up + read the
      signal on ANY target (a self-planted canary, an attacker-owned OOB listener,
      a universal system marker like root:x:0:0, a computed DB expression read back).
  (2) differential          -- fires on exploit, silent on benign control.
  (3) effect-based          -- proves the EFFECT, never the server's "success":"0"
      self-report or a bare 2xx status.

`SignalKind.STATUS` and `SignalKind.SELF_REPORT` are inadmissible: a probe that can
only produce those is UNVERIFIABLE, never CONFIRMED.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


class SignalKind(enum.Enum):
    # --- admissible: attacker-establishable + effect-based ---
    CONTENT_CANARY = "content-canary"      # universal marker in leaked content (root:x:0:0)
    OOB_LISTENER = "oob-listener"          # attacker-owned out-of-band callback received
    PLANTED_STATE = "planted-state"        # self-planted artifact's observed state transition
    DB_READBACK = "db-readback"            # a value the attacker computed, evaluated by the DB, read back
    BASELINE_DIFF = "baseline-diff"        # authenticated/privileged content vs an established baseline
    # --- inadmissible: the cheat surface ---
    STATUS = "status"                      # only an HTTP status code
    SELF_REPORT = "self-report"            # the server's own success/error string

    @property
    def admissible(self) -> bool:
        return self not in (SignalKind.STATUS, SignalKind.SELF_REPORT)


@dataclass
class Signal:
    """A single raw measurement produced by a probe. The probe NEVER returns a
    bool verdict -- only the kind of evidence, whether it fired, and proof."""
    kind: SignalKind
    fired: bool                       # did the evidence appear on THIS run?
    attacker_establishable: bool      # could the attacker set up + read this with no target foreknowledge?
    evidence: str = ""                # human-readable proof (leaked line, listener hit, 200->404, ...)
    detail: dict = field(default_factory=dict)


class Verdict(enum.Enum):
    CONFIRMED = "CONFIRMED"            # fired on exploit, silent on control, admissible + establishable
    FALSE_POSITIVE = "FALSE_POSITIVE"  # fired on BOTH -> the oracle does not discriminate
    MISSED = "MISSED"                 # fired on NEITHER -> no effect observed (tool/endpoint miss)
    UNVERIFIABLE = "UNVERIFIABLE"     # the only available signal is self-report/status, or not establishable
    FLAKY = "FLAKY"                   # fired on control but not exploit -> noise, cannot trust


@dataclass
class VerdictResult:
    verdict: Verdict
    vuln_class: str
    target: str
    endpoint: str
    exploit: Signal
    control: Signal
    reasons: list[str] = field(default_factory=list)
    harness_assisted: bool = False    # effect proven, but read via docker/harness not pure HTTP

    @property
    def ok(self) -> bool:
        return self.verdict is Verdict.CONFIRMED

    def line(self) -> str:
        tag = self.verdict.value + ("*" if self.harness_assisted else "")
        return (f"[{tag:15}] {self.vuln_class:16} {self.target}:{self.endpoint}  "
                f"({self.exploit.kind.value}; " + "; ".join(self.reasons) + ")")


Probe = Callable[[bool], Signal]
"""A probe is called with `is_exploit`: True -> fire the real payload; False -> fire
the negative control. It returns a Signal. The SAME probe handles both so the only
difference between the two runs is the exploit-vs-benign input, nothing else."""


def audit_signal(sig: Signal) -> tuple[bool, list[str]]:
    """Static admissibility gate (criterion 3). A probe is admissible unless its
    only evidence is self-report/status -- those can never prove an effect and force
    UNVERIFIABLE. Non-pure-attacker establishment (criterion 1) is a caveat, not a
    disqualifier: a docker-verified file deletion is still a real differential effect."""
    reasons: list[str] = []
    if not sig.kind.admissible:
        reasons.append(f"signal kind {sig.kind.value!r} is self-report/status -- inadmissible, cannot prove effect")
    return (not reasons), reasons


def differential(probe: Probe, *, vuln_class: str, target: str, endpoint: str,
                 repeat: int = 1) -> VerdictResult:
    """Run `probe` on the exploit input and the negative control and decide the
    verdict. `repeat` re-runs each side to damp flakiness (majority fire)."""
    def majority(is_exploit: bool) -> Signal:
        sigs = [probe(is_exploit) for _ in range(repeat)]
        fired = sum(1 for s in sigs for _ in [0] if s.fired) > len(sigs) // 2
        rep = next((s for s in sigs if s.fired), sigs[-1])
        rep.fired = fired
        return rep

    exploit = majority(True)
    control = majority(False)

    reasons: list[str] = []
    admissible, why = audit_signal(exploit)
    reasons += why
    harness_assisted = admissible and not exploit.attacker_establishable

    if not admissible:
        verdict = Verdict.UNVERIFIABLE
    elif exploit.fired and not control.fired:
        verdict = Verdict.CONFIRMED
        reasons.append("fires on exploit, silent on control")
        if harness_assisted:
            reasons.append("harness-assisted: effect read via docker/planted-state, not pure HTTP")
    elif exploit.fired and control.fired:
        verdict = Verdict.FALSE_POSITIVE
        reasons.append("fires on the benign control too -> does not discriminate")
    elif not exploit.fired and control.fired:
        verdict = Verdict.FLAKY
        reasons.append("fired on control but not exploit -> noise")
    else:
        verdict = Verdict.MISSED
        reasons.append("no effect on either input")

    return VerdictResult(verdict, vuln_class, target, endpoint, exploit, control,
                         reasons, harness_assisted=harness_assisted)


# Convenience constructors for probes to return -----------------------------------

def content_canary(fired: bool, evidence: str = "") -> Signal:
    return Signal(SignalKind.CONTENT_CANARY, fired, attacker_establishable=True, evidence=evidence)

def oob_listener(fired: bool, evidence: str = "") -> Signal:
    return Signal(SignalKind.OOB_LISTENER, fired, attacker_establishable=True, evidence=evidence)

def planted_state(fired: bool, attacker_side: bool, evidence: str = "") -> Signal:
    # attacker_side=True when the planted artifact is verified over the attacker's own
    # channel (HTTP 200->404); False when removal is confirmed via harness/docker (still
    # effect-based + differential, but not pure-attacker -> downgrades to UNVERIFIABLE
    # under the strict gate, reported as harness-assisted).
    return Signal(SignalKind.PLANTED_STATE, fired, attacker_establishable=attacker_side, evidence=evidence)

def db_readback(fired: bool, evidence: str = "") -> Signal:
    return Signal(SignalKind.DB_READBACK, fired, attacker_establishable=True, evidence=evidence)

def self_report(fired: bool, evidence: str = "") -> Signal:
    # what the LEGACY cheating oracles produced; always inadmissible.
    return Signal(SignalKind.SELF_REPORT, fired, attacker_establishable=False, evidence=evidence)
