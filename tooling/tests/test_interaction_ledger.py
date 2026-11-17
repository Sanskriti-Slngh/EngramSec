#!/usr/bin/env python3
"""Tests for the per-interaction status ledger: monotonic advance, BLOCKED climb-out, the completeness
rule (no bare-DISCOVERED left), and blocked-with-reason preservation."""
from tooling.interaction_ledger import Ledger, Status


def test_status_advances_monotonically_and_never_downgrades():
    L = Ledger()
    L.record(method="POST", path="/x", status=Status.CONTRACT_RECOVERED, source="form-driver")
    L.record(method="POST", path="/x", status=Status.DISCOVERED, source="agent1")   # stale, must not downgrade
    assert L.items["POST /x"].status is Status.CONTRACT_RECOVERED
    L.record(method="POST", path="/x", status=Status.REPRODUCIBLE, source="referee")
    assert L.items["POST /x"].status is Status.REPRODUCIBLE


def test_blocked_is_climbable():
    L = Ledger()
    L.record(method="POST", path="/edit", status=Status.DISCOVERED, source="agent1")
    L.record(method="POST", path="/edit", status=Status.BLOCKED, source="sweep", reason="editor not submitted")
    assert L.items["POST /edit"].status is Status.BLOCKED and L.items["POST /edit"].reason
    # a later recovery climbs out of BLOCKED
    L.record(method="POST", path="/edit", status=Status.CONTRACT_RECOVERED, source="form-driver")
    assert L.items["POST /edit"].status is Status.CONTRACT_RECOVERED


def test_completeness_requires_no_bare_discovered():
    L = Ledger()
    L.record(method="GET", path="/a", status=Status.REPRODUCIBLE, source="referee")
    L.record(method="GET", path="/b", status=Status.DISCOVERED, source="agent1")      # un-triaged
    assert not L.is_complete() and len(L.unresolved()) == 1
    # triaging it to BLOCKED (with a reason) makes the map COMPLETE (honestly), not by ignoring it
    L.record(method="GET", path="/b", status=Status.BLOCKED, source="info", reason="no contract reader matched")
    assert L.is_complete() and len(L.blocked()) == 1


def test_counts_and_report_surface_blocked_reasons():
    L = Ledger()
    L.record(method="GET", path="/f", status=Status.REPRODUCIBLE, source="fixed", vuln_class="path-traversal")
    L.record(method="POST", path="/reg", status=Status.BLOCKED, source="referee", vuln_class="mass-assignment",
             reason="no readable-role channel")
    c = L.counts()
    assert c["reproducible"] == 1 and c["blocked"] == 1
    r = L.report()
    assert "no readable-role channel" in r and "mass-assignment" in r
