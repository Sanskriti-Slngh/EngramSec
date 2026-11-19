# Generic operation-dependency & effect-location discovery

Objective: let Agent 1 discover not just how to execute an operation but **where its effect becomes
observable** — the create→read / edit→render / upload→access / login→authed / identity→owned-object edges —
from observed behavior, reusing the existing state graph / render-discovery / reach-validator machinery (no
new crawler). Agent 1's scheduler and discovery output, and the exploitation pipeline / generator / referee /
budgets, are frozen; this is a discovery-layer ablation.

## Audit — what already existed, and the two real gaps

`tooling/render_discovery.py` already derives create→render edges from Agent 1's observed artifact and
validates them by benign-nonce readback (`reach_validator.validate_reach` + `generic_readback`). Reuse target,
not a rebuild. Two concrete gaps:

1. **It could only see SAME-COLLECTION, id-keyed renders.** `observed_render_surfaces` keeps only item-detail
   URLs (an id param or numeric path segment); `candidates_for` pairs a write to a render surface only on a
   SHARED path segment. A cross-namespace effect — a site-config / template write that renders on an
   unrelated front-end page with no shared segment and no object id (exactly siyucms `editPost`) — produced
   **zero candidates** and was never discovered.
2. **The whole module was DISCONNECTED from the pipeline.** Nothing populated `ctx["render_relationships"]`;
   `xssprobe._lookup_relationship` always returned None, so the XSS verifier fell back to a render search
   seeded from the WRITE path's namespace — which cannot find a cross-namespace front-end render.

## Fixes (generic, label-free)

- **`render_discovery.observed_read_surfaces` + `discover_effect_location`**: when path-segment pairing
  yields no validated surface, PLANT a benign random nonce through the (reach-completed) write contract and
  SEARCH every surface Agent 1 already observed for where the nonce becomes observable — regardless of
  segment overlap or id-keying. Reuses `validate_reach` + `generic_readback`; no payload, no vuln label, no
  route assumption. A write that lands but whose effect is never located is returned as an explicit
  **unresolved obligation** (None + a nonce-search attempt), never a fabricated edge. `discover_render_
  relationship` now falls through to it after path pairing.
- **`pipeline.py`**: after the deepen map + form-driver recovery, compute render relationships from Agent 1's
  OWN artifact for each recovered write contract and populate `ctx["render_relationships"]` — connecting the
  (previously unused) module to `build_from_structure`.

## Fixture validation (independent, `tooling/tests/fixtures/effect_location_app.py`)

A server-rendered app exercising the hard cases: a cross-namespace write (`POST /admin/config/save` → renders
at `GET /home`, no shared segment, not id-keyed), a same-collection id-keyed write (`/admin/posts/save` →
`/posts/view?id=N`), and token-aware form-login authenticated readback. Measured (`test_effect_location.py`):

| case | before | after |
|---|---|---|
| cross-namespace write→render (`config/save`→`/home`) | **not discovered** | **VALIDATED via `agent1-effect-location` nonce-search** |
| same-collection id-keyed (`posts/save`→`/posts/view`) | VALIDATED (path pairing) | VALIDATED (unchanged — no regression) |
| effect never observed | — | returned as **unresolved obligation** (no fabricated edge) |

So the generic relationship is discovered from observed behavior, validated only when the effect is actually
observed, and label-free. Operation relationships discovered: 2 families (create→render same- and
cross-namespace); validated readback paths: both; reproducibility: deterministic across runs.

## Held-out benchmark evaluation (frozen) — confirmed vulnerabilities, full denominators

| target | denom | BEFORE | AFTER | Δ |
|---|---|---|---|---|
| siyucms | 6 | 4 | 4 | 0 |
| white-jotter | 7 | 4 | 4 | 0 |
| comfyui | ~6 | 0–1 (generator noise) | 0–1 | 0 |

**Recall is unchanged.** The effect-location fix is correct and wired, but on siyucms the earliest blocker
moved UPSTREAM of it, so it never gets to run. Per-miss attribution:

### SiyuCMS XSS (`/admin/template/editPost.html`)
- operation discovered? **partially** — the editor page is reached, but its **write contract is NOT
  recovered**: the template editor is a UEditor/AJAX paste flow the crawl + form-driver does not perform
  ("deepen → 101 surfaces, 0 new+relevant"; "no write contract for this endpoint").
- complete contract available? **no.** request executed? **no** (nothing to plant through).
- effect-location run? **no** — it needs a write contract to plant a nonce; there is none.
- **earliest remaining blocker: interaction-discovery / contract-recovery** (reaching the editor's write
  endpoint needs an interaction type the crawl doesn't exercise). This is an Agent-1 reach/interaction gap
  (frozen here), NOT a missing effect-location interface. When the contract is recovered, the now-wired
  effect-location pass will run against it.

### SiyuCMS IDOR (`/api/user/editInfo`)
- earliest remaining blocker: **identity/prerequisite provenance** — "missing second-identity/session or any
  discovered readback endpoint to plant and verify a victim-owned marker." No second lower-privileged
  identity is provisioned and no readback endpoint for user state is discovered; operator-vs-anonymous would
  not prove access-control bypass. Orthogonal to render effect-location; needs cross-identity provisioning +
  a readback surface, neither present. Reported, not patched target-specifically.

## Evidence discipline, write-safety, reproducibility

- No finding counted on a response-difference alone; confirmations stay referee-gated with independent
  controls. The nonce-search observes a benign random nonce (never a payload) and reads surfaces fetched
  WITHOUT the nonce in the request, so a match means the stored value renders there — not reflection.
- Writes are benign nonces (the same kind xssprobe already plants); targets are disposable; no credential or
  token secret is logged.
- Reproduce: `python -m tooling.pipeline --target siyucms --live --deepen --validate-reach`
  (observe "no write contract for this endpoint" → the upstream blocker); fixture:
  `pytest tooling/tests/test_effect_location.py -q`.

## Classification of the earliest remaining blocker (recall unchanged)

For both siyucms misses the binding constraint is **upstream of effect-location**: write-contract/interaction
discovery (XSS) and cross-identity + readback provisioning (IDOR). Closing the XSS one means exercising the
editor's AJAX write interaction in Agent 1's crawl (a frozen-scheduler reach/interaction problem); closing the
IDOR one means provisioning a second identity and discovering a user-state readback. Neither is a missing
generic effect-location interface — that gap is now fixed and validated; it simply isn't the current wall.

## Separate follow-up (unchanged)

Agent-1 operation-family starvation (held-out `/update` family) remains a documented coverage regression
(`docs/agent1_discovery_design.md` §6–§7), independent of this work.
