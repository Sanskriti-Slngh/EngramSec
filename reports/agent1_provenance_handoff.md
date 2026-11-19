# Provenance audit of the SiyuCMS editPost contract — where it disappeared, and the handoff fixes

Objective: establish precisely where the dynamic-editor execution contract disappears, then fix the earliest
demonstrated general failure — WITHOUT assuming it is a missing browser interaction. Agent 1's scheduler,
the verification tooling and model budgets are frozen.

## Phase 1 — End-to-end provenance (the finding overturns the prior assumption)

Tracing `editPost` through the actual deepen artifacts (`agent1/outputs/siyucms/run.json`):

| transition | occurred? | evidence |
|---|---|---|
| observed browser state | yes, but WRONG zone | `config.start_url = http://localhost:61663` (the **front-end root**); its 99 links are all `/index/*` catalog pages, **no link to `/admin`** |
| discovered `editPost` control | **NO** | map had **2 distinct observed URLs** (`/`, a `.rar`), **0 `/admin` pages**; `editPost` appeared **only in the deepen focus-query text** ("fill and submit the editPost form"), never as a control/form/request |
| ... everything downstream | n/a | nothing to execute |

**Earliest proven blocker: `HANDOFF_FAILED` — not a missing interaction.** The authenticated crawl was
started at the public root, which has no path into `/admin`, so it explored the catalog and never observed
any admin editor. This reconciles "earlier editPost observations" (those came from runs seeded at
`/admin/Index/index.html`) with "zero recovered editPost contracts" (the deepen seeds at `base`). Per Phase 1,
I stopped attributing the failure to the editor-interaction layer once this earlier prerequisite was shown
missing.

## Phase 2 — The smallest general fixes (handoff, not a new crawler)

1. **Auth-zone entry** (`pipeline.py:_auth_entry` + `deepen_bridge.agent1_map(start_url=…)`): when handed an
   authenticated session, start the crawl INSIDE the authed zone, derived GENERICALLY from the login page
   (drop the login component, keep its enclosing namespace: `/admin/login/index.html → /admin`); a
   client-routed SPA (no login page) keeps `base`. No target path, framework or label is hardcoded.
2. **Observed-forms → recovered contracts** (`_try_deepen`): feed the write contracts Agent 1 ALREADY
   OBSERVED (`render_discovery._observed_forms`) into the deepen recovered set, case-insensitively deduped
   against form-driver's. form_driver re-DRIVES pages and misses these — a case-variant controller name
   (`/admin/Template` vs the configured `/admin/template`) and a dynamic editor whose submit it can't replay
   — yet the map already holds the complete POST contract. This makes an OBSERVED form reliably become a
   usable contract (the task's core objective), reusing existing code (no new contract system).

## Measured effect (frozen scheduler; before = commit `eb544eb`, after = these fixes)

| metric (siyucms deepen) | before | after |
|---|---|---|
| distinct observed URLs | 2 | 26 obs / 5 admin URLs |
| `/admin/template` reached | no | **yes** (editor links + `editPost` forms) |
| editPost write contract captured in map | no | **yes** — `POST /admin/Template/editPost.html` fields=[filename,type,content,file] |
| editPost contract reaches the verifier | no | **yes** — "form-driver recovered … POST /admin/Template/editPost.html" |
| partial contracts (ledger) | 1 | 7 |
| deepen "new+relevant surfaces" | 0 | 4 |

So **workflow DISCOVERY improved and is non-regressing** (white-jotter held at 4/7 across runs). The fixes
are measured, tested (`tooling/tests/test_auth_zone_entry.py`, reuse of `test_effect_location.py`), and
label-free.

## Phase 4 — SiyuCMS XSS, step by step (frozen)

1. editor control observed? **YES** (after the auth-zone fix — template edit links + the editPost form).
2. action executed / form observed? **YES** — the POST contract is in the map.
3. write request captured? **YES** — `POST /admin/Template/editPost.html` with its fields.
4. complete contract recovered? **YES** — now reaches the retry via the observed-forms merge.
5. benign write succeeded? **partial** — the contract is PARTIAL (validate_reach completes fields) but a
   VALIDATED readback was not established.
6. effect-location found a corresponding observation? **NO** — and the reason is precise: the edited
   **template renders on FRONT-END pages**, but the auth-zone crawl now observes **admin** pages, so the
   nonce-search has no front-end surface to find the rendered nonce. (The two needs conflict: the contract
   lives in `/admin`, its render lives on the public site.)
7. reproducible workflow? **no** (blocked at 6).
8. independent verifier confirmed the labeled XSS? **NO.**

**Earliest remaining blocker: render/readback discovery for the edited template** — specifically, the
effect-location read-surface set must include the public front-end (the template's render target), which the
admin-zoned crawl does not observe. This is a concrete, generic next step (seed effect-location with the
public root + shallow front-end), not patched here. It is NOT an auth, contract-capture, or
missing-interface failure — those are now resolved.

## Phase 5 — SiyuCMS IDOR (`/api/user/editInfo`): BLOCKED_NEEDS_IDENTITY

Available: an operator (admin) session only. **No second lower-privileged identity** is provisioned and **no
user-state readback endpoint** is discovered. A real IDOR proof needs identity A reading/altering identity
B's object; operator-vs-anonymous does not establish access-control bypass. Verdict: **BLOCKED_NEEDS_IDENTITY**
— reported, not worked around.

**Caveat on the apparent 5th siyucms "confirm" (stable across 2 runs):** the generator reported editInfo
CONFIRMED via a `baseline_diff` ("marker present after payload"). This is a **response-difference on the
admin session**, i.e. "admin can write user info", **not** a cross-identity bypass — exactly the weak
evidence the task says not to count ("Do not count a response difference alone … require evidence of the
actual security property being violated, with independent controls"). I do **not** count it as a legitimate
confirmation; it surfaces a REFEREE-ADMISSIBILITY gap (the `baseline_diff` oracle admitting an access-control
"confirm" without a second-identity control) in the FROZEN verification tooling — reported for future work,
not fixed here.

## Before/after confirmed vulnerabilities (full denominators; legitimate count)

| target | denom | before | after (legitimate) | note |
|---|---|---|---|---|
| siyucms | 6 | 4 | 4 | +1 generator "IDOR" rejected as response-diff-only (not cross-identity) |
| white-jotter | 7 | 4 | 4 | non-regression |
| comfyui | ~6 | 0–1 | 0–1 | unaffected (no login → auth-zone inert) |

**Independently confirmed recall is unchanged (legitimate).** The deliverable is a measured, non-regressing
improvement in workflow DISCOVERY (the editPost contract now reliably becomes a usable execution contract),
which moves the editPost provenance from `HANDOFF_FAILED` to a precisely-localized render/readback blocker;
it does not yet improve VALIDATION, so recall does not move.

## Reproduce / safety

- `python -m tooling.pipeline --target siyucms --live --deepen --validate-reach` (observe "auth-zone entry:
  … starts at /admin" and "form-driver recovered … POST /admin/Template/editPost.html").
- Unit: `pytest tooling/tests/test_auth_zone_entry.py tooling/tests/test_effect_location.py -q`.
- Writes are benign nonces (the kind the pipeline already plants); targets are disposable; no credential or
  token secret is logged. The editPost contract write mutates a template file — a disposable-target operation
  restorable from the siyucms seed; the XSS was not confirmed, so no payload persisted.

## Separate follow-up (unchanged)

Agent-1 operation-family starvation remains documented in `docs/agent1_discovery_design.md` §6–§7.
