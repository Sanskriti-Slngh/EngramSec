# tooling/ — generalized exploit tooling + differential-oracle verification

The "Agent 2" half of the pipeline: given Agent 1's map, run general exploit tools whose
findings are trustworthy because the oracle is **differential** (fires on the real payload,
silent on a benign control) and **effect-based** (never the server's self-reported success).

See `reports/TOOLING_REPORT.md` for the method writeup and the live CAGE results.

## Modules

| file | role |
|---|---|
| `xtools/verifier.py` | the harness: `Signal`/`Verdict` + `differential()` runner + static gate |
| `xtools/listener.py` | attacker-controlled out-of-band HTTP listener (the SSRF signal) |
| `xtools/probes.py` | per-class attacker-establishable oracles (structure passed in from the map) |
| `xtools/playbook.py` | oracle recipes per class (positive + control + proof signal) |
| `tool_agent.py` | long-tail fallback: generate → static-gate → differential-run loop |
| `run_report.py` | driver: runs every applicable probe per target, writes the results table |
| `xtools/traversal.py`, `sqli.py`, `aclbypass.py`, `massassign.py`, `storedxss.py` | legit CLI tools |
| `xtools/ssrf.py`, `filedel.py` | **rebuilt** CLIs (were self-report cheats; now OOB / planted-state) |
| `xtools/.legacy/` | the original cheating oracles, kept for the before/after contrast |

## Design rule

An oracle never returns a verdict. It returns a `Signal` — the harness decides CONFIRMED only
when the signal is admissible (not status/self-report), fires on the exploit, and stays silent
on the control. A *differential self-report* is still UNVERIFIABLE. This is what breaks the
"fires on a 200 = vuln" circularity.

## Run

```bash
.venv/bin/python -m tooling.run_report siyucms white-jotter comfyui --md tooling/reports/differential_oracle_results.md
.venv/bin/python tooling/tests/test_verifier.py
```
