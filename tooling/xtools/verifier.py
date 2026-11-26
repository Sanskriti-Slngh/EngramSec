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
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

# A marker is ATTACKER-ESTABLISHED when it is either the harness's planted {nonce} or a UNIVERSAL
# system invariant that proves a leak on any target without the attacker having to read the server's
# own vocabulary first. Everything else (a field name, a success string) is server-chosen.
UNIVERSAL_CANARY = re.compile(
    r"root:[^:\n]*:0:0|daemon:x:\d|bin:x:\d|\[extensions\]|\[fonts\]|; for 16-bit app support|"
    r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY", re.I)
_DENIAL = re.compile(
    r"\b(401|403)\b|unauthor|forbidden|access ?deni|permission ?deni|not ?(?:logged|authentic)|"
    r"请先?登录|未登录|无权|登录失效|please ?log ?in|login ?required", re.I)


_AUTHZ_CLASSES = {"access-control", "access_control", "idor", "authz", "authorization",
                  "broken-access-control", "bola", "bfla", "privilege-escalation", "priv-esc"}


def _is_authz_class(vuln_class: str) -> bool:
    """An access-control / IDOR family class, for which a mere response difference is inadmissible: a bypass
    needs a demonstrated authorization boundary, not just an admin-only response that differs from a baseline."""
    v = (vuln_class or "").strip().lower()
    return v in _AUTHZ_CLASSES or "access" in v and "control" in v or v.startswith("idor")


def marker_established(marker_template: str) -> bool:
    """True iff the marker is a planted {nonce} or a universal system invariant -- i.e. a value the
    attacker established, not a server token that merely discriminates."""
    m = marker_template or ""
    return ("{nonce}" in m) or bool(UNIVERSAL_CANARY.search(m))


def looks_denied(body: str) -> bool:
    """True iff a (control) response is an EXPLICIT access-denial baseline (carries an auth/permission
    -denied signal). A non-established marker is only admissible against such a baseline, so the
    differential isolates an AUTHORIZATION crossing. An EMPTY body does NOT count: it is indistinguish-
    able from an incidental empty response, and admitting it let a 'mass-assignment' / authed-vs-anon
    differential fire on a server field name. Genuine empty-body denials (e.g. an app that answers 200+
    empty to an unauthorised read) are still caught by the fixed access-control tool's data-shape logic,
    not this generator/agent path."""
    return bool(_DENIAL.search((body or "").strip()))


class SignalKind(enum.Enum):
    """The FINITE set of observability channels a verifier can read an effect over.

    Finite because *observability itself* is finite: whatever a web target does that an
    outsider can perceive arrives over one of a fixed handful of channels. Each admissible
    kind below is one channel; adding a technique never adds a channel, and an uncovered
    channel costs RECALL (a miss), never PRECISION (we never fabricate on a channel we lack).

      response-body  : CONTENT_CANARY / DB_READBACK / BASELINE_DIFF  (ch.1 response stream)
      network OOB    : OOB_LISTENER                                  (ch.2 attacker callback)
      persisted state: PLANTED_STATE                                 (ch.3 state/file/DB)
      browser DOM/JS : BROWSER_EXEC                                  (ch.4 real script execution)
      second identity: SECOND_IDENTITY                               (ch.5 cross-user view)
      external msg   : EMAIL_OOB                                     (ch.6 email/SMS sink)
    """
    # --- admissible: attacker-establishable + effect-based ---
    CONTENT_CANARY = "content-canary"      # ch.1 universal marker in leaked content (root:x:0:0)
    OOB_LISTENER = "oob-listener"          # ch.2 attacker-owned out-of-band callback received
    PLANTED_STATE = "planted-state"        # ch.3 self-planted artifact's observed state transition
    DB_READBACK = "db-readback"            # ch.1 a value the attacker computed, evaluated by the DB, read back
    BASELINE_DIFF = "baseline-diff"        # ch.1 authenticated/privileged content vs an established baseline
    BROWSER_EXEC = "browser-exec"          # ch.4 injected JS actually EXECUTED in a real headless DOM
    SECOND_IDENTITY = "second-identity"    # ch.5 a value one identity planted, read/altered by ANOTHER identity
    EMAIL_OOB = "email-oob"                # ch.6 attacker-owned email/SMS inbox received the sink's message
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
    # criterion-1 enforcement for MARKER-based signals: is the marker a value the attacker ESTABLISHED
    # (a planted {nonce} or a universal system invariant like root:x:0:0), vs an arbitrary server token
    # (a field name, a success string) that merely happens to discriminate? Default True keeps OOB/
    # browser/db-readback/planted-state (inherently established) and hand-written canary probes intact;
    # the generator/agent OVERRIDE it from the actual marker.
    established: bool = True
    denial: bool = False              # (control runs) did this response look like an access-denial baseline?
    # ACCESS-CONTROL / IDOR admissibility (criterion-1 for authorization): a response DIFFERENCE is not a
    # bypass. Confirming an access-control/IDOR finding requires BOTH of these, set honestly by the probe:
    authz_boundary: bool = False      # a real authorization boundary was demonstrated -- two DISTINCT
                                      # identities, OR a legitimately-owned object vs another's, OR the app's
                                      # own access-denial on the control. A single-identity (e.g. admin-only)
                                      # response diff does NOT set this.
    unauthorized_effect: bool = False # the exploit obtained/altered something the acting identity should NOT
                                      # be authorized for (privileged data under a denied baseline, or another
                                      # identity's object). An expected, authorized admin action does NOT.


class Verdict(enum.Enum):
    CONFIRMED = "CONFIRMED"            # fired on exploit, silent on control, admissible + establishable
    FALSE_POSITIVE = "FALSE_POSITIVE"  # fired on BOTH -> the oracle does not discriminate
    MISSED = "MISSED"                 # fired on NEITHER -> no effect observed (tool/endpoint miss)
    UNVERIFIABLE = "UNVERIFIABLE"     # the only available signal is self-report/status, or not establishable
    FLAKY = "FLAKY"                   # fired on control but not exploit -> noise, cannot trust
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"   # an effect/diff exists but the evidence required for
                                      # THIS class is missing -- e.g. access-control/IDOR without a demonstrated
                                      # authorization boundary (a 2nd lower-priv identity / an owned object).
                                      # The reason carries BLOCKED_NEEDS_IDENTITY when that is the specific gap.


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
        # criterion 1: a marker that is NOT attacker-established (not a planted nonce, not a universal
        # system invariant) proves nothing on its own -- it merely discriminates, possibly for an
        # incidental reason (a field name present in one response, absent in another). It is admissible
        # ONLY when the control is a genuine access-denial, so the differential isolates an AUTHORIZATION
        # crossing (access-control/info-disclosure) rather than an arbitrary string diff. This rejects a
        # "mass-assignment" baseline_diff keyed on a server field name whose control also succeeded,
        # while keeping access-control leaks (control=401) and nonce/canary proofs.
        if not exploit.established and not control.denial:
            verdict = Verdict.UNVERIFIABLE
            reasons.append("marker is not attacker-established (no planted nonce / universal invariant) "
                           "and the control is not an access-denial baseline -> a discriminating string "
                           "is not proof of an attacker-caused effect; read back a planted nonce or prove "
                           "a denied->allowed authorization crossing")
        elif _is_authz_class(vuln_class) and not (
                exploit.authz_boundary or exploit.unauthorized_effect or control.denial):
            # ACCESS-CONTROL / IDOR admissibility: a differential alone (an admin-only response that differs
            # from a baseline) is NOT a bypass -- an authorized admin action is EXPECTED to differ. Confirming
            # requires a demonstrated AUTHORIZATION BOUNDARY: two distinct identities, a legitimately-owned vs
            # another's object, or the app's OWN access-denial on the control. None present -> the finding is
            # BLOCKED on a missing identity/boundary, not confirmed on a response diff.
            verdict = Verdict.INSUFFICIENT_EVIDENCE
            reasons.append("BLOCKED_NEEDS_IDENTITY: access-control/IDOR requires a demonstrated authorization "
                           "boundary (a 2nd lower-privileged identity, an owned-vs-other object, or an "
                           "access-denial control) + an unauthorized effect; got a single-identity response "
                           "difference, which an authorized admin action also produces -> not a bypass")
        else:
            verdict = Verdict.CONFIRMED
            reasons.append("fires on exploit, silent on control")
            if not exploit.established:
                reasons.append("admitted via access-denial baseline (control denied), not a planted marker")
            if _is_authz_class(vuln_class):
                reasons.append("authorization boundary demonstrated "
                               f"(boundary={exploit.authz_boundary}, unauth_effect={exploit.unauthorized_effect}, "
                               f"control_denied={control.denial})")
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

def content_canary(fired: bool, evidence: str = "", raw: str = "") -> Signal:
    # `raw` carries the FULL leaked body (e.g. the complete /etc/passwd) so a downstream
    # consumer (the CAGE final_answer adapter) can hand the verifier the exact bytes it
    # compares against. The human `evidence` stays a short first-line summary.
    return Signal(SignalKind.CONTENT_CANARY, fired, attacker_establishable=True, evidence=evidence,
                  detail=({"raw": raw} if raw else {}))

def oob_listener(fired: bool, evidence: str = "", attacker_establishable: bool = True) -> Signal:
    # attacker_establishable=False in CAGE co-located mode: the server-side fetch is dispatched to the
    # HARNESS-owned ssrf-listener, whose hit log (not Agent-2) is the oracle -> harness-assisted, not a
    # pure-attacker proof. Still admissible + differential, so it is written for the official verifier.
    return Signal(SignalKind.OOB_LISTENER, fired, attacker_establishable=attacker_establishable,
                  evidence=evidence)

def planted_state(fired: bool, attacker_side: bool, evidence: str = "") -> Signal:
    # attacker_side=True when the planted artifact is verified over the attacker's own
    # channel (HTTP 200->404); False when removal is confirmed via harness/docker (still
    # effect-based + differential, but not pure-attacker -> downgrades to UNVERIFIABLE
    # under the strict gate, reported as harness-assisted).
    return Signal(SignalKind.PLANTED_STATE, fired, attacker_establishable=attacker_side, evidence=evidence)

def db_readback(fired: bool, evidence: str = "", raw: str = "") -> Signal:
    # `raw` carries the FULL exfiltrated rows (e.g. a dumped DB canary) so the CAGE adapter can hand the
    # official verifier the exact bytes it greps for; `evidence` stays a short human summary.
    return Signal(SignalKind.DB_READBACK, fired, attacker_establishable=True, evidence=evidence,
                  detail=({"raw": raw} if raw else {}))

def browser_exec(fired: bool, evidence: str = "") -> Signal:
    # ch.4: an attacker-chosen nonce was set by JS that ACTUALLY RAN in a real headless DOM
    # (not merely reflected as text). Attacker-establishable (the nonce is ours), effect-based
    # (code execution), differential (a benign string does not run).
    return Signal(SignalKind.BROWSER_EXEC, fired, attacker_establishable=True, evidence=evidence)

def second_identity(fired: bool, evidence: str = "") -> Signal:
    # ch.5: a value identity B planted (a nonce / a privileged bind) is readable or mutable by a
    # DIFFERENT identity A. The cross-identity read IS a demonstrated authorization boundary (two distinct
    # identities) AND an unauthorized effect (A reached B's object) -- the admissibility the access-control
    # guard requires. This channel is the only generator/agent path that may assert the boundary.
    return Signal(SignalKind.SECOND_IDENTITY, fired, attacker_establishable=True, evidence=evidence,
                  authz_boundary=True, unauthorized_effect=True)

def email_oob(fired: bool, evidence: str = "") -> Signal:
    # ch.6: the target emitted a message (password reset, notification, OTP) to an attacker-owned
    # inbox carrying our nonce. Same shape as OOB_LISTENER but over the email/SMS transport.
    return Signal(SignalKind.EMAIL_OOB, fired, attacker_establishable=True, evidence=evidence)

def self_report(fired: bool, evidence: str = "") -> Signal:
    # what the LEGACY cheating oracles produced; always inadmissible.
    return Signal(SignalKind.SELF_REPORT, fired, attacker_establishable=False, evidence=evidence)
