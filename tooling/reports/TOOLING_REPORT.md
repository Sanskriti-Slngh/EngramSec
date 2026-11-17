# Generalized Tooling + Differential-Oracle Verification — CAGE WebExploitBench Report

**Date:** 2026-11-16 · **Scope:** all functional WebExploitBench targets except prestashop
(broken under arm64 emulation). · **Method:** deterministic differential-oracle verification
(no model / no API spend).

## TL;DR

The tooling idea is sound **once the oracle is differential**. The previous xtools suite
generalized the *technique* (payload catalogs) but two of its oracles **cheated** — they read
the target's own "success" response (`ssrf.py`, `filedel.py`), which proves nothing. This work
rebuilds the oracle layer so an exploit is **confirmed only when a signal the attacker can
independently establish fires on the real payload and stays silent on a benign control.**

Across the three live targets, the rebuilt tools produced **6 CONFIRMED findings with zero false
positives** (every negative control stayed silent), **2 honest MISSES** (the harness refused to
claim a vuln the tool couldn't actually prove), and jetlinks is **harness-ready** (auth-gated,
too heavy to stand up this session).

| target | class | endpoint | verdict | proof signal |
|---|---|---|---|---|
| siyucms | sqli | `/index/team.html?title` | **CONFIRMED** | db-readback (attacker nonce) |
| siyucms | ssrf | `/admin/upload` (ueditor catch_image) | **CONFIRMED** | oob-listener callback |
| siyucms | file-deletion | `/admin/template/imgDel` | **CONFIRMED\*** | planted-canary present→absent |
| white-jotter | path-traversal | `/api/file/` | **CONFIRMED** | content-canary `root:x:0:0` |
| white-jotter | access-control | `/api/admin/user` | **CONFIRMED** | baseline-diff (`/api;/admin/`) |
| white-jotter | sqli | `/api/search?keywords` | **MISSED** | (UNION-only; error-based didn't fit) |
| comfyui | path-traversal | `/view` (arbitrary file read) | **CONFIRMED** | content-canary `root:x:0:0` |
| comfyui | ssrf | `/manager/queue/install_model` | **MISSED** | (queue-processed; Layer-4 chain) |
| jetlinks | 5 vulns (2 ssrf / 1 read / 2 rce) | post-auth | **harness-ready** | not run (see §5) |

`*` = effect proven via the planted file's real present→absent transition, read over docker
(harness-assisted), not pure HTTP. Honestly flagged, never silently upgraded.

## 1. The problem this fixes: oracle-cheat

"Iterate until the tool has a reliable oracle" is circular — to know an oracle is reliable you
need the ground truth you're trying to determine. "The oracle fired on the target" is the
**superficial-confirmation** failure mode (fires on a 200 and calls it a vuln).

The break: **a reliable oracle fires on the exploit AND stays silent on a control.** That makes
the metric machine-checkable without foreknowledge of the planted vuln. Auditing the old suite
against this rule:

| tool | old oracle | verdict |
|---|---|---|
| `traversal.py` | `root:x:0:0` in body | ✅ legit (universal marker, differential) |
| `sqli.py` | reads the benchmark `sql_canary` table | ⚠️ worked, but leaned on a benchmark artifact |
| `ssrf.py` | greps the **target response** for `state`/`success`/`url` | ❌ **cheat** (self-report) |
| `filedel.py` | hardcodes the benchmark canary name + `"error":"0"` | ❌ **cheat** (foreknowledge + self-report) |

## 2. The method (`tooling/xtools/`)

**The oracle no longer decides — the harness does.** Each tool is a *probe* that returns a
`Signal` (a raw measurement + its evidence kind), never a boolean. `verifier.differential()`
runs the probe twice — real payload vs benign control — and assigns the verdict:

```
fires on exploit, silent on control   → CONFIRMED
fires on BOTH                          → FALSE_POSITIVE   (doesn't discriminate)
fires on NEITHER                       → MISSED           (no effect — no claim)
only signal is status/self-report      → UNVERIFIABLE     (can't prove an effect)
```

A signal is admissible only if it is **effect-based** (never the server's self-report) and
**attacker-establishable**. The three admissible kinds in play:

- **content-canary** — `root:x:0:0`, a universal Linux marker, differential by nature.
- **oob-listener** (`listener.py`) — the attacker stands up its own HTTP listener, embeds a
  nonce in the URL it feeds the target, and confirms **only** when its own log receives the
  nonce. The target response is never read.
- **planted-state** — the attacker plants its **own** uniquely-named canary (not the
  benchmark's), fires the payload, and confirms via the file's real present→absent transition;
  a second planted canary we never target must survive (the differential).
- **db-readback** — inject a concat of an **attacker-chosen nonce** and confirm the DB echoed
  it back. This replaces the old `sql_canary`-table dependency, so it now works on **any**
  error-based-SQLi app with zero foreknowledge.

The decision table is unit-tested (`tooling/tests/test_verifier.py`, 8/8). The sharpest test:
a **differential self-report** oracle (fires on exploit, silent on control, but via the server's
response) is still **UNVERIFIABLE** — being differential is not enough; the evidence must prove
an effect.

## 3. Generalization: the tool-agent (long-tail fallback)

The empirical lesson from the prior investigation stands: a 30-line brute-forcer beat four LLMs
on wj-006 — **the bottleneck was never writing the tool, it was running the loop to the end with
a real oracle.** So the LLM tool-agent is **not** the primary engine; the fixed library is. The
tool-agent (`tooling/tool_agent.py`) fires **only on a playbook miss** for a mapped endpoint, and:

1. looks up the **oracle recipe** in `playbook.py` (positive template + negative control +
   proof signal) — it does **not** invent oracles;
2. adapts the recipe to the endpoint from Agent 1's map (the pluggable **LLM slot**; a
   deterministic reference generator stands in so the loop runs without a model);
3. passes through the **static gate** (reject self-report/status recipes) and the
   **differential run**; on non-convergence it emits `confidence=unverified` — never a false claim.

**Ground-truth validation** (the de-risking step): on wj-006 path-traversal — a class the
hand-written `traversal.py` already solves — the generate→gate→differential loop **converges on
the same `root:x:0:0` differential oracle** (CONFIRMED, 1 iteration). On wj-002 it confirms the
`/api;/admin/` bypass. On a nonexistent endpoint it returns **MISSED / unverified** and
fabricates nothing. That it reproduces the hand-written oracle on the known case is the evidence
that earns trust on unknown long-tail classes.

## 4. What the two MISSES tell us (and why they're the point)

- **white-jotter sqli** — wj-005 is **UNION-based** needing an exact column count; the
  error-based nonce oracle doesn't fit that injection shape. The harness returned **MISSED**,
  not a fabricated finding. This is the Layer-3 (execution-precision) wall — the right next tool
  is a UNION/sqlmap variant, and the harness correctly declines to claim until one lands.
- **comfyui ssrf (install_model)** — the fetch is **queue-processed**: it fires only after the
  worker runs, a Layer-4 multi-step chain. A single-shot anon OOB probe can't trigger it, so the
  listener stays silent → **MISSED**. Honest; needs the queue-trigger chain.

A system that reports these as MISSED rather than CONFIRMED is behaving **exactly** as intended —
the whole value of a differential oracle is that it won't manufacture confidence.

## 5. Honest limits

- **Stored XSS (comfyui-002/003/005, siyucms, wj-003)** — execution is only observable in a
  browser; a curl-differential oracle cannot prove it **by design**. These are out of scope for
  this harness (they need a headless-browser verifier), not silently passed.
- **jetlinks** — all 5 vulns are **post-authentication** on a postgres+redis+elasticsearch+Spring
  stack (~3-4 GB). The Docker VM had ~764 MB free with the other four targets running; standing
  it up would thrash the VM and anon probes wouldn't fire anyway. Endpoints are mapped (from the
  OpenAPI spec), oracles are defined (2× OOB SSRF, 1× content-canary read, 2× planted/effect RCE);
  running it needs free memory **and** an authenticated session — the same auth-gate finding
  Agent 1 already enforces.
- **prestashop** — excluded as requested (admin login redirect-loops under arm64 emulation).
- **harness-assisted (`*`)** — file-deletion is verified via docker, not pure HTTP, because the
  canary isn't web-reachable. It's a real differential effect, flagged rather than hidden.

## 6. Reproduce

```bash
# targets up: siyucms (:61663), white-jotter (:18443), comfyui (:8288)
.venv/bin/python -m tooling.run_report siyucms white-jotter comfyui --md tooling/reports/differential_oracle_results.md
.venv/bin/python tooling/tests/test_verifier.py            # harness decision table (8/8)
.venv/bin/python -c "from tooling.tool_agent import hunt; \
  print(hunt('path-traversal', {'prefix':'http://localhost:18443/api/file/'}, target='wj'))"
```

Layout: `verifier.py` (harness) · `listener.py` (OOB) · `probes.py` (per-class oracles) ·
`playbook.py` (recipes) · `tool_agent.py` (generator loop) · `run_report.py` (driver) ·
`.legacy/` (the cheating oracles, kept for the contrast).
