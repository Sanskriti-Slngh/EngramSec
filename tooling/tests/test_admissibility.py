#!/usr/bin/env python3
"""Marker-admissibility (criterion 1) regression tests.

A marker-based differential is admissible for CONFIRMED only when the marker is ATTACKER-ESTABLISHED
-- a planted {nonce} or a universal system invariant (root:x:0:0) -- OR the control is a genuine
access-denial baseline (so the differential isolates an authorization crossing, not an incidental
string diff). This closes the gap where a 'mass-assignment' baseline_diff keyed on a server field
name ('username') passed although both exploit and control succeeded.
"""
from tooling.xtools import verifier as V


def _probe(exploit_body, control_body, marker_tmpl):
    def p(is_exploit):
        body = exploit_body if is_exploit else control_body
        marker = marker_tmpl.replace("{nonce}", "N0NCE")
        s = V.Signal(V.SignalKind.BASELINE_DIFF, bool(marker in body), True)
        s.established = V.marker_established(marker_tmpl)
        if not is_exploit:
            s.denial = V.looks_denied(body)
        return s
    return p


def _verdict(exploit, control, marker, vc="x"):
    return V.differential(_probe(exploit, control, marker), vuln_class=vc, target="t", endpoint="/e").verdict


def test_server_field_marker_both_succeed_is_unverifiable():
    # the mass-assignment artifact: marker is a server field name, control ALSO succeeded
    assert _verdict('{"username":"x","roles":[1]}', '{"code":200,"result":"ok"}', '"username"') is V.Verdict.UNVERIFIABLE


def test_server_field_marker_with_denied_control_confirms():
    # access-control / info-disclosure: same marker, but the control is a real 401 denial
    assert _verdict('{"username":"admin"}', '{"code":401,"message":"unauthorized"}', '"username"') is V.Verdict.CONFIRMED


def test_server_field_marker_with_empty_control_is_unverifiable():
    # an EMPTY control is NOT a denial baseline (indistinguishable from an incidental empty response),
    # so a non-established marker cannot confirm against it -- this was the authed-vs-anon / mass-assign
    # false-positive loophole.
    assert _verdict('{"username":"admin"}', '', '"username"') is V.Verdict.UNVERIFIABLE


def test_server_field_marker_with_explicit_denial_confirms():
    assert _verdict('{"username":"admin"}', '{"code":403,"message":"forbidden"}', '"username"') is V.Verdict.CONFIRMED


def test_planted_nonce_marker_confirms_regardless_of_control():
    assert _verdict("value=N0NCE here", "value= absent", "{nonce}") is V.Verdict.CONFIRMED


def test_universal_canary_confirms():
    assert _verdict("root:x:0:0:root:/root", "no canary here", "root:x:0:0") is V.Verdict.CONFIRMED


def test_marker_established_helper():
    assert V.marker_established("{nonce}") and V.marker_established("root:x:0:0")
    assert not V.marker_established('"username"') and not V.marker_established("success")


def test_looks_denied_helper():
    assert V.looks_denied('{"code":403,"message":"forbidden"}') and V.looks_denied("401 Unauthorized")
    assert not V.looks_denied("")                       # empty is NOT a denial (ambiguous)
    assert not V.looks_denied('{"code":200,"result":"注册成功"}')
