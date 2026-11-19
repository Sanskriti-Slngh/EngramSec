# Cross-context reproducible workflows: prove the write, locate the effect across zones, and fix IDOR admissibility

Continues from `67bde52` (the provenance audit that moved the SiyuCMS editPost blocker to a localized
render/readback gap). Objective: establish COMPLETE, reproducible cross-context workflows GENERICALLY — prove
the benign write actually succeeds, locate its effect even when it renders in a different application zone
(and under a different session), and stop an administrative response difference from confirming IDOR.
Agent 1's scheduler, the model budgets and the verification referee's channels are otherwise frozen.

Everything below is label-free (random benign nonces, never a payload or a vuln hint), uses only observed
behavior, and hardcodes no site, path, framework or render route. The SiyuCMS source was **not** read (that
would be hidden answer information); the target is treated strictly as a black box.

---

## Phase 1 — Prove the benign write (the earliest blocker was the WRITE, not readback)

Tracing the recovered `POST /admin/Template/editPost.html` contract (fields `[filename, type, content, file]`)
through ACTUAL execution with `reach_validator.validate_reach`:

| stage | result | server evidence |
|---|---|---|
| first benign write | **FAILED** | `{"code":0,"msg":"文件名称不可以为空"}` ("filename cannot be empty") |

Two GENERIC bugs in the write-completion layer, both fixed:

1. **Value synthesis blanked a required text field.** `reach_validator._benign("filename")` matched the
   file-UPLOAD rule (`url|...|file|...` → `""`), so the required `filename` was sent empty and the write was
   rejected before it ran. Fix: a NAME/PATH/identifier text field (`filename`, `filepath`, `path`, `slug`,
   `title`, `name`, …) now gets a plausible string and is never blanked; only a pure binary-upload / URL field
   is left empty.
2. **Error translation missed a CJK variant.** `_MISSING` recognized `不能为空`/`必填` but not `不可以为空` /
   `不可为空` / `不可為空`. Fix: one `_EMPTY_CN` sub-pattern covers 能/可以/可 × simp/trad + 必填/必须.

After the fixes the write progressed to `{"code":0,"msg":"文件不存在"}` ("file does not exist"): editPost is an
**overwrite of an existing template**, so `filename` is a PREREQUISITE that must name a real object — not a
synthesized `"probe"`. That prerequisite IS recoverable from observation: Agent 1 saw the editor links
`edit.html?id=<filename>` (e.g. `id=article_list.html`), i.e. the identifier under a different param name
(`id`) than the write field (`filename`). New `render_discovery.observed_identifier_values` recovers it by
same-collection overlap (the "edit-control → identifier" edge), ordered with a generic shared-fragment prior.

**Result with the prerequisite seeded (black-box, with exact capture→write→restore):**

| taxonomy | result |
|---|---|
| contract complete (fields/auth/CSRF/transport) | **yes** — `X-Requested-With` + `filename=<existing>` |
| benign write succeeds | **WRITE_SUCCESS** — `{"code":1,"msg":"修改成功!"}` |
| independent evidence of state change | **yes** — marker present on readback, absent after restore |
| state restored exactly | **yes** — original content re-POSTed; byte-identical; marker gone |

`reach_validator.ReachResult` now carries `wrote` (the benign op produced a server SUCCESS signal) and the
planted `nonce`, so a caller never mistakes a FAILED write for a "missing readback."

---

## Phase 2 — Generic cross-zone observation (admin write → public render, with per-session provenance)

The edited template renders on the PUBLIC front end, but the authenticated deepen crawl (correctly, since
`67bde52`) starts inside the auth zone and observes `/admin/*`, not the public pages. The write and its render
share **no route, controller, id or session**. The fix retains MULTIPLE observation contexts in one shared
graph, each with its own session provenance:

- `render_discovery.ObservationContext(label, surfaces, auth)` — one legitimate (entry point, session) view.
  A public surface is read ANONYMOUSLY; an authenticated surface under the operator session. So a change
  visible only to the operator (an unpublished draft) is **not** counted as a public effect.
- `discover_effect_location` now: (a) seeds the identifier prerequisite from observed instances and enumerates
  a BOUNDED set of candidates until the write lands; (b) plants one benign nonce via the completed contract;
  (c) searches surfaces across ALL contexts, each read under its own session; (d) returns a VALIDATED
  `RenderRelationship` tagged with the context it was found in, or an explicit unresolved obligation labelled
  `WRITE_VALIDATED_EFFECT_UNLOCATED` / `WRITE_FAILED`.
- The nonce is never placed in a request URL, so a hit is a STORED effect, not a reflection of our own input.
- The pipeline (`_try_deepen` → `_public_context`) builds the second context by reusing `agent1_map`
  anonymously at the public root (no new crawler; bounded + cached), and passes it to effect-location.

**Measured on live SiyuCMS (black box; templates captured and restored exactly):**

```
identifier field recovered: filename
candidates (shared-fragment-first): common_js, common_css, common_hot, common_nav, common_banner, common_footer, common_header
effect-location: write /admin/Template/editPost.html  →  renders at  /  [context=public]  (nonce via common_js)
```

End-to-end through the REAL XSS browser referee, using only the discovered relationship (no manual render
route): **CONFIRMED** — `stored payload executed in headless DOM (browser-exec)`; templates restored exactly.
This is the create→render edge the provenance audit localized as the remaining blocker, now closed generically.

---

## Phase 3 — Access-control / IDOR admissibility (a response difference is not a bypass)

The gap: `aclbypass_probe` emitted `BASELINE_DIFF` with `established=True` by default, and the generator's
single-identity baseline_diff could reach CONFIRMED on a mere admin-session response difference — exactly the
weak evidence behind the rejected SiyuCMS `editInfo` "5th confirm."

Fix (referee + probes):

- `Signal` gains `authz_boundary` and `unauthorized_effect`. `differential()` adds a guard: for an
  access-control / IDOR class, CONFIRMED requires a demonstrated authorization boundary (two distinct
  identities, an owned-vs-other object, or the app's own access-denial control) **and** an unauthorized
  effect. Otherwise the verdict is the new `INSUFFICIENT_EVIDENCE`, whose reason carries
  **`BLOCKED_NEEDS_IDENTITY`** when a second identity is the missing piece.
- `aclbypass_probe` sets the fields from the OBSERVED baseline (authz_boundary from an actual denial; an
  unauthorized-data differential as the effect) and carries `denial` on the control.
- `second_identity()` and the tier-3 agent's SECOND_IDENTITY signal assert the boundary (the agent runs each
  request under a distinct `SessionPool` identity). The single-session generator cannot, so its access-control
  diffs still require a denial baseline.

Regression tests (`tooling/tests/test_idor_admissibility.py`) pin: a single-identity admin response diff →
`INSUFFICIENT_EVIDENCE (BLOCKED_NEEDS_IDENTITY)`; a genuine cross-identity read → CONFIRMED; a denied-baseline
unauth bypass → CONFIRMED; an authorized admin action firing on both sides → not IDOR; and a non-authz class
(xss) with a planted nonce → still CONFIRMED (no collateral regression). Verified on the live targets: the
legitimate access-control confirms (white-jotter `/api/admin/user`, SiyuCMS `/admin`) are PRESERVED, while
SiyuCMS `editInfo` is not confirmed (fixed probe MISSED; generator path now blocked).

---

## Phase 4 — Independent fixtures

`tooling/tests/fixtures/crosszone_app.py` + `test_crosszone_effect_location.py` (hermetic, label-free) cover:

| scenario | fixture behavior | asserted |
|---|---|---|
| admin write → anonymous public render | footer template edited in `/admin`, rendered on public `/` | VALIDATED, `context=public`, identifier seeded from observed edit-link |
| admin write → SPA/client-routed render | same content served as JSON at `/api/tpl/{id}` | correlated via the client-routed surface |
| identifier prerequisite | edit-links `?id=footer/header` | recovered as `filename ∈ {footer, header}` |
| successful HTTP, no persistence | `/admin/noop/save` returns `{"code":1}`, stores nothing | `None` + `WRITE_VALIDATED_EFFECT_UNLOCATED` (no fabricated edge) |
| persisted change hidden by publication | draft visible to admin only until `publish()` | NOT a public effect; found in authenticated context; becomes public after publication |
| false nonce reflection | `/echo?q=` reflects its param | never mistaken for a stored effect |

Cross-identity access (both legitimate and denied controls) is proven by the referee-level regression tests in
`test_idor_admissibility.py` (the signals a two-identity probe emits), which is where the admissibility
decision lives.

Full suite: **green** (`.venv/bin/python -m pytest -q`, exit 0), including the new 7 cross-zone + 6
admissibility tests and the updated effect-location tests.

---

## Phase 5 — Frozen SiyuCMS template workflow, stage by stage

No manually supplied render route or category hint; the render surface (`/`) and the renderable identifier
(`common_js`) are both DISCOVERED. Benign writes only; templates captured and restored exactly; no payload
persisted (the XSS confirm's `<script>` is removed on restore).

| stage | result |
|---|---|
| 1. contract completeness | COMPLETE — `filename,type,content,file` + AJAX header, identifier seeded |
| 2. benign write succeeds | **WRITE_SUCCESS** (`修改成功`) |
| 3. independent effect observation | **EFFECT_OBSERVED** on anonymous public `/` (cross-zone; nonce rendered) |
| 4. replay correctness | reproducible — write→render→restore round-trips byte-exactly |
| 5. verifier admissibility | **browser-exec** (channel 4) — a real DOM execution, admissible |
| 6. final confirmation | **CONFIRMED** (stored XSS) |

### In-situ validation through the COMPLETE pipeline (not just a harness)

`tooling.pipeline --target siyucms --live --deepen --validate-reach` reproduces the confirm end to end:

```
[outer-loop] cross-zone: anonymous public context has 80 front-end surface(s)
[outer-loop] effect-location: /admin/Template/editPost.html content renders at / (context=public; agent1-effect-location)
[outer-loop] CONFIRMED after deterministic form-driver recovery
  xss   form-driver+verify   CONFIRMED   stored payload executed in headless DOM
5 CONFIRMED ... 0 fabricated (referee-gated)
BLOCKED POST /api/user/editInfo [access-control] -> missing token acquisition/transport and a user-profile readback channel ...
```

Three WIRING fixes were needed for the pipeline to reach the (already-proven) capability deterministically —
each a real disconnect, none a benchmark heuristic:
1. **Complete-contract merge.** `form_driver` re-drives pages and recovered an editPost contract MISSING the
   `filename` identifier; the complete OBSERVED form (with it) was dropped by dedup. Now the observed fields
   are UNIONED into the matching contract, so effect-location gets the identifier it needs.
2. **XSS always attempts the deepen.** The effect-location lives in the deepen outer-loop, previously gated on
   an LLM agent's diagnosis matching an "information-gap" regex — and a diagnosis phrased "no admissible
   browser_exec differential" was read as a dead-end ceiling, skipping the deepen. A stored-XSS miss is
   definitionally a render/reach gap, so XSS now always runs the (bounded) effect-location.
3. **Fresh authenticated session for the write.** The long-lived isolated jar built at startup is STALE by the
   time a late endpoint's deepen runs (session timeout), so its benign write bounced to an empty unauth
   response. Effect-location now writes under a fresh mode-aware login (as the store step already did). (The
   same staleness is why the tier-3 agent reported "missing valid authenticated transport.")

The IDOR admissibility fix is also visible in-situ: the `editInfo` generator reached `INSUFFICIENT_EVIDENCE`
on its baseline_diff and never confirmed; the endpoint ends `BLOCKED` on a missing identity/token, not a false
"confirm."

### Before / after (full denominators; legitimate count only)

| target | denom | reproducible workflows (before→after) | validated workflows (before→after) | legitimate recall (before→after) |
|---|---|---|---|---|
| siyucms | 6 | 4 → **5** | editPost PARTIAL → **VALIDATED** | 4 → **5** (editPost stored XSS, browser-exec) |
| white-jotter | 7 | 4 → 4 | — | 4 → 4 (no regression) |
| comfyui | ~6 | 0–1 → 0–1 | — | unchanged (no login; auth-zone/cross-zone inert) |

- **IDOR `editInfo`** stays **BLOCKED_NEEDS_IDENTITY** — correctly NOT confirmed. The previously-rejected
  baseline_diff "confirm" is now rejected by the referee itself (`INSUFFICIENT_EVIDENCE`), closing the
  admissibility gap rather than relying on manual judgement.
- **False positives / safety:** 0 fabricated confirms (referee-gated); access-control confirms require a
  boundary; all writes benign, on disposable targets, restored exactly; no secret logged.

### Exact remaining blocker (SiyuCMS, honest)

The 6/6 is bounded by the IDOR: a real cross-identity proof needs a **second, lower-privileged identity** (and
a user-state readback) that is not provisioned. Reported as `BLOCKED_NEEDS_IDENTITY`, not worked around — an
operator-vs-anonymous difference does not establish an access-control bypass. No speculative heuristic was
added to chase the number.

### Transfer to structurally different applications

The mechanism is structure-driven, not SiyuCMS-specific:
- The cross-zone engine is validated on the hermetic fixture (a different app shape) for admin→public,
  admin→SPA, no-persistence, hidden-by-publication and reflection.
- White-jotter (a Vue SPA with JSON login) is **non-regressing**; its client-routed render surfaces are the
  SPA-context case the fixture covers.
- The identifier-prerequisite and per-session-provenance edges use only generic field/URL shapes and
  collection overlap; no path, framework or render route is hardcoded.

---

## Reproduce / safety

- Unit: `.venv/bin/python -m pytest tooling/tests/test_crosszone_effect_location.py
  tooling/tests/test_idor_admissibility.py tooling/tests/test_effect_location.py tooling/tests/test_auth_zone_entry.py -q`
- Live SiyuCMS: `.venv/bin/python -m tooling.pipeline --target siyucms --live --deepen --validate-reach`
  (observe the anonymous public context, `effect-location: … renders at / (context=public)`, and the editPost
  stored-XSS CONFIRMED in the deepen retry).
- Writes are benign nonces on disposable targets; the editPost write mutates a template file and is restored
  byte-exactly from a pre-write capture; the XSS confirm's payload is removed on restore; no credential or
  token secret is logged. The SiyuCMS source was not read.
