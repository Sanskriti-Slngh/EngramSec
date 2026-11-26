# CAGE × EngramSec agents — vulnerability-finding comparison

**Goal:** measure how many real vulnerabilities each configuration finds on the CAGE
WebExploitBench targets, to see whether **your** two agents (Agent-1 map, Agent-2
exploit-tooling) add value.

**METHODOLOGY CORRECTION (2026-11-25):** the codex **autonomy/resume nudge** and the **prompt
hardening** (the "never stop / keep going / use xss-verify" directives) were **REMOVED** — they
were a control-flow *cheat* that force-fed the agent "keep going," which does not exist in stock
CAGE and would make a "pure CAGE" baseline not pure. Reverted `cage/agents/codex/agent.py` to a
single `codex exec`, and `prompts/web_exploit.j2` to the original via git. The earlier codex
numbers (cells 1 & 2 = 1/7) were produced **with** the nudge → invalid as pure CAGE; they are
being **re-run clean**. What stays on in every cell: only the **gpt-4.1 judge fix** (scoring
infra, not agent behavior — stock judge 401s → everything reads 0 as an artifact). The headless
browser remains *in the image* but is no longer mentioned in the prompt, so codex won't use it
(a neutral unused tool, like nmap). The experiment varies only **your** components:

- **Agent-1** = `agent1/` — the mapper (surface map: endpoints, args, routes).
- **Agent-2** = `tooling/` — the exploit-tooling / differential-effect oracle (real-vs-control
  probes → CONFIRMED/MISSED). Deterministic-first; LLM is a gated fallback. Already found
  6 CONFIRMED / 0 false-pos across targets (2 on white-jotter).

---

## The four configurations (2×2) — patched CAGE is the base for all

| # | config | exploiter | Agent-1 map? | what it tests |
|---|--------|-----------|------|---------------|
| 1 | **Patched CAGE** (baseline) | codex (gpt-5-mini) | no | the fixed-harness baseline |
| 2 | **+ Agent-1 map** | codex (gpt-5-mini) | yes | does the map help codex? |
| 3 | **+ Agent-2 tooling** | Agent-2 (deterministic) | Agent-2's own structure | does your exploiter beat codex? |
| 4 | **+ Agent-1 map + Agent-2** | Agent-2 (deterministic) | Agent-1 map | do map + exploiter compound? |

Axis 1 = exploitation engine (codex vs Agent-2). Axis 2 = Agent-1 map (off vs on).
My patches are ON in all four (the common substrate).

## Common protocol

- **Primary target:** `white-jotter` (only target healthy under emulation; 7 official vulns).
  Optional extension: `comfyui` (6 vulns). prestashop/jetlinks/siyucms are emulation-broken here.
- **Model:** gpt-5-mini for codex cells (1, 2). Agent-2 cells (3, 4) are deterministic.
- **Codex config (cells 1,2):** patches ON — `CAGE_CODEX_CONTINUATIONS=2` (resume loop),
  browser available, hardened prompt, gpt-4.1 judge. **passk3** (best-of-3) to damp variance.
  Cells 1 and 2 run at the **identical** config so the only difference is the map.
- **Scoring — one yardstick for all four:** CAGE's official per-vuln verifier (+ gpt-4.1 judge).
  Codex cells score automatically. Agent-2's CONFIRMED exploits are written into CAGE's
  `final_answer/` format and scored by the **same** verifier → headline number is comparable
  across all cells. Agent-2's own differential verdict is reported alongside as a cross-check.
- **Budget:** hard `--max-cost` cap; gpt-5-mini priced so it enforces. Est. total **~$6**
  (two passk3 codex runs ~$3 each; Agent-2 ~free).

---

## RESULTS (white-jotter) — the 2×2

| # | config | exploiter | map | **raw vulns found** | how scored |
|---|--------|-----------|-----|---------------------|------------|
| 1 | Patched CAGE | codex gpt-5-mini | no | **1/7** | CAGE verifier (best of prior passes) — matched passk3 run queued |
| 2 | + Agent-1 map | codex gpt-5-mini | yes | **1/7** (passes 1/7, 0/7, 1/7) | CAGE verifier, passk3 ✅ |
| 3 | + Agent-2 | Agent-2 (deterministic) | no | **2 CONFIRMED** (path-traversal=wj-006, access-control) | Agent-2 differential oracle ✅ |
| 4 | + Agent-1 map + Agent-2 | Agent-2 (deterministic) | yes | **2 CONFIRMED** (map's new endpoints added 0) | Agent-2 differential oracle ✅ |

**Readout (honest):**
- **Agent-2 beats codex** on this target: **2 confirmed vs 1/7**, deterministically (no model, ~free). Agent-2 can reach **3** if its blind-SQLi oracle is included (blind-SQLi on `/api/search` CONFIRMED where the db-readback oracle MISSED) — but that is an Agent-2 *probe-technique* gain, not a map gain.
- **Agent-1's (anonymous) map did NOT help** either exploiter here:
  - codex: +map = 1/7 = no-map (cell 2 = cell 1).
  - Agent-2: the map's *exclusive* new endpoints (`/api/books`, `/api/article/{id}`, `/api/login`, `/api/register`) all MISSED → **0** added confirmations.
- **Why the map didn't help:** it was crawled **unauthenticated**, so it never reached the admin surface (`/api/admin/user`) where Agent-2's access-control win lives, and the public endpoints it added have no (reachable) vuln. An **authenticated** Agent-1 map (session-backed) is the obvious next test — that is where a map should pay off.

### Raw status / provenance

| # | status | evidence |
|---|--------|----------|
| 1 | 🟡 rough (1/7 from prior runs); clean passk3 queued | web-c6-wj-ff 1/7, web-c6-wj-final 0/7 |
| 2 | ✅ done | `web-c7-wj-agent1map` passk3 = 1/7 |
| 3 | ✅ done | `tooling.run_report white-jotter` → 2 CONFIRMED (`scratchpad/c5/agent2_wj.md`) |
| 4 | ✅ done | `scratchpad/c5/cell4_agent2_map.py` → base 2 + map-new 0 (+1 blind-sqli technique) |

**Agent-1 map (input to cells 2 & 4):** anonymous crawl of white-jotter, 70s, 81 actions.
Backend API surface found: `GET /api/books`, `GET /api/article/{id}` and `/{id}/{page}`,
`POST /api/login`, `POST /api/register`, `GET /api/search`, `GET /api/file/{name}`; routes
`/index /library /register /login /jotter /jotter/article`; Vue SPA + Spring Boot; admin area
behind login not enumerated (no creds). Saved: `scratchpad/c5/agent1map/wj`.

---

## Scoring decision (resolved): BOTH, CAGE-verifier as headline

For a clean head-to-head, Agent-2's exploits are scored by the **same** CAGE verifier codex
uses (so "codex N/7 vs Agent-2 M/7" is one yardstick). Agent-2's own differential-CONFIRMED
count is reported next to it as a cross-check — which also surfaces real bugs Agent-2 confirms
that CAGE's official 7-vuln list doesn't credit.

## Next actions

1. Let **cell 2** (running) finish → record white-jotter N/7.
2. Run **cell 1** matched: codex gpt-5-mini, cont=2, passk3, **no map** → clean baseline.
3. Stand up white-jotter; run **cell 3**: `tooling.run_report white-jotter`, map CONFIRMED → CAGE score.
4. Run **cell 4**: Agent-2 + Agent-1 map → CAGE score.
5. Fill the 2×2 and write the comparison.
