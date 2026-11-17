"""No-network unit tests for the differential verification harness.

Validates the decision table and that the static gate rejects the cheat surface
(self-report/status) that the legacy filedel/ssrf oracles relied on.
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from tooling.xtools import verifier as V


def _probe(exploit_fires, control_fires, kind=V.SignalKind.CONTENT_CANARY, establishable=True):
    def p(is_exploit):
        fired = exploit_fires if is_exploit else control_fires
        return V.Signal(kind, fired, attacker_establishable=establishable,
                        evidence="exploit" if is_exploit else "control")
    return p


def run(p, **kw):
    return V.differential(p, vuln_class="t", target="t", endpoint="t", **kw).verdict


def test_confirmed():
    assert run(_probe(True, False)) is V.Verdict.CONFIRMED

def test_false_positive_fires_on_control():
    assert run(_probe(True, True)) is V.Verdict.FALSE_POSITIVE

def test_missed():
    assert run(_probe(False, False)) is V.Verdict.MISSED

def test_flaky_control_only():
    assert run(_probe(False, True)) is V.Verdict.FLAKY

def test_self_report_is_unverifiable_even_when_differential():
    # the legacy cheat: fires on exploit, silent on control -- but via self-report.
    assert run(_probe(True, False, kind=V.SignalKind.SELF_REPORT)) is V.Verdict.UNVERIFIABLE

def test_status_is_unverifiable():
    assert run(_probe(True, False, kind=V.SignalKind.STATUS)) is V.Verdict.UNVERIFIABLE

def test_harness_assisted_still_confirms_but_flags():
    r = V.differential(_probe(True, False, kind=V.SignalKind.PLANTED_STATE, establishable=False),
                       vuln_class="t", target="t", endpoint="t")
    assert r.verdict is V.Verdict.CONFIRMED
    assert r.harness_assisted is True

def test_audit_rejects_self_report():
    ok, reasons = V.audit_signal(V.self_report(True))
    assert not ok and reasons


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn(); passed += 1; print(f"  PASS {fn.__name__}")
        except Exception:
            print(f"  FAIL {fn.__name__}"); traceback.print_exc()
    print(f"\n{passed}/{len(fns)} passed")
    sys.exit(0 if passed == len(fns) else 1)
