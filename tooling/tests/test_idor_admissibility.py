"""ACCESS-CONTROL / IDOR admissibility (tooling/xtools/verifier.py:differential).

A response DIFFERENCE is not a bypass. Confirming an access-control / IDOR finding requires a demonstrated
AUTHORIZATION BOUNDARY (two distinct identities, an owned-vs-other object, or the app's own access-denial on
the control) AND an unauthorized effect. These tests pin:
  * an admin-only / single-identity response difference is NOT confirmed as IDOR -> INSUFFICIENT_EVIDENCE
    (BLOCKED_NEEDS_IDENTITY) -- the regression the task requires (authorized admin actions not mislabelled);
  * a genuine cross-identity read (SECOND_IDENTITY) IS confirmed;
  * a denied->allowed unauth path-confusion bypass (denial baseline) IS confirmed;
  * a NON-authz class (xss) with a planted nonce is unaffected (no collateral regression).
Hermetic: hand-built Signals, no network.
"""
from __future__ import annotations

from tooling.xtools import verifier as V


def _probe(exploit_sig: V.Signal, control_sig: V.Signal) -> V.Probe:
    return lambda is_exploit: exploit_sig if is_exploit else control_sig


def _run(exploit_sig, control_sig, vuln_class):
    return V.differential(_probe(exploit_sig, control_sig), vuln_class=vuln_class,
                          target="t", endpoint="/e")


def test_single_identity_admin_response_diff_is_blocked_needs_identity():
    # admin-session nonce present after write, absent on control -> a response difference, NOT a cross-identity
    # bypass (an authorized admin editing user info produces exactly this). established=True used to force
    # CONFIRMED; now, with no authz boundary, it is INSUFFICIENT_EVIDENCE.
    exploit = V.Signal(V.SignalKind.BASELINE_DIFF, True, True, "marker present", established=True)
    control = V.Signal(V.SignalKind.BASELINE_DIFF, False, True, "control", denial=False)
    r = _run(exploit, control, "access-control")
    assert r.verdict is V.Verdict.INSUFFICIENT_EVIDENCE, r.reasons
    assert any("BLOCKED_NEEDS_IDENTITY" in x for x in r.reasons)


def test_idor_class_also_blocked_without_boundary():
    exploit = V.Signal(V.SignalKind.BASELINE_DIFF, True, True, "id=2 record returned", established=True)
    control = V.Signal(V.SignalKind.BASELINE_DIFF, False, True, "id=1 own record")
    assert _run(exploit, control, "idor").verdict is V.Verdict.INSUFFICIENT_EVIDENCE


def test_second_identity_cross_read_confirms():
    # identity A read a value identity B planted -> a real authorization boundary + unauthorized effect.
    exploit = V.second_identity(True, "identity A read B's nonce")
    control = V.second_identity(False, "A reads own object")
    r = _run(exploit, control, "access-control")
    assert r.verdict is V.Verdict.CONFIRMED, r.reasons
    assert any("authorization boundary demonstrated" in x for x in r.reasons)


def test_denied_baseline_unauth_bypass_confirms():
    # a path-confusion bypass: the plain path is DENIED (401/403), a trick returns privileged data.
    exploit = V.Signal(V.SignalKind.BASELINE_DIFF, True, True, "trick leaked data",
                       authz_boundary=True, unauthorized_effect=True)
    control = V.Signal(V.SignalKind.BASELINE_DIFF, False, True, "plain path 403", denial=True)
    assert _run(exploit, control, "access-control").verdict is V.Verdict.CONFIRMED


def test_authorized_admin_action_firing_on_both_is_not_idor():
    # an authorized action that produces the same effect for the benign control too -> never a bypass.
    exploit = V.Signal(V.SignalKind.BASELINE_DIFF, True, True, "ok", established=True)
    control = V.Signal(V.SignalKind.BASELINE_DIFF, True, True, "ok too")
    assert _run(exploit, control, "access-control").verdict is V.Verdict.FALSE_POSITIVE


def test_non_authz_class_with_nonce_still_confirms():
    # the guard must not touch other classes: a planted-nonce XSS/stored proof confirms as before.
    exploit = V.Signal(V.SignalKind.BROWSER_EXEC, True, True, "nonce executed", established=True)
    control = V.Signal(V.SignalKind.BROWSER_EXEC, False, True, "benign")
    assert _run(exploit, control, "xss").verdict is V.Verdict.CONFIRMED
