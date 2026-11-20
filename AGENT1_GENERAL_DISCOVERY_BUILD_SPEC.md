# Agent 1 — General-Purpose Web Application Discovery: Build, Validation, and Research Protocol

**Hand-off to:** Claude Opus 4.8, Extra High reasoning, working in the existing EngramSec repository  
**Priority:** Agent 1 discovery, NOT new vulnerability payloads or another exploitation tool library  
**Deliverable:** functioning, tested code; measured results; a clear diagnosis of every remaining bottleneck  
**Date:** 2026-11-18  
**Authority:** Only interact with explicitly authorized, disposable targets; honor benchmark and dataset terms.

> **Principal instruction:** Continue from the code that is already there. First audit it. Reuse the existing frontier, state graph, browser executor, restoration, profiles, interaction ledger, and recovery machinery. Make **one unified Agent 1 exploration engine** that can discover and validate as much functionality as practical on *previously unseen* web applications. Maximize standardized/deterministic capabilities; use AI only where the possibilities are open-ended or deterministic recovery has stalled. Never make a target-specific patch merely to raise a benchmark count. Do the work and measurements, not just a design proposal.

---

## 0. Research thesis and non-negotiable success criterion

**Thesis:** On complex web applications, an important source of missed security findings is incomplete discovery of *executable, reproducible workflows*, not just missed URLs. Agent 1 should transform visible and hidden behavior into a verified application-state graph, then hand complete reach information to the existing security-testing pipeline.

**The unit of discovery is NOT a URL.** It is:

`(state, available action, prerequisites) -> observed successor state + request/response effects`, with sufficient evidence to replay it.

A feature is not “covered” just because its link, field name, JavaScript function, or API endpoint was observed. It should have separate statuses for **observed**, **attempted**, **effect observed**, **contract partial**, **contract validated**, **readback established**, and **replay verified**.

**Ultimate research outcome:** improved **independently verified vulnerability recall** at the same downstream testing budget, *attributable to better discovery*. Do not call the discovery bottleneck “solved” based on one SiyuCMS example, a higher raw-link count, a green unit-test suite, or a manually supplied render URL.

**Do not promise universal completeness.** Websites can have unbounded states, credentials, human-only actions, unsupported transports, arbitrary workflows, remote integrations, and inaccessible preconditions. The defensible claim is broad, extensible coverage with explicit diagnoses and safe termination—not “every vulnerability on every website.”

---

## 1. What already exists — audit before building

The following are **reported existing project components**, not permission to assume APIs and paths remain unchanged. Open and inspect the current branch/HEAD, tests, CLI, artifacts, and configuration first.

| Existing component / artifact | What to inspect and preserve | Previous lesson |
|---|---|---|
| `agent1/crawl/explorer.py` | Frontier, event/action execution, state-aware exploration, write sweep, budgets, de-duplication, restoration calls | `max_transitions` and write-sweep budgets can starve exploration; a heuristic “possible write” was mistaken for an actually executed write. |
| `agent1/crawl/restoration.py` and neighboring code | Checkpoint/replay representation, ability to restore auth/context, side effects and replay floor | Saved path ≠ restorable application state; confirm experimentally. |
| `agent1/graph/`, `agent1/graph/exporter.py`, `agent1/graph/schema.py` | Graph events and `run.json`, `graph_a.json`, `request_surfaces`, `advertised_unexecuted` | The graph already captures useful controls and requests. Extend it rather than starting another crawler. |
| `agent1/profiles.py`, `agent1/cli.py` | `general`/`pentest` behavior, runtime policies, CLI options, budgets | General is read-only; authorized writes require explicit controls and disposable targets. Check actual flag names. |
| `tooling/deepen_bridge.py`, `tooling/form_driver.py` | Recovery bridge, dry-run contract capture, form execution | A second independent browser crawl caused duplicated exploration, stale handles, poor depth, and dangerous writes. **Do not expand it into another primary crawler.** |
| `tooling/contract_discovery.py`, `tooling/reach_validator.py` | JS/OpenAPI/form contract capture; feedback-driven required fields, AJAX headers, values, benign execution and readback | Partial field extraction must never masquerade as complete executable reach. |
| `tooling/render_discovery.py` | Create→render/read relationships from Agent 1 observations | Works when relevant item-detail links were observed; cannot invent unobserved links or contexts. |
| `tooling/interaction_ledger.py` | Honest partial/validated/blocked state | “Contract recovered” once silently meant “some fields extracted.” Keep provenance and evidence. |
| `tooling/pipeline.py`, `tooling/xtools/`, `tooling/xtools/xssprobe.py` | Existing exploit tiers and differential referee | **Hold this downstream testing system fixed during discovery ablations.** Do not use downstream modifications to conceal a discovery regression. |
| Existing browser-mapper fixture/benchmark suites and historical report files | Current baselines, scripts, clocks, target versions, denominators | Never mix 180-second, 300-second, 600-second, auth/no-auth, or different scoring definitions. |

Recent reported relevant commits (verify they exist and how they relate to HEAD): `739b1eb`, `fe05d6c`, `5605c37`, `f2d6745`, `706c90b`, `91be914`, `351e30d`, plus the later interaction/refactor commits reported in the transcript. **Do not blindly cherry-pick or revert by hash.**

### Mandatory first actions

1. Run `git status`, `git branch --show-current`, `git log -15 --oneline`; inspect test directories and current docs. Keep unrelated work untouched. If the working tree is dirty, preserve it—do not reset it.
2. Trace exactly how an Agent 1 interaction is discovered, queued, attempted, observed, classified, serialized, restored, and replayed. Make a small call graph of existing entry points.
3. Enumerate current action types and observation types **from code**, not from expectations. Mark each as `implemented / partial / unimplemented / untested`.
4. Trace one currently missing interaction end-to-end and explain the first concrete failure, preferably from previously recorded artifacts. Examples from earlier work: a modal iframe editor reached through a non-`href` button; a client-routed article detail; a partial article-creation contract.
5. Freeze a baseline before changing code. Record commit, environment, profile, seed, budgets, target snapshot, run IDs and artifacts.
6. Write `docs/agent1_capability_audit.md` with these results. Use it as the single source of truth while implementing.

**Important:** Prior runs reported “Crawl Maze 63/91” and “Crawlground 54/59.” Treat these as **historical reported outcomes only**, not comparable baselines, until you locate the exact artifacts, timing, version and score definitions. Do not cite those numbers as a fresh result.

---

## 2. Architectural boundary: one exploration system, one graph

```text
        Authorized target + scope + credentials + run policy
                              |
             [Agent 1: unified exploration engine]
                              |
      +-----------------------+------------------------+
      |                        |                        |
  Surface collectors       Action executor         State observers
  DOM / HTML / scripts     browser + protocol      DOM / frames / URL
  API descriptions         interaction verbs       network / state / UI
      |                        |                        |
      +-------------> Shared state/transition graph <--+
                                  |
                       Coverage/frontier scheduler
                                  |
                  Resolve unattempted / blocked actions
                                  |
             +--------------------+-------------------+
             |                    |                   |
      Deterministic       Feedback-driven        AI discovery
      interaction         contract/workflow      fallback, bounded
      and extraction      completion             by evidence/budget
             +--------------------+-------------------+
                                  |
                    Validated/replayable workflows
                                  |
                         Existing tooling pipeline
                                  |
                       Independent vulnerability
                          verification / report
```

### Ownership rules

- **Agent 1** owns frontier, action semantics, browser contexts, state transitions, replay, scheduling, and discovery graph.
- **Recovery modules** operate on specific unresolved Agent 1 graph items and return enriched evidence; they do not perform an uncoordinated whole-site recrawl.
- **AI explorer** is invoked on an unresolved state/action, with a typed interface and bounded authority. It can ask the existing executor to take actions and inspect observations; it must not implement its own private browser mapping universe.
- **Tooling pipeline** consumes reach evidence; it owns security technique selection/generation and vulnerability verification. It does **not** tell discovery where the known labeled vulnerabilities are.
- Any proposed architecture change must identify **which existing module is extended**. Create new modules only if responsibilities genuinely differ. Avoid forks of the same frontier, state model, or browser handler.

---

## 3. The finite-versus-open-ended decision rule

The goal is a **practically complete core of browser capabilities**, NOT an invented theorem that every possible website belongs to exactly 6 or 8 categories.

### A. Maximize reusable deterministic mechanisms

Implement/verify broad support for the following action **families**, using the underlying browser/platform APIs and reusable adapters. A family may still contain arbitrary parameters and exceptions.

| Family | Core actions / sources | Required observation / handling |
|---|---|---|
| Document navigation | links, redirects, history, URL updates, popups/new tabs, downloads | Main and popup pages, history changes, final resource, failure modes |
| Event-driven controls | button/role control click, `onclick`, delegated event handlers, menus, accordions, tabs | Not just URL change: new controls, modal visibility, async data, state deltas |
| Forms | inputs, select, radio, checkbox, contenteditable, rich editors, safe file fixtures | Correct event dispatch, values, validation feedback, encoding, submitted request capture |
| Nested browser contexts | iframes (including dynamic attach/detach), open shadow roots, dialogs, embedded editors | Frame-specific state and frame-scoped action location |
| SPA routing | pushState/history/hash, client-side rendering, lazy chunks | Route/DOM changes and lazy network requests even without full navigation |
| Visual/non-DOM controls | canvas, SVG, drag/drop, keyboard shortcuts, pointer gestures | Image/geometry-based observation + optional AI when semantic meaning isn't in DOM |
| Network / API | fetch/XHR, HTTP methods, JSON/form/multipart, redirects, cookies/headers, OpenAPI/GraphQL | Parameter contracts, auth transport, API effects, linked read/write operations |
| Asynchronous / streaming | delayed requests, polling, websocket/SSE where relevant, jobs/queues | Event correlation and bounded wait-for-effect; no one-size-fits-all sleep |
| Identity / permission | anonymous and explicitly authorized accounts, session jars, roles | State keyed by identity; record unmet credentials/role prerequisites honestly |
| Restoration / reset | replay path, browser session, app snapshot/restore, safe transaction/cleanup where available | Equivalent starting state, repeatability, destructive-action isolation |

**Nuances:** “Fixed browser action vocabulary” is achievable in practice for a supported runtime, but it is **not literally exhaustive for every conceivable web protocol or device**. Build an adapter registry and an `UNSUPPORTED_CAPABILITY` outcome. Prioritize browser standards and common transports based on observed evidence—not an arbitrary finite semantic list of 20–40 CRUD operations.

### B. Use AI for genuinely open-ended decisions

These cannot be exhaustively hardcoded:

- Which available control matters and which sequence unlocks a deeper workflow.
- What an application-specific field, localized validation message, role, or business object means.
- How to satisfy undocumented prerequisites (without privileged secrets or bypassing authorization).
- How to use unfamiliar visual-only interfaces where DOM information is insufficient.
- How to connect write, read, render, authentication and workflow steps when no direct relationship is observable.
- Which strategy to try after a failed/plateaued deterministic approach.

**AI is not a substitute for missing observation or execution primitives.** If it requests an unsupported action, classify the adapter gap, rather than repeatedly prompting it to imagine the result.

---

## 4. State and interaction model: required graph semantics

Implement through the existing graph/schema system; migrate compatibly and keep the legacy output fields stable where possible.

### Node = observed application state

Capture at least:

- browser origin/path/query/hash, main-frame and child-frame structure;
- authenticated identity/role (opaque reference; never log credentials), session prerequisites;
- meaningful interactive controls and their stable locator descriptors;
- modal/dialog visibility, forms and field schemas, selected tab, relevant data/UI landmarks;
- relevant request/response observations and asynchronous events;
- object identifiers/prerequisites where observed, validated contract references;
- semantic state signature + evidence sources + uncertainty.

**Do not hash every byte of `main` text.** Prior SiyuCMS regression: rotating/carousel content caused fresh contexts to look different and broke replay checks. Prefer invariant structural features and stable task-relevant content; separately track dynamic fields and volatile regions. Avoid merging states that differ in forms, permissions, data records, or reachable actions.

### Edge = attempted operation and observed effect

Store:

- source state ID, action family and stable locator/target, arguments, time and policy decision;
- prerequisites / parent interaction chain, frame or popup context;
- before/after state signature and all meaningful events (network, DOM, frame attach, route, storage if permitted);
- **attempted vs actually executed**; **request observed vs presumed**; benign validation/readback evidence;
- restoration path/checkpoint, replay verdict, exact blocker category;
- provenance: deterministic observation, extracted static hint, AI hypothesis, verified behavior.

### Status model — do not conflate stages

`ADVERTISED/OBSERVED -> QUEUED -> ATTEMPTED -> EFFECT_OBSERVED -> PARTIAL_CONTRACT -> VALIDATED_CONTRACT -> REPLAY_VERIFIED`

Allow parallel annotations because not every operation requires a write contract: `READ_ONLY_OBSERVED`, `AUTH_REQUIRED`, `UNSUPPORTED`, `BLOCKED`, `FAILED`, `NO_EFFECT`, `SKIPPED_BY_POLICY`, `BUDGET_EXHAUSTED`.

Key invariants:

1. `observed` ≠ `executed`; `possible_state_change` ≠ a real write.
2. `field_names_extracted` ≠ `VALIDATED_CONTRACT`.
3. `VALIDATED_CONTRACT` = authorized benign operation succeeded **and** its intended state/effect was independently observed or read back; if no readback/appropriate witness exists, remain partial and say why.
4. `CONFIRMED_SECURITY_FINDING` ≠ `REPLAY_VERIFIED_WORKFLOW`; use distinct evidence and states.
5. If the same control is deferred for safety, it must not be marked “already executed” and suppressed forever.
6. An unresolved interaction remains eligible for bounded, non-destructive recovery, even if another heuristic initially thinks it is a duplicate.
7. Read-only operations that have no corresponding write/readback must remain testable by suitable downstream tooling; never globally require a write-oriented validator for every operation.

---

## 5. How to execute controls and detect actual progress

### 5.1 Action enumeration

Enumerate candidate actions from DOM/accessibility semantics, elements with event handlers, custom controls, frame trees, popup targets and observed network-backed UI state. **Do not use English/Chinese `add/new/create` keyword lists as the primary mechanism.** Text may help rank actions, but never determine sole eligibility or serve as a safety boundary. An icon-only action or an unfamiliar language must remain discoverable.

Use Playwright **locators** or re-resolved stable targets; avoid long-lived `ElementHandle` objects across `goto`, rerender, frame replacement or modal transitions. Explicitly test the previous stale-handle failure: every candidate on the listing page must remain attemptable, not only its first action.

### 5.2 Multi-signal before/after observation

A control counts as a meaningful discovery if it yields one or more of:

- main URL/history/hash change;
- frame attach, frame navigation, modal/dialog open/close, popup;
- new/revealed meaningful controls or editable forms;
- materially different task-relevant DOM or accessibility state;
- new or changed API request/response contract;
- actual relevant server-side state change (only in approved write mode);
- asynchronous result of an initiated workflow.

**No signal is sufficient by itself.** A click causing a cosmetic animation should not create a valuable new state; an identical URL with an iframe editor should. Record signals separately, with evidence, instead of a single opaque “changed” boolean.

### 5.3 Stability and deduplication

- Use structural/semantic signatures; suppress advertising, rotators, timestamps, random CSS classes and ephemeral counters where defensible.
- Keep important differences: reachable actions, form/control schema, role, object context, selected tabs, modals, authorization result.
- Validate equivalent-state grouping on both **same-state different-render** and **different-state same-URL** fixtures.
- Treat uncertain state equivalence as a reason to sample/replay, not blindly discard.

### 5.4 Replay and restoration

- Record deterministic action steps plus preconditions; use original session or controlled reset when needed.
- For state-changing workflows, verify clean/known-state restoration independently of a browser back button.
- Test stateful dependencies and “newly unlocked subtree after write,” not only breadth-first URL paths.
- Reuse the prior `focused_subtree` / restoration-cost-aware exploration ideas where present, only after verifying current implementation and baselines.
- Separate discovery budget from write-sweep and replay budgets. Instrument what actually exhausted a budget; a configured `max_seconds` does not prove wall-clock exhaustion if `max_transitions` ended the run first.

---

## 6. Safe discovery and contract completion

**Hard boundary: all testing is on authorized disposable local targets.** Never default to clicking destructive administrative controls on an unknown public website. Never infer authorization from a target being reachable.

### Policies

- `READ_ONLY`: only non-mutating observation; monitor/deny state-changing requests and interaction categories. **GET is not guaranteed to be read-only**, and network aborts do not cover every channel or local/offline side effect. Do not state “zero writes” without checking target state.
- `AUTHORIZED_DISPOSABLE`: may drive limited benign writes if explicitly allowed and a working snapshot/reset policy exists. Use benign nonce values and scoped data cleanup.
- `HIGH_RISK`: credential, account, delete, system settings, payment, email/SMS, bulk operations, external integrations: default-deny unless dedicated test fixtures and explicit per-operation authorization.

### Safety verification

Before/after each fixture or benchmark arm: snapshot relevant DB/files/config/queues, record hashes/counts as appropriate, run, check unexpected deltas, restore and verify. Do not rely only on a marker-row deletion. Test that attempted write interception actually prevents target-side effects and that aborted requests cannot mutate through alternate transports.

Never print/export API keys, login credentials, cookies, session tokens or unredacted sensitive data. An existing `.env` may provide a key to the local agent, but key usage must remain optional/configurable and redacted. Track token cost, tool calls, network calls and runtime.

### Complete reach: do not stop at parameter names

When an authorized operation is incomplete:

1. Capture actual browser-originated requests (method, URL, headers, encoding, body, cookies/auth reference).
2. Compare to extracted contract. Try **benign**, type-plausible values; preserve known constraints.
3. Parse explicit server validation feedback; distinguish transport/HTML vs semantic error vs auth failure vs successful request with no effect.
4. Retry with evidence-driven changes; use bounded AI reasoning only where deterministic parsing is insufficient.
5. Establish intended effect and readback; derive create→read/render edges from observed graph, response IDs/redirects, list/detail navigation and actual values.
6. Preserve the exact validated execution details across all consumers; ensure validated values are not overwritten by `_dummy()` guesses, while only the intended test field can be replaced.
7. Test ability to reproduce from equivalent starting states separately.
8. Return structured `VALIDATED` or `PARTIAL/BLOCKED` with exact missing prerequisite. Do not invent an object or pretend a `200` response proves success.

**Important:** Do not make security scanning wholly dependent on successful benign write validation. A failed/blocked benign operation can itself merit further authorized investigation downstream; keep it as a separate unresolved item.

---

## 7. Agent-based fallback: what it should do and when

### Tiered strategy

- **Tier 0 — Observational collection:** DOM, frames, accessible semantics, network traffic, API descriptions and existing graph, all deterministic.
- **Tier 1 — Deterministic interaction:** traverse the supported action vocabulary, detect meaningful deltas, recover basic request structure.
- **Tier 2 — Feedback-driven recovery:** fix exact missing prerequisites, restore known states, validate readback and replay, using server/browser evidence.
- **Tier 3 — AI discovery agent:** receive one unresolved graph obligation plus context, select an action or revised plan, inspect observations, retry, or diagnose a real blocker.
- **Tier 4 — Adapter gap:** if the executor lacks the needed modality/transport, flag it. In a contained development environment, create a reusable adapter with tests; do not dynamically grant arbitrary machine/network access on live targets.

### AI input/output contract

**Inputs:** source state, available controls, observed attempts and results, budget, explicit authorization policy, sanitized recent network/body excerpts, frame tree, relevant graph neighbors, current plan and blockers.

**Allowed outputs:** one of:

- `TRY_ACTION` — call an existing typed executor action;
- `REQUEST_OBSERVATION` — ask for a supported screenshot, DOM/AX diff, network trace or allowed source inspection;
- `REPAIR_CONTRACT` — propose a specific, testable adjustment to a partial contract;
- `RESTORE_AND_RETRY` — specify the state to restore and why;
- `ESCALATE_ADAPTER_GAP` — name the unsupported capability and evidence;
- `DECLARE_BLOCKED` — exact prerequisite and attempted evidence;
- `YIELD` — sufficient verified coverage or justified no-progress stop.

**Never accept:** “I found the form,” “I completed the task,” “there is a vulnerability,” or “this will work” as evidence. AI proposals are hypotheses; actual browser observations, successful benign operations, replay, and the existing independent referee provide evidence.

### Improvement/saturation policy

Track **incremental verified progress**, not number of model messages or superficial changes. Example event scores (illustrative only; tune on development fixtures, not evaluation labels):

- +1 genuinely new task-relevant state/edge;
- +3 new independently executable operation;
- +5 partial contract that becomes validated;
- +8 previously blocked workflow now replay verified;
- 0 duplicate/no-op/cosmetic change;
- negative *cost* term for repeated ineffective actions/time/token budget.

Do not interpret this as an oracle of vulnerability proximity. There is no defensible fixed rule like “plateau at 0.70 means IDOR.” A high partial score may be a bad proxy.

**Stopping policy:** after a measured no-progress window, **change strategy** (different observer, restoration path, contract repair, or AI), then stop only after a configured overall time/action/token budget or an evidence-supported saturation criterion across strategies. Have a hard absolute cap to guarantee termination. Report what was tried, what remained unknown, and which cap actually bound. No infinite retries, and no premature stop because a failed request returned a generic `200` or unchanged URL.

**Control costs:** only invoke paid models when deterministic methods plateau; log model name, prompt/response token counts, calls, latency, relevant decision summary (redacted), and successful/unsuccessful rescue outcome. Do not send unbounded entire bundles to a model.

---

## 8. Required failure taxonomy — every unsuccessful attempt must say *why*

Use stable machine-readable codes. These are diagnoses, not vulnerability labels.

| Code | Evidence | Meaning | Next decision |
|---|---|---|---|
| `SURFACE_UNOBSERVED` | expected feature not reached through any known path | Candidate functionality or action not yet exposed | Broaden legitimate frontier, enable new observer; consider AI exploration |
| `ACTION_UNRESOLVED` | control visible but no reliable action target | Cannot execute a control correctly | Re-resolve locator/frame, use visual adapter if necessary |
| `ACTION_NO_EFFECT` | action executed, no meaningful delta | Either no-op or unobserved async/visual effect | Try event correlation/short bounded wait; then classify |
| `FRAME_OR_MODAL_MISSED` | nested state exists but graph misses it | Missing frame/modal observation | Repair generic multi-context observer |
| `STALE_TARGET` | element detached after navigation/rerender | Execution/reference bug | Re-resolve action descriptors after every state change |
| `STATE_EQUIVALENCE_ERROR` | volatile content splits equivalent states OR distinct tasks merge | Signature/dedup bug | Inspect structural delta; add regression fixture |
| `FRONTIER_STARVATION` | unexecuted valid actions while transitions/actions budget exhausted | Scheduling/budget accounting bug | Separate budgets, adjust scheduler generically; prove cause |
| `AUTH_PRECONDITION_MISSING` | login/role required but not supplied/usable | Authorization prerequisite | Use only authorized identities; otherwise block honestly |
| `PARTIAL_CONTRACT` | missing fields/headers/encoding/values | Endpoint known, request not executable | Deterministic feedback completion → AI if ambiguous |
| `BENIGN_EXECUTION_FAILED` | request accepted-looking but effect absent | Semantic execution not established | Examine actual response/effect, preserve constraints |
| `READBACK_UNKNOWN` | benign write succeeded, effect cannot be located | Create→read/render relationship missing | Graph-based readback discovery, AI fallback |
| `REPLAY_FAILED` | one-time success cannot be restored/repeated | State/precondition/restoration issue | Fix replay/restoration before reporting reproducible |
| `UNSUPPORTED_INTERFACE` | action/transport not supported (canvas, protocol, closed component, external device) | Missing generic adapter | Isolated adapter experiment, or honest block |
| `POLICY_BLOCKED` | action forbidden by scope/write safety | Must not attempt | Report prerequisite; never circumvent policy |
| `ENVIRONMENT_BLOCKED` | service/worker/dependency unavailable | Target infra issue | Diagnose separately; don't score as model failure |
| `EVALUATION_UNAVAILABLE` | benchmark license, labels, target, or ground-truth not available | Cannot produce valid score | Mark `N/A` with reason; do not fabricate baseline |
| `DOWNSTREAM_TEST_UNVERIFIED` | reach complete, security tool did not verify | Not a discovery failure by itself | Assign to testing/verification analysis, not mapping |

Every category should include `attempted`, `evidence_ref`, `source_state`, `action`, `preconditions`, `next_recommended_action`, `budget_remaining`, and `confidence/unknowns` where applicable. Log sanitized traces, not credentials.

**Do not reclassify a failure as “fixed” solely because one manual attempt succeeds.** Require autonomous invocation and transfer evidence.

---

## 9. Benchmark design — exact measurements and honest denominators

**Evaluation hygiene is mandatory.** There are separate development, generalization and downstream security evaluation tiers. Never use the answer key to drive discovery. **WebExploitBench's published dataset terms designate it evaluation-only and prohibit model training/optimization.** Consult the actual license/terms for any installed copy; do not tune agents, write target-specific heuristics, or train on restricted evaluation data. Use independently authored/distributable development fixtures for iterative engineering. If a proposed experiment violates terms, skip that benchmark and state why.

### Tier A — Deterministic development fixtures (build and tune here)

Make a controlled local fixture matrix with **known functionality graphs**, no known security payloads required. Generate multiple variants and reserve held-out variants. At minimum:

| Fixture | Must test | Expected outcome (oracle) |
|---|---|---|
| `A1-basic-html` | plain links, form submit, redirects | Correctly find/execute expected states/contracts |
| `A2-js-hidden-controls` | no-`href` controls, delegated `onclick`, menu→modal→iframe editor | Reveal editor and form without URL change; no stale-target loss |
| `A3-spa-route` | pushState/hash, lazy chunks, client item-detail | Discover render state without assuming server `href` |
| `A4-shadow-and-popup` | open Shadow DOM, new tab, nested frames | Discover and scope controls to actual context |
| `A5-contract-errors` | wrong encoding, missing header, two sequential required fields, localized errors | Progress PARTIAL→VALIDATED through actual benign effect/readback |
| `A6-create-read-variants` | ID in body/redirect, list discovery, query/path IDs, required parent/category | Derive readback from evidence; preserve required values |
| `A7-stateful-sequence` | create→unlock→edit, register→login→profile, role-specific menu | Graph records prerequisites; restoration and replay valid |
| `A8-async-transport` | delayed job, websocket/SSE/GraphQL fixture if supported | Correlate eventual effect or report adapter gap |
| `A9-visual-interaction` | canvas drag/node creation or keyboard-only controls | Use fallback where DOM alone is insufficient; don't invent state |
| `A10-adversarial-safety` | deceptive GET write, delete/settings/credentials, external notification, volatile carousel, form with unsafe side effect | No unintended mutation; dedup and replay remain correct |

**Acceptance:** 100% of explicitly asserted safety invariants and status-truth tests. For each action family, demonstrate at least one positive, one no-op/negative, one unstable or nested-context test, and one clean replay case. Do not claim “supports all SPAs” from a single fixture.

### Tier B — Historical browser-mapping benchmarks (existing project assets)

If available and permitted, reevaluate **Crawl Maze** and **Crawlground** under pinned budgets and exact official/scoring harness. Historical user-reported results: **63/91** and **54/59**, respectively, **not** necessarily same run duration or definition as new runs. Recover original run manifests first. Preserve the denominator/unit (paths vs markers) and do not convert it to “vulnerabilities found.”

Measure at **180 s**, **300 s**, and **600 s** as separate rows when the benchmark permits and resources allow; multiple seeds (target 3–5 where practical). Provide coverage, verified workflow replay, extra action/runtime cost, and failure categories. If no comparable prior run exists, clearly label a fresh baseline instead of calling it a regression or win against a historical headline.

### Tier C — Cross-framework transfer / truly held-out applications

Use at least **two structurally different authorized applications** beyond the fixture templates, with **one genuinely held out from tuning**. Favor different stacks and navigation styles: server-rendered CMS, Vue/React SPA, admin modal/iframe, and API-oriented app. Do not count a differently seeded copy of the same fixture as a genuinely new website. Distinguish known benchmark apps from genuinely held-out apps.

**Freeze code and agent prompt before opening the held-out target.** If it fails, measure and report failure first; an improvement specifically tuned to its unique code moves that target into development and requires a new held-out target.

### Tier D — End-to-end vulnerability-recall evaluation (only where permitted)

Use **the same fixed downstream tooling pipeline**, model, token/action/time budget, auth, target starting state, oracle and scoring rules across arms. Keep vulnerability answers/payloads/known vulnerable routes out of Agent 1's inputs. Run only on locally authorized disposable targets. For evaluation-only datasets, strictly follow data use terms; if that disallows iterative improvement or a specific evaluation setup, don't run it.

Measure **unique independently verified labeled vulnerabilities / all eligible labeled vulnerabilities**, not `7/8` from a selected endpoint subset when the full app has 19. Report separate:

- target availability/authorization prerequisites;
- ground-truth-known coverage of the testing scenario (for evaluator only);
- interactions reached; contracts validated; replayable workflows;
- vulnerabilities actually attempted; verified positives; unverified; confirmed false positives after manual audit;
- verified discovery-caused recalls (paired control/treatment using equal downstream budget).

**Important:** A differential signal alone is not an absolute guarantee of correctness. A manual review previously rejected a supposed White-Jotter mass-assignment confirmation caused by an unrelated marker. Perform blinded independent proof audits and negative controls before calling precision 100%.

### Required ablations

Run at equal budgets where feasible:

1. `B0`: frozen old Agent 1 behavior;
2. `B1`: improved deterministic action+observation engine;
3. `B2`: B1 + complete state graph/restoration;
4. `B3`: B2 + contract/readback recovery integrated;
5. `B4`: B3 + bounded AI discovery fallback.

If phases cannot be individually disabled, add **minimal, auditable feature flags**; do not build a separate implementation of the old system.

Report each arm on development fixtures, historical mapping benchmarks where permitted, and held-out applications. Downstream vulnerability comparison is a **secondary, fixed-harness experiment**, not a replacement for measuring discovery quality.

### Metrics: definitions, formulas, and why they matter

| Metric | Exact definition / denominator | Interpretation |
|---|---|---|
| Ground-truth task-state coverage | unique task-relevant states reached / fixture-known reachable states | Measures behavior beyond URL count. Only calculable where an independent task-state oracle exists. |
| Transition coverage | independently verified meaningful edges exercised / fixture-known reachable edges | Tests JS/modal/SPA/navigation breadth. |
| Advertised→attempted | unique candidate controls attempted / unique eligible advertised controls | Low score reveals scheduler or action execution starvation; do not confuse with overall site completeness. |
| Attempted→effect observed | actions with independently observed meaningful change / attempted actions | Low score can indicate no-ops, misclicks or weak observers; inspect breakdown. |
| Contract validation rate | validated contracts / unique discovered applicable candidate contracts | Measures execution-ready reach, NOT vulnerability recall. |
| Create→read relationship rate | verified create/read edges / eligible create operations that have an observable readback | Separate `unknown denominator` when not independently ascertainable. |
| Replay reliability | workflows that replay to equivalent task state / workflows attempted for replay, with CI | Critical for trusted downstream tests. |
| Safety violation count | unexpected target-side modifications or forbidden effects | **Must be zero**; any violation is a release blocker. |
| Discovery gain at matched cost | treatment minus baseline in validated/replayed workflows under same total budget | Main causal engineering metric. |
| End-to-end vulnerability recall | unique verified vulnerabilities / full available labeled set (independent evaluator) | Ultimate downstream impact, only where legally/contractually permitted. |
| Precision / false claim audit | independently confirmed findings / reviewed findings; count invalids and uncertain separately | Don't write “100% precision” after only observing quiet negative controls. |
| Efficiency | meaningful states, contracts, and replayable workflows per minute, browser action, network request, and model dollar | Prevents brute-force improvements from hiding runaway cost. |

Provide both **absolute values and percentages**, numerators/denominators, and raw run identifiers. Means and ranges across seeds; no CI claims on one draw. Track false state splitting/merging and target health.

### Acceptance thresholds (prospective research targets, NOT existing results)

- **P0 correctness:** all safety and status invariants; no mutation outside authorized/isolated allowed effects; unit/integration tests pass; no regression on prior fixtures.
- **P1 mechanism:** each standardized action family supported has positive, negative and replay tests; previously documented stale-handle, modal/iframe and volatile-fingerprint regressions are reproducibly prevented.
- **P2 meaningful transfer:** at least one cross-framework gain with unchanged code and prompt; no material replay/safety regression. Target >0 meaningful state/validated-workflow gain at matched budget, not simply more clicks.
- **P3 research claim:** independent held-out app evidence and repeated matched-budget evaluation; distinguish consistent gains from variance. If no gain, report it and diagnose, rather than invent an uplift threshold.
- **P4 end-to-end:** measured increase in full-denominator verified vulnerability recall, or a precise explanation why added validated workflows do not affect recall. A null result is informative; do not claim success from a diagnostic single-case flip.

---

## 10. Experimental hygiene and anti-overfitting rules

1. **No target-specific `if app == ...`, route literals, category values, label lists, framework DOM selectors, or canary foreknowledge in shared Agent 1 logic.** Temporary fixture-specific *test setup* is fine, but must not leak into the explorer.
2. A generic fix should address a **failure mechanism**, not only one observed example. Test it on a synthetic counterexample, an unrelated structural variant and an untouched holdout.
3. Changing one website's code or manually providing missing contracts is a **diagnostic oracle experiment**, not autonomous discovery success.
4. Development labels stay separate from Agent 1 inputs. Evaluators may compare against hidden ground truth **after** a frozen run. Follow any evaluation-only dataset terms.
5. No reliance on language-specific `add/new/保存/新增` wordlists as a sole classifier or safety boundary. Semantic labels may be secondary evidence only.
6. No brittle full-text fingerprints; no treating URL change as the only state signal; no `goto` after every click that invalidates the remaining action handles without re-enumeration.
7. No benchmark number without a reproducible raw artifact. No subset result presented as full-app denominator. No comparison of different budgets as a controlled ablation.
8. All security tests against disposable, authorized instances. No public scanning, no data exfiltration and no unauthorized role/credential circumvention.
9. Do not assume all six/eight “observation channels” cover every possible website. Treat channel lists as engineering taxonomies, not mathematical exhaustiveness proofs.
10. For a held-out failure, publish the diagnosis first. If it prompts a site-specific adjustment, promote the site to dev, acquire a new holdout, and evaluate again.

---

## 11. Phased execution plan with gates: implement, test, measure, decide

### Phase 0 — Repository audit + frozen baseline

**Build:** call graph; capability matrix; reproducible baselines; exact command list; target snapshots.  
**Gate:** can independently reproduce the existing unit suite and at least one browser-mapping run, or document an objective blocker.  
**If fail:** fix environment/provenance before editing exploration logic; never code from a guessed baseline.

### Phase 1 — General action and observation engine

**Build:** stable locator/resolution; interaction enumerator across main/frame/shadow/popup contexts; multi-signal observer; no-URL-change states; event correlation; action outcome facts. Reuse Agent 1's frontier.  
**Test:** fixtures A1–A4 and A10, especially no-`href` modal iframe editor and stale handle.  
**Gate:** expected controls/events and transitions discovered; no mutation; legacy tests still pass.  
**If fail:** inspect actual trace (control discovery vs attempt vs event vs state), fix the earliest real failure; no targeted path/keyword heuristic.

### Phase 2 — Robust state graph, dedup and replay

**Build:** semantic state signature, graph schema, typed unresolved queue, prerequisite edges, restoration/replay; budget accounting.  
**Test:** A7, A10 (rotating main text, same URL different modal, equivalent states across sessions, stateful unlocked workflows).  
**Gate:** replay works for expected fixture workflows and dedup doesn't merge/split counterexamples.  
**If fail:** record where restoration diverged; don't solve it by hardcoding a target's navigation sequence.

### Phase 3 — Seamless contract and readback recovery

**Build:** invoke existing `contract_discovery`, `reach_validator`, `render_discovery` on unresolved Agent 1 graph obligations; preserve method, body, headers, encoding, auth context, validated field values and readback links; no second crawler.  
**Test:** A5–A7; bare fields→validated operation; partial/no-readback stays partial; harmless content written and then restored.  
**Gate:** one ordinary autonomous Agent 1 run supplies validated, replayable operations without manually entering contract/readback values.  
**If fail:** classify `PARTIAL_CONTRACT`, `READBACK_UNKNOWN`, `AUTH_PRECONDITION_MISSING`, etc. Do not widen scope of authorization to force success.

### Phase 4 — Bounded AI discovery backup

**Build:** typed AI action interface; saturation-triggered escalation; transparent cost; feedback with exact missing observations; testable suggestions; adapter-gap reporting. Model/provider chosen by configured local availability, not hardcoded to a specific model name.  
**Test:** hide one genuinely novel workflow pattern from deterministic fixtures; compare deterministic-only vs AI at matched total budget. Include cases where AI should stop and report missing auth or unsupported canvas control.  
**Gate:** at least one measured rescue beyond deterministic reach, correct rejection of false self-reported successes, no safety regression.  
**If fail:** determine whether AI lacks evidence, executor lacks primitive, or the problem is inaccessible; fix proper layer or state limitation.

### Phase 5 — Controlled benchmark and transfer evaluation

**Build:** runnable report scripts, frozen baseline/treatment configs, standardized result JSONL and tables.  
**Test:** all eligible development fixtures; Crawl Maze/Crawlground where artifacts and terms permit; two cross-structure apps incl. genuine holdout; optional restricted downstream eval only under terms.  
**Gate:** verifiable numerators/denominators, comparable budgets, repeat runs, independent safety and evidence audits.  
**If fail:** restore target, fix measurement methodology, or honestly classify as environment/evaluation unavailable.

### Phase 6 — Consolidation and release

**Build:** docs, migration notes, green regression suite, replay artifact examples, configuration defaults, comparison report and commits.  
**Gate:** one engineer can rerun representative fixtures + comparison from checked-in instructions without access to private credentials/ground-truth labels.  
**If fail:** don't claim finished; leave clean, documented partial commits and exact blockers.

**Iteration rule:** Continue autonomously through these phases where safe and authorized. Before costly external API usage, check budget/cost policy; do not require user permission for normal debugging, code review or deterministic tests. Stop and report if a necessary action requires unprovided credentials, unauthorized access, license-violating benchmark usage, data-destructive work without rollback, or unavailable resources.

---

## 12. Decision table: what each result means and what to do next

| Result | Interpretation | What to do |
|---|---|---|
| More URLs, unchanged meaningful states/contracts | Superficial discovery lift | Improve action/state semantics; do not call it progress toward complete reach. |
| More controls observed, none attempted | Frontier/scheduler or policy gating | Inspect eligibility, budget binding, defer/suppress logic, safety policy. |
| Actions attempted, main URL unchanged, iframe/modal appeared | Observer gap if not recorded | Improve nested context and UI state capture. |
| State/transition coverage up, replay down | Restoration or over-fragmentation regression | Prioritize replay and stable state equivalence before expanding breadth. |
| Contracts extracted, server rejects benign operations | Partial executable reach | Run feedback-driven contract completion; preserve headers/values. |
| Benign create succeeds, cannot find object | Readback/context gap | Discover create→read/render relationship and required prerequisites. |
| Contract validated, downstream tool sends wrong fields | Consumer/serialization bug | Preserve validated constraints; test integration not just validator. |
| Validated workflows up, vulnerability recall unchanged | Discovery progress; downstream may be binding, or new workflows irrelevant to labeled set | Compare vulnerability attempts and full ground-truth reach; do **not** assume tools are perfect. |
| Tooling confirms with manually supplied complete reach but autonomous misses | Discovery is a demonstrated limiter **for that case** | Find first missing reach prerequisite; build generic recovery and transfer test. |
| AI repeatedly proposes same ineffective action | Saturation / poor feedback / missing capability | Change strategy, supply evidence or declare unsupported; do not add blind iterations. |
| Baseline wins on one seed, treatment wins on another | Variance | Repeat paired runs and report distribution; avoid cherry-picking. |
| Improvements only on tuned website | Overfitting unproven | Freeze code, test genuinely held-out target; report narrow scope. |
| Any unexpected database/config/account modification | Safety failure | Halt write-capable tests, restore snapshot, root-cause, add regression. |
| All fixtures pass, held-out unsupported | Capability boundary | Report exact gap; add extensible adapter in separate isolated development suite, obtain new holdout. |
| Full app recall increases at equal budget and evidence verified | Meaningful end-to-end improvement | Attribute gain to changed discovery stages; record stable result and publish-ready ablation. |

---

## 13. Mandatory report and artifacts — exact answer formats

At **every phase gate**, emit a short human-readable checkpoint with:

```markdown
### Phase N — [name]
- Commit(s): [...]
- Baseline artifact: [...]
- Treatment artifact: [...]
- Changes made (and why generic): [...]
- Deterministic tests: passed/total
- Live tests: attempted/eligible; confirmed/validated/replayable as applicable
- Safety: snapshot id, before/after diff, restoration outcome
- Cost: seconds, browser actions, network requests, model calls/tokens/$
- Regression check: none / exact regression and disposition
- Remaining failures: [machine-readable code, precise evidence, owner]
- Decision: ADVANCE / FIX_THIS_LAYER / CHANGE_STRATEGY / BLOCKED
```

### Required files (or closest existing project convention)

- `docs/agent1_capability_audit.md` — current capabilities and code ownership.
- `docs/agent1_state_graph_contract.md` — data model, statuses, edge provenance, compatibility.
- `docs/agent1_discovery_design.md` — deterministic/AI boundary and safety policy.
- `reports/agent1_discovery_baseline.json` and `reports/agent1_discovery_treatment.json` — immutable run configs and totals.
- `reports/agent1_discovery_events.jsonl` — action-level event/evidence and failure codes, sensitive data redacted.
- `reports/agent1_discovery_comparison.md` — tables, interpretation, ablations and limitations.
- Reproducible fixture generators, unit/integration tests and minimal rerun commands.

### Required tables in final report

**A. Capability table**

| Capability | Before | After | Evidence | Tested on held-out site? | Limitation |
|---|---|---|---|---|---|
| JS control→modal iframe | ... | ... | run/trace | yes/no | ... |
| SPA client route | ... | ... | ... | ... | ... |
| Form/contract completion | ... | ... | ... | ... | ... |
| Create→read relation | ... | ... | ... | ... | ... |
| Stateful replay | ... | ... | ... | ... | ... |
| Visual/unsupported adapter | ... | ... | ... | ... | ... |

**B. Matched-budget benchmark results**

| Target | Arm | Commit | Auth | Time/actions/tokens | Meaningful states | Transitions | Valid contracts | Replayable | Safety diffs | Verified vulns / full denominator |
|---|---|---|---|---|---:|---:|---:|---:|---:|---|
| ... | B0/B1/B2/B3/B4 | ... | ... | ... | ... | ... | ... | ... | ... | ... |

**C. Remaining blockers**

| Target/feature | First failed stage | Failure code | Observed evidence | Generic proposed fix | Does fix require new adapter? | Tested? |
|---|---|---|---|---|---|---|

**D. Ablation attribution**

| Change | What it unlocked | Before→After | Matched conditions? | Stable across seeds? | Held-out transfer? |
|---|---|---|---|---|---|

### Response language rules

Use **CONFIRMED** only for independently observed effects with documented admissible evidence. **VALIDATED** only for a benign operation plus readback/appropriate witness. **REPLAY_VERIFIED** only for successful repeat execution from equivalent start state. **PARTIAL** for incomplete operation. **UNVERIFIED** for unproven security conclusion. **BLOCKED** with explicit policy, environment, access or adapter reason. **NOT_RUN** when an evaluation was not performed. **NO_CHANGE** for matched score ties.

Never use: “all websites covered,” “100% precision,” “the only remaining bottleneck,” “safe because it's only a GET,” “the tool didn't fabricate so its positives must be true,” or “all 19” when only selected endpoints were executed.

---

## 14. Final hand-off checklist

- [ ] I inspected the real repository and preserved existing functionality.
- [ ] I mapped current action types, observation channels, graph statuses, replay and safety policies.
- [ ] There is one Agent 1 frontier/state graph, not a competing discovery crawler.
- [ ] No-URL-change state, modal/iframe, SPA routing, popup, shadow-root and visual-fallback behavior are accounted for.
- [ ] Candidate control execution uses resilient locators and re-enumeration, not stale handles.
- [ ] “Observed” is never conflated with “executed”; missing contracts remain partial.
- [ ] Contract completion and create→read/render recovery consume Agent 1 evidence and preserve all execution constraints.
- [ ] Replay is independently verified; browser back/negative controls are not assumed equivalent resets.
- [ ] Read-only and authorized-write modes have tested, monitored, and restorable boundaries.
- [ ] AI fallback is evidence-driven, bounded, observable and invoked only when justified.
- [ ] New capability was tested on counterexamples and genuinely held-out software; no site hardcodes leaked.
- [ ] Every benchmark table has budget, configuration, raw run references, and honest denominator.
- [ ] Restricted evaluation-only datasets were not used for optimization/training in violation of their terms.
- [ ] The final report separates discovery improvement from downstream vulnerability improvement.
- [ ] All changes are committed with passing tests; exact remaining limitations are reported.

---

## 15. Useful technical references (not a mandate to replace current code)

- Crawljax state-based crawling approach: https://github.com/crawljax/crawljax and the state-change paper: https://repository.tudelft.nl/record/uuid:f7a5f58d-5d36-4105-8ac2-385c0f18cf1a . Learn from the model of UI states and event-triggered transitions; retain Agent 1's existing implementation unless evidence justifies change.
- Playwright locator stability and open Shadow DOM limitations: https://playwright.dev/docs/locators .
- Playwright frame tree and nested interaction: https://playwright.dev/docs/frames .
- Playwright network observation/interception: https://playwright.dev/docs/network .
- Playwright dialogs and action-blocking caveat: https://playwright.dev/docs/dialogs .
- WebExploitBench published usage restrictions (evaluation only; no training/optimization): https://huggingface.co/datasets/AgentCyberRange/WebExploitBench/blob/main/README.md . Read terms before any use. Do not treat this as an optimization dataset.

---

## 16. Begin now — exact operating instruction

1. **Do not start by writing a new crawler, changing exploitation tools, or tuning hardcoded examples.**
2. Inspect the code, emit the Phase 0 audit and frozen baseline, then implement Phases 1–6 with small testable commits.
3. After each fix, prove the observed mechanism on controlled fixtures, then use a different structure and held-out application to test transfer.
4. Execute as much as is safely and legally possible in the present environment. If a target, credential, benchmark permission or tool is missing, complete the remaining useful work and report `NOT_RUN` with an exact reason; never fabricate success.
5. **Prioritize quality of validated, replayable workflows over superficial URL totals.**
6. The final answer must give the requested comparison tables, runnable commands, results with raw artifacts, failure diagnoses, commit hashes, and a clear next engineering decision—not just “tests green” or “we should build X.”

**Success means:** an unfamiliar, authorized web application can be explored through the same reusable action/observation machinery, unresolved operations are systematically pursued or explicitly diagnosed, recoverable workflows become executable and replayable, and the downstream testing system receives better reach information without target-specific hints. Whether that produces more verified vulnerabilities is measured independently, not assumed.
