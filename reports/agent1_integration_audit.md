# Discovery→tooling integration audit (frozen Agent-1 discovery + scheduler)

Question: the fair scheduler raised reach but not confirmed-vuln recall — is the pipeline **failing to use
capabilities and execution context that already exist**? This audits the five integration boundaries,
separates *missing capability* from *existing-but-uninvoked*, implements the generic fix for the one true
disconnect, and reports before/after with per-miss attribution. Agent 1's discovery output and scheduler are
frozen for this experiment.

## Audit result — capability inventory (what exists vs. what was wired)

| boundary | capability | present in repo? | correctly invoked? | verdict |
|---|---|---|---|---|
| 1. auth / session transfer | token-aware form login (`xtools/probes.curl_login`), JSON login (`_json_login`), storage-state handoff (`deepen_bridge.jar_to_storage_state`) | **yes** | **NO** — isolated sessions built with `_json_login` regardless of mode | **DISCONNECTED → fixed** |
| 2. complete execution contracts | method/encoding/multipart/headers/values (`xtools/transport.py`, `CD.Contract`), `validate_reach` completion | yes | yes (xssprobe `_complete_reach`) | wired |
| 3. verification channels | browser exec (`BrowserChannel`), OOB listener (`xtools/listener`), multi-identity differential + `second_identity` oracle (`agent_backup`, `verifier.differential`) | yes | yes (all three are invoked) | wired |
| 4. workflow execution / readback | create→read/render (`render_discovery`), readback (`reach_validator`), multipart upload (`transport`) | yes | yes for stored-XSS; gap is *discovering* the render surface, not wiring it | wired; residual is discovery |
| 5. generator vs executor | generator loop + tier-3 agent + fixed referee (`verifier`), referee-gated (no self-certification) | yes | yes | wired |

**Only boundary 1 was a true disconnect.** The rest are present and invoked; their remaining misses are
discovery/infra/precision gaps, not missing interfaces. (Per instruction, no already-present tool was rebuilt.)

## The fix — mode-aware isolated authentication (`tooling/pipeline.py:_fresh_authed_jar`)

**Defect:** the isolated sessions handed to the information agent (`_info_auth`) and the tier-3 agent
(`_agent_auth_jar`) were built with `_json_login` whenever credentials existed — ignoring the login **mode**.
For a FORM-login target that needs a CSRF token (ThinkPHP/AdminLTE-style), a JSON POST returns **anonymous**,
so the tier-3 agent correctly diagnosed "no valid admin session" and gave up — even though the operator
session (`ctx["jar"]`, built via the token-aware `curl_login`) was valid.

Proof (siyucms, before fix): `_json_login` jar → `/admin` returns **len 0 (anonymous)**; `curl_login` jar →
**len 104 319 (admin dashboard)**. Same creds, same target; only the transport differed.

**Fix:** `_fresh_authed_jar(cfg, ctx)` builds the isolated jar with the target's own login mode —
`_json_login` for `mode="json"`, the token-aware `curl_login` for form logins — taking mode / paths / fields
/ creds entirely from config/`login_creds`. No target-specific flow. Isolation is preserved (still a fresh
jar, so a gate POST can't clobber the operator session). After fix: the isolated siyucms jar authenticates
(**len 103 987**). JSON-mode targets (white-jotter) and no-login targets (comfyui) are unchanged.

## Before / after — confirmed vulnerabilities (labeled denominators)

Same workflow inputs, snapshots, budgets, verification channels, model; only `_fresh_authed_jar` changed.

| target | denom | confirmed BEFORE | confirmed AFTER | Δ |
|---|---|---|---|---|
| siyucms | 6 | 4 | 4 | 0 |
| white-jotter | 7 | 4 | 4 | 0 |
| comfyui | ~6 | 0–1\* | 0–1\* | 0 |

\*comfyui swing is stochastic generator noise (documented in `reports/agent1_e2e_eval.md`); unaffected by an
auth fix (comfyui has no login).

**Confirmed count is unchanged — but the fix is real: it converts two HARNESS failures into genuine
discovery blockers, which is the honest value.** Per-miss attribution:

| miss | operation discovered? | contract available? | request executed? | verifier saw effect? | confirmed? | earliest remaining blocker |
|---|---|---|---|---|---|---|
| siyucms xss (editPost) BEFORE | yes | partial | **no — anonymous session** | no | no | **auth transport (harness bug)** |
| siyucms xss (editPost) AFTER | yes | partial | **yes — authed as admin (101 surfaces crawled)** | no | no | **render/readback discovery** — where the stored template renders in-browser is not found (genuine recon gap) |
| siyucms idor (editInfo) BEFORE | yes | no | no — anonymous | no | no | **auth transport (harness bug)** |
| siyucms idor (editInfo) AFTER | yes | no | partial — authed | no | no | **token-source + readback channel** — no discovered endpoint mints/exposes a usable token to plant+read victim state (genuine recon gap) |

So the auth repair moved both siyucms misses from a false "invalid credentials" wall to their true next
layer. Neither converts to a confirmation yet because the next blocker (render/readback surface discovery)
also blocks — and closing *that* generically loops back to Agent-1 reach/discovery (frozen here), not to a
missing tooling interface.

## Evidence discipline

No finding is counted on a response-difference alone. Confirmations remain referee-gated
(`verifier.differential` / `content_canary` / `browser_exec` / `oob_listener`) with independent controls; the
pipeline reports non-confirmations as `unverified`, never "clean". The auth fix changes only *which session*
the agent acts with — it does not relax any referee.

## Regression tests + reproducibility

- `tooling/tests/test_session_transfer.py` — hermetic CSRF-form-login fixture: asserts the mode-aware jar
  authenticates while a JSON login against a form+token endpoint stays anonymous (pins the disconnect), and
  that a `mode="json"` target still routes to `_json_login`.
- Reproduce the before/after (targets up, disposable):
  `python -m tooling.pipeline --target siyucms --live --deepen --validate-reach`
  (compare the `BLOCKED POST /admin/template/editPost.html` diagnosis: pre-fix "credentials invalid" vs.
  post-fix "missing render/readback route").
- Cleanup: the pipeline's writes are benign nonce create/readback; isolated jars are temp files under /tmp.

## Separate follow-up (unchanged)

The Agent-1 operation-family starvation (held-out `/update` family 7→0) remains a real coverage regression,
documented in `docs/agent1_discovery_design.md` §6–§7; it did not affect confirmed recall here and is not part
of this integration fix.
