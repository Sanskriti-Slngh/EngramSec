# Agent 1 — Comprehensive Application & Operation Discovery

**Status:** architecture investigation (audit + design). **Not** an implementation. No production
discovery behavior was changed; no frozen defaults were touched; no benchmark campaign was launched.
**Date:** 2026-11-26. **Author:** research session (grounded in code + real artifacts, not summaries).

> Builds on, and does not duplicate, the existing `AGENT1_GENERAL_DISCOVERY_BUILD_SPEC.md`,
> `docs/agent1_capability_audit.md`, `docs/agent1_discovery_design.md`, and
> `docs/agent1_state_graph_contract.md`. Where those already specify a mechanism, this document
> audits it against the code and the *real* Agent-1 output graphs, and sharpens the priority order
> with new evidence.

---

## 1. Executive summary

**The diagnosis in the integration retrospective — "Agent 1 maps the visible application but not the
underlying server-side functionality" — is correct, but it is two different failures, not one, and
only one of them is a missing capability.** Verified against the real `agent1/outputs/{siyucms,comfyui}/graph_a.json`:

| Missed operation (example, not a target) | Earliest failure point | Why (from the actual artifact/config) |
|---|---|---|
| SiyuCMS `/index/team.html` (SQLi) | **NOT_SELECTED / SCOPE** | Run `start_url = /admin`; **0** `/index/*` request-surfaces captured; 30 public controls advertised, **0 executed** under an 80-action budget. The public front-end was essentially not explored. |
| SiyuCMS `/admin/upload` (UEditor catchimage SSRF) | **NOT_ADVERTISED** | Absent from every section. An XHR fired *inside a bundled rich-text editor* only when its "catch remote image" feature is used; never triggered, never statically reconstructed. |
| ComfyUI `/view` (arbitrary file read) | **NOT_ADVERTISED** | Absent. Gated on generating/displaying an image; `allow_canvas_execution = False`. URL is **dynamically constructed** (`/view?filename=…`), so passive reference extraction never saw a literal. |
| ComfyUI `/manager/queue/install_model` (SSRF) | **NOT_ADVERTISED** | Absent. A manager-extension POST behind a button; never clicked, never statically reconstructed. |

**What is NOT broken (verified):** the network-observation layer is *complete* — it captures every
request the browser issues, including `fetch`/XHR (ComfyUI recorded 22 `/api/*` surfaces, method and
status included). None of the four misses is `NOT_OBSERVED` or `NOT_REPRESENTED`.

**What IS missing (verified):** (a) **active exercise of operation-triggering interactions** that are
not plain links/forms — editor actions, SPA/canvas operations, manager/API buttons; (b) **promotion
of static JavaScript analysis into operations** — `resource_spider.py` extracts URL references but
"never guesses routes," and *zero* request-surfaces in the real graphs carry a static-extraction
provenance; (c) **selection/budget/scope** so advertised-but-unexecuted operations (1,328 for
SiyuCMS) and the public origin are actually reached.

**Single most important architectural change (§14):** add an **operation-centric discovery layer** —
a method-aware **Operation Graph (Graph B)** fed by two new sources that reuse the existing engine:
an **active operation-trigger pass** (fire editor/SPA/manager/API controls and record the XHR they
cause) and an **upgraded static API-reconstruction pass** (promote `resource_spider` references and
API-client/route definitions into *candidate* operations, status `INFERRED`, to be confirmed by
observation/replay). Graph B links to the existing State Graph (Graph A). **Keep the crawler,
scheduler, restoration and verifier untouched** behind feature flags until each pass shows measured
recall gains.

**Answers to the six final questions are in §16.**

---

## 2. Existing architecture inventory

Traced from code under `agent1/` (11,989 LoC). "Reuse or extend?" is the audit's verdict.

| Component | File (LoC) | What it discovers | Limitation (verified) | Verdict |
|---|---|---|---|---|
| **Explorer / crawler** | `crawl/explorer.py` (5,579) | Pages, routes, DOM controls (links, buttons, forms, ARIA, inline handlers), SPA route changes, state-aware frontier, action execution | Executes only what it decides to click within `max_browser_actions` (80); advertised backlog huge (1,328). No *operation*-level model — a clicked control's XHR is captured but not first-class. | **Reuse** (driver) + extend outputs |
| **Runtime listener observer** | `crawl/listeners.py` (412) | `addEventListener` click-family handlers via DevTools `getEventListeners` (controls DOM semantics miss) | Click-family only; does not enumerate editor/canvas-internal operations; never reads handler bodies (so no endpoint reconstruction). | **Reuse** |
| **Resource spider (static)** | `crawl/resource_spider.py` (1,883) | URL references literally present in HTML/JS/XML bodies, via tree-sitter JS AST | By design "never guesses routes"; does not reconstruct **dynamically-built** URLs or API-client method tables; **not promoted into request-surfaces** (0 static-provenance surfaces in real graphs). | **Extend** (the key lever) |
| **Bounded HTTP** | `crawl/bounded_http.py` (235) | Memory-bounded passive GET for the spider (streamed, scope-checked, session-consistent) | GET-only, passive; not an operation executor. | **Reuse** |
| **Write policy** | `crawl/write_policy.py` (76) | Request-level gate for non-safe methods (`read_only` / `disposable` / legacy) | Correctly conservative; under-execution of POST/PUT/DELETE means few write *operations* are observed (2 POST of 518 for ComfyUI). | **Reuse** |
| **Replay scheduler** | `crawl/replay_scheduler.py` (206) | Re-executes recorded workflows (structure lane + shallow lane) to *validate* reachable ops | Validates what was recorded; cannot validate operations never recorded. | **Reuse** |
| **Restoration** | `crawl/restoration.py` (381) | Re-establishes a page state to run a pending action (`strict` / `contract`) | State re-establishment, not operation discovery. | **Reuse** |
| **Auth capture / cookies** | `crawl/auth_capture.py` (160), `cookies.py` (171) | Login flows, session/storage state, cookie sync host↔browser | Works; one session context per run is common. | **Reuse** |
| **Providers** | `crawl/providers.py` (116) | Deterministic form-plan ordering (no LLM) | Deterministic by design. | **Reuse** |
| **Graph schema** | `graph/schema.py` (1,108) | Pydantic model; `EvidenceStatus` = ADVERTISED / OBSERVED / REPLAY_VALIDATED / FAILED / UNRESOLVED / NOT_TESTED | State/control-centric; **no first-class Operation entity** with method+encoding+precondition+effect. | **Extend** |
| **Exporter** | `graph/exporter.py` (744) | Builds `graph_a.json` (nodes, edges, request_surfaces, advertised_unexecuted, replays, …) | Emits request-surfaces as a flat observed list; operation provenance limited to `sent_by`. | **Extend** |
| **State / behavior** | `graph/state.py` (224), `action_behavior.py` (61), `revision.py`, `search.py` | DOM-state grouping, behavior revisions, frontier search | Good state abstraction for Graph A. | **Reuse** |

**Conclusion:** the engine, observation, auth, replay, restoration, and status scaffolding already
exist and are solid. The gap is an **operation layer** on top, and **two under-exploited sources**
(active triggering; static reconstruction). This is extension, not a rebuild.

---

## 3. Current discovery pipeline and data flow (verified)

```
start_url ──▶ Explorer (Playwright) ──▶ DOM snapshot ──▶ control enumeration
                     │                        │              (links/buttons/forms/ARIA/
                     │                        │               inline handlers + DevTools listeners)
                     │                        ▼
                     │                 frontier scheduler (fair_frontier_scheduling)
                     │                        │  pick control within max_browser_actions
                     ▼                        ▼
         network interception ◀──────── execute action (click / submit / JS-driven write)
         (write_policy gate)                  │
                     │                        ▼
                     ▼                  before/after multi-signal observation → State node + edge
          every browser request                 │
          recorded: method, url,                 ▼
          params, status, sent_by          replay_scheduler validates recorded workflows
                     │                           │
                     ▼                           ▼
         resource_spider (static, passive) ── exporter ──▶ graph_a.json
         extracts URL refs from bodies            (request_surfaces = OBSERVED only;
         (NOT promoted to surfaces)                advertised_unexecuted = seen-not-run controls)
```

**Two data-flow facts that explain the misses (both verified in the artifacts):**

1. **`request_surfaces` contains only browser-*executed* traffic.** Every one of the 518 ComfyUI
   surfaces has `sent_by ∈ {browser_initial, browser_persistent_restore, browser_action}`; ~511 are
   passive page-load fetches, ~7 are action-caused, **0** are static-extracted, **0** replay-validated.
2. **The static spider's output never reaches the operation inventory.** It extracts references but
   the exporter does not emit them as (candidate) operations, so a dynamically-constructed endpoint
   the browser never happened to call is invisible downstream.

---

## 4. Analysis of the missing Agent 2 operations (evidence, not assertion)

Method: searched every section of the real graphs for each operation; read the run `config`.

- **SiyuCMS `/index/team.html`** — `"/index/team"`: **0** occurrences anywhere. `request_surface`
  path roots = `{/static: 85, /admin: 17, /uploads: 2}` — **no `/index/*` at all**. `start_url =
  http://localhost:61663/admin`. 30 controls targeting `/index/*` sit in `advertised_unexecuted`,
  **0 executed**. → The public origin where the SQLi lives was in scope but deprioritized under
  budget. **NOT_SELECTED** (with a SCOPE component: an admin start URL).
- **SiyuCMS `/admin/upload` / `ueditor` / `catchimage`** — **absent from every section.** This is a
  third-party rich-text-editor XHR that fires only on a specific in-editor interaction. Clicking
  links/forms never reaches it; passive extraction of the bundled editor did not yield the literal.
  **NOT_ADVERTISED.**
- **ComfyUI `/view`** — absent. `allow_canvas_execution = False`, so no graph was queued, no image
  produced, and the frontend never built the `/view?filename=…` request. The URL is composed at
  runtime, so static reference extraction had no literal to find. **NOT_ADVERTISED.**
- **ComfyUI `/manager/queue/install_model`** — absent; only `/api/customnode/installed` matched
  "install". A manager-extension POST behind a UI button that was never activated. **NOT_ADVERTISED.**

**Cross-cutting evidence:** both runs used `max_browser_actions = 80`, `max_seconds = 90`,
`model_provider = none`; SiyuCMS advertised **1,328** controls and executed a small fraction. The
observation layer did its job on everything the browser actually did.

---

## 5. Five discovery capability categories (what exists, what's missing)

### A. Browser & navigation discovery — **strong, keep.**
Pages, links, buttons/custom controls, forms, JS-triggered interactions, modals, iframes, SPA state,
auth-dependent pages, dynamically-revealed controls are covered by `explorer.py` + `listeners.py` +
restoration. *Gap:* breadth under budget (selection), not mechanism.

### B. HTTP operation discovery — **the major priority; partially present.**
Every browser request is observed with method + params + status; GET/POST/multipart/JSON/XHR/fetch
are captured *when the browser issues them*. **Missing:** (1) operations never issued because the
triggering interaction wasn't performed; (2) a first-class **operation** identity (one URL × method ×
auth-context × shape = distinct operation) — today surfaces are keyed by URL+method but not modeled
as operations with preconditions/effects; (3) promotion of statically-reconstructed endpoints.

### C. Dynamic JavaScript discovery — **present but passive; the key under-exploited lever.**
`resource_spider.py` (tree-sitter AST) extracts URL references in bodies; `javascript_reference_parser
= ast`. **Missing:** (i) usage-aware extraction (JSluice-style — a URL *argument to `fetch`* vs an
incidental string), (ii) API-client method tables and `fetch`/XHR/axios call sites with method+path,
(iii) client-side route tables (React/Vue/Angular router configs — declared, incl. auth-hidden), (iv)
`.map` source recovery, (v) WebSocket endpoints, and — the cheapest, highest-precision and currently
unused — (vi) **protocol introspection / well-known specs** (GraphQL introspection, `/openapi.json`,
`/.well-known/`, `sitemap.xml`). All become **INFERRED candidate operations**, never promoted past
INFERRED without observation/replay (soundiness rule, §9).

### D. State & workflow discovery — **present for recorded flows; needs operation edges.**
Replay + restoration + `functional_workflows` capture login→op, create→read when *observed*. **Missing:**
explicit operation-level dependency edges (produces/consumes, precondition state) linking Graph A
transitions to Graph B operations.

### E. Background & asynchronous functionality — **largely absent.**
No queue/worker/webhook/polling model. ComfyUI `install_model` and the earlier `comfyui-006` SSRF are
exactly this: a request accepted now, effect later. **Missing:** an async-operation representation
(`synchronous=false`, deferred-effect readback, poll/callback follow-up) so a 2xx is not mistaken for
completion and a delayed effect is not mistaken for failure.

---

## 6. Existing techniques and research

Deterministic-first survey. Operations have **three independent evidence sources** — protocol
introspection/specs, static bundle analysis, and observed traffic — and the design fuses all three
rather than privileging crawling. (Full survey with per-technique scoring and citation-verification
notes is retained in the project research notes; condensed here to the design-relevant core.)

**6.1 Dynamic crawling & state-space exploration.**
- *Crawljax* (Mesbah et al., ACM TWEB 6(1), 2012; ICWE 2008) — state-flow graph: DOM states as nodes,
  firing events as edges. The canonical crawling baseline; Agent 1's explorer already is this shape.
- *State equivalence / near-duplicate detection* (Yandrapally, Stocco & Mesbah, ICSE 2020) — the
  single most consequential knob; no threshold generalizes. Agent 1 can key states on **observed
  request signatures** (method+route-template), often cleaner than DOM diffing.
- *jÄk* (Pellegrino et al., RAID 2015) and *Black Widow* (Eriksson, Pellegrino & Sabelfeld, IEEE S&P
  2021) — hook `addEventListener`/XHR/fetch and track **inter-state data dependencies**; report
  +86% surface / +63–280% coverage over prior crawlers. This is what a serious Playwright crawler
  should look like; validates the **active operation-trigger pass** (§11 Phase 3).
- *Enemy of the State* (Doupé et al., USENIX Security 2012) — infers the **server-side** state machine
  by replaying requests and differencing responses. The deterministic route to server-state workflow
  edges; the proxy already records request→response pairs.

**6.2 REST/HTTP API discovery.**
- *RESTler* (Atlidakis, Godefroid & Polishchuk, ICSE 2019) — stateful API fuzzing whose reusable core
  is **producer/consumer dependency inference** (A produces id `x`, B consumes it → B after A).
- *RestTestGen ODG* (Viglianisi et al., ICST 2020) / *Morest RPG* (Liu et al., ICSE 2022) — the
  **Operation Dependency Graph / property graph is the directly reusable schema** for Graph B (§8).
- *APICARV* (Yandrapally et al., ICSE 2023) and traffic→OpenAPI tooling (APIClarity, mitmproxy2swagger)
  — reconstruct operations from **observed traffic**: path-template clustering, parameter-type
  inference, example payloads. **The closest existing blueprint for Agent 1's pipeline** (browser +
  proxy → carve operations); validates §11 Phase 1. Caveat: captures carry secrets → store names/shapes
  only (already our policy).
- *Protocol introspection / well-known specs* — GraphQL introspection (and `clairvoyance` when
  disabled), `/openapi.json`, `/swagger.json`, `/.well-known/`, `sitemap.xml`. When present these give
  an **exhaustive operation catalog for ~one request** — the cheapest, highest-precision source;
  **try first on every origin** (new input to §11 Phase 2 and §5-C).
- *EvoMaster* (Arcuri et al.) — evolutionary API test-gen; white-box instrumentation breaks our
  black-box/container posture → **not adopted**; reference only.

**6.3 Static JS analysis for endpoints.**
- *LinkFinder* (regex) — fast, noisy first pass. *JSluice* (BishopFox, tree-sitter AST) — judges URLs
  "by how they are used," higher precision; the recommended upgrade over the current passive extractor.
- *Route tables & source maps* — parse React/Vue/Angular router configs (declared routes, incl.
  auth-hidden) and unpack exposed `.map` files (`sourcesContent`) to recover API-client modules.
  Seeds the crawl frontier with a **target list to confirm**.
- *Soundiness manifesto* (Livshits et al., CACM 2015) — practical static analysis is "soundy": it
  under-approximates `eval`/reflection/**runtime-assembled URLs** (exactly `/view?filename=…`). The
  principled basis for the **INFERRED-is-a-lead, confirm-dynamically** rule (§9).

**6.4 Workflow mining & model inference.**
- *L\** (Angluin, 1987) / *model learning* (Vaandrager, CACM 2017) / *LearnLib* (Isberner et al., CAV
  2015) — actively learn an exact **minimal** state machine; needs a clean **reset** + a bounded
  abstract alphabet, so best on a *scoped* sub-workflow (cart lifecycle), not the whole app.
- *Process mining / Alpha* (van der Aalst et al., IEEE TKDE 2004) — **passively** mine a workflow model
  from an event log; requires **case correlation** (session/subject/resource id). If the proxy log is
  correlated into cases, this yields the workflow layer with no extra interaction — the low-cost default.
- *MBT taxonomy* (Utting et al., STVR 2012) — framing for model-vs-learn choices (reference).

**6.5 Interaction/response-driven discovery (most Agent-1-native).**
- *Hidden-web form submission* (Raghavan & Garcia-Molina, VLDB 2001) — reach write/query ops behind
  forms; the hard part is **valid input values** (a natural, bounded AI-insertion point).
- *Producer/consumer (create→read) inference* — match response fields (ids/tokens/URLs) to later
  request params over the proxy log; **the deterministic engine that turns observed operations into
  the directed workflow graph.** Run continuously (§11 Phase 3).
- *Differential / metamorphic observation* (Chen et al., 1998; Segura et al. survey, IEEE TSE 2016) —
  bracket each action with before/after reads to classify read-vs-write and attribute effects.
- *Async/background* — **the genuine open frontier.** Deterministic handles: observe **polling** and
  **SSE/WebSocket** at the proxy; infer a deferred job from a status endpoint flipping `pending→done`.
  **Causal attribution of long-latency effects and external webhooks has no deterministic solution** —
  the precise, well-scoped boundary where a bounded learned/heuristic layer later earns its place (§16-Q6).

**6.6 Condensed integrability table.**

| Technique | Discovers well | Integrability into Agent 1 |
|---|---|---|
| Crawljax / state-flow | Client UI states, SPA nav | Native (already the explorer) |
| State equivalence (ICSE 2020) | Finite dedup'd graph | Support module; key on request signatures |
| jÄk / Black Widow (2015/2021) | JS handlers, dyn URLs, inter-state deps | Strong → **active trigger pass** |
| Enemy of the State (2012) | Server-side state/workflow | Strong → replay+diff via proxy |
| RESTler / ODG / RPG (2019–22) | API op **dependency graph** | **Graph B schema + dep inference** |
| APICARV + traffic→OpenAPI (2023) | Exercised ops, templates, types | **Blueprint → Phase 1** |
| GraphQL introspection / well-known | Entire op catalog (when present) | **Try first; Phase 2** |
| JSluice / route tables / source maps | Declared routes + API clients | **Phase 2 static reconstruction** |
| Soundiness (2015) | (principle) confirm-dynamically | Design rule for INFERRED status |
| L\* / LearnLib (1987/2015) | Minimal workflow automaton | Partial; scoped sub-workflows only |
| Process mining / Alpha (2004) | End-to-end workflows | Strong **if** proxy events case-correlated |
| Hidden-web forms (2001) | Ops behind forms | Core; value-gen is the gap |
| Producer/consumer inference | Workflow **edges** | **Graph glue over proxy log** |
| Differential/metamorphic | Operation **semantics** | Direct; bracket actions with reads |
| Async/background (open) | Polling/SSE/WS; job existence | Proxy-observable; attribution unsolved |

**Design implications (drive §7–§11):** (1) fuse spec/introspection + static + traffic, never trust
one; (2) the **operation-dependency graph** (ODG/RPG) is the reusable schema, not the fuzzing; (3)
**APICARV** anchors the pipeline (traffic-carved operations); (4) server-state/workflow need **active
effect-driven observation** (replay+diff, metamorphic bracketing, scoped L\*, or case-correlated
process mining); (5) reserve non-deterministic methods for the provable residues — **async attribution**
and **valid input-value generation**.

> _Citation hygiene: primary-venue details for Crawljax, Near-Duplicate, jÄk, Black Widow, Enemy of
> the State, RESTler, APICARV, L\*, LearnLib, Soundiness, Hidden-Web, and the MBT taxonomy were
> verified to venue/author records. A few bibliographic specifics (EvoMaster TOSEM volume/year; Alpha
> TKDE page; the metamorphic-testing 1998 report; RestTestGen's STVR extension) rest partly on
> secondary sources and should be re-checked before any external publication._

---

## 7. Proposed graph architecture

**Recommendation: keep ONE exploration system and ONE persisted graph, but give it two typed
projections** — do **not** build a second crawler or a second store. The `AGENT1_GENERAL_DISCOVERY_BUILD_SPEC.md`
"one exploration system, one graph" boundary is correct and is preserved here.

- **Graph A — Application State Graph** (exists today): pages, browser states, auth contexts, menus,
  modals, frames, navigation transitions, visible controls. Unchanged.
- **Graph B — Application Operation Graph** (new projection): HTTP operations as first-class nodes,
  with method, URL template, parameters, encoding, headers, auth context, preconditions, effects,
  readback, dependencies, sync/async. Populated from three sources that all reuse the existing engine.

**The link is the control→operation→effect chain Agent 1 already partially records:**

```mermaid
graph LR
  subgraph A["Graph A — State"]
    S1[state: /admin editor page] -->|click 'catch image'| S2[state: editor w/ image]
  end
  subgraph B["Graph B — Operation"]
    OP1["op: GET /admin/upload?action=catchimage&source[]=URL\nencoding=query · auth=admin · async=false"]
    OP2["op: GET /index/team.html?title=…\nauth=anon · effect=renders team records"]
    OP1 -->|produces| EF1["effect: server fetches URL (SSRF)"]
  end
  S1 -. control triggers .-> OP1
  OP1 -. observed on .-> S2
```

Every Graph A control that issues a request points at the Graph B operation it triggers; every Graph B
operation points back at the state(s) it was observed in and the effect/readback that confirmed it.
This is the "button → operation → object → read → public render" chain the brief asks to represent.

**Why a projection, not a new store:** the exporter already assembles `nodes`, `edges`,
`request_surfaces`, `replays`. Graph B is a typed re-keying of request-surfaces into operations plus
the new candidate operations from static reconstruction — one producer, no drift (consistent with the
repo's "one fact, one producer" rule).

---

## 8. Operation schema proposal

A new `Operation` entity in `graph/schema.py` (Graph B node). Record only non-sensitive fields
(no passwords, session secrets, or application data values — parameter **names** and shapes only).

```python
class Operation(BaseModel):
    op_id: str                       # stable: hash(method, url_template, auth_context, encoding)
    method: str                      # GET|POST|PUT|PATCH|DELETE|…
    url_template: str                # "/view?filename={}" — path + param KEYS, values redacted
    parameter_names: list[str]
    encoding: Literal["query","form","multipart","json","raw","graphql","ws"]
    required_headers: list[str] = [] # e.g. ["X-Requested-With"] (names only)
    auth_context: str                # "anon" | "admin" | "<role>" — context label, not credentials
    preconditions: list[str] = []    # state/op ids that must hold first (login, create, …)
    effect: Optional[str] = None     # observed effect class (created|rendered|fetched-url|deleted|…)
    readback: Optional[str] = None   # op_id/locator that observes the effect
    dependencies: list[str] = []     # produces/consumes edges to other op_ids
    synchronous: bool = True         # false => deferred (queue/worker/webhook/poll)
    status: OperationStatus          # see §9
    discovery: list[OpProvenance]    # how + where discovered (one per source)
    observations: list[str] = []     # request-surface ids this op was seen as
```

**Operation identity (the brief's explicit requirement):** one URL may host many operations. Key an
operation by `(method, url_template, auth_context, encoding)` — a POST edit and a GET read on the same
path are **distinct** operations; `/view?filename=a` and `/view?filename=b` are **instances of the
same** operation (same template). This splits where the brief wants splitting and merges where it
wants merging (Type-1 "instances vs distinct ops").

---

## 9. Provenance & confidence model

The existing `EvidenceStatus` (ADVERTISED/OBSERVED/REPLAY_VALIDATED/FAILED/UNRESOLVED/NOT_TESTED) is
retained for Graph A controls. For **operations**, adopt the brief's six-level ladder, mapped so no
level is reachable without its evidence:

| OperationStatus | Meaning | Evidence required | Maps from today |
|---|---|---|---|
| `INFERRED` | reconstructed from static analysis only | a reference/route/API-client def; **never executed** | (new — static spider output) |
| `OBSERVED` | seen in real network traffic | a captured request (`sent_by`) | request_surface |
| `REPRODUCED` | the request was re-issued | a replay that re-sent it | replay record |
| `EXECUTABLE` | reproduced with a well-formed contract | complete method+encoding+required fields accepted (2xx/!4xx-shape) | contract + outcome |
| `VALIDATED` | effect independently observed | a readback/effect distinct from the server's own success string | functional_workflows |
| `REPRODUCIBLE` | validated twice in fresh context | ≥2 independent validations | replay structure-verified |

**Hard rule (soundness):** a statically-INFERRED operation is a *lead*, never a finding. Promotion
requires the corresponding evidence tier; a static reference that never produces an observed request
stays `INFERRED` and is reported as such (recall lead, not a claimed operation). This mirrors the
verifier-side discipline already used on the Agent-2 side (effect-based, no self-report).

**Provenance per operation** records, for each source: how discovered (navigation / listener / active
trigger / static-JS / API-client-def), whether observed in traffic, whether reproduced, the HTTP
method+template, parameter names + encoding, auth context, preconditions, observed response class,
established state change, readback, and sync/async — exactly the 13 provenance items the brief lists.

---

## 10. Bottleneck classification (the four misses, with the full taxonomy)

| Operation | NOT_ADVERTISED | NOT_OBSERVED | NOT_REPRESENTED | NOT_SELECTED | NOT_EXECUTABLE | CONTRACT_INCOMPLETE | AUTH_BLOCKED | STATE_BLOCKED | EFFECT_UNOBSERVED | ASYNC_UNRESOLVED |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| siyucms `/index/team.html` | | | | **■** | | | | (scope) | | |
| siyucms `/admin/upload` (UEditor) | **■** | | | | | | | ■ (editor state) | | |
| comfyui `/view` | **■** | | | | | | | ■ (no image) | | |
| comfyui `install_model` | **■** | | | | | | | | | ■ (deferred) |

**Reading:** 3 of 4 are `NOT_ADVERTISED` → a *missing discovery mechanism*; 1 of 4 is `NOT_SELECTED`
→ a *scheduling/scope decision*. None is `NOT_OBSERVED`/`NOT_REPRESENTED`. **Therefore changing the
scheduler alone cannot recover `/admin/upload`, `/view`, or `install_model`** — they need new
triggering/reconstruction mechanisms (§11). This is the proof the brief asks for that we are facing
missing capabilities, not merely poor exploration, for the operation-level misses.

---

## 11. Proposed implementation phases (small, independently measurable, flagged OFF)

Each phase is behind a feature flag, preserves all validated capabilities, and is gated on a measured
recall gain on deterministic fixtures before it touches a real target.

- **Phase 1 — Operation projection (representation only, no new crawling).** Emit Graph B from
  existing `request_surfaces` (re-key to operations; keep provenance). *Risk: none to behavior.*
  *Metric: operation count/identity correctness on fixtures.* Flag `emit_operation_graph`.
- **Phase 2 — Static + protocol reconstruction → INFERRED operations.** (a) **Try protocol
  introspection / well-known specs first** on every origin — GraphQL introspection, `/openapi.json`,
  `/swagger.json`, `/.well-known/`, `sitemap.xml` — the cheapest, highest-precision catalog (one
  request). (b) Upgrade `resource_spider` to **JSluice-style usage-aware** extraction + **router-config
  parsing** (declared routes) + **`.map` probing** (API-client modules), emitting `fetch`/XHR/axios
  call sites as **INFERRED** candidate operations (never promoted without observation, per soundiness).
  *Metric: operation recall lift + false-inference rate.* Flag `infer_operations_from_js`.
- **Phase 3 — Active operation-trigger pass + dependency inference.** A bounded pass that fires
  operation-bearing controls the normal frontier skips (editor actions, SPA/manager/API buttons,
  `allow_canvas_execution` where authorized) and records caused XHR → OBSERVED; and **producer/consumer
  inference** over the proxy log (match response ids/tokens → later request params) to build Graph B
  dependency edges. Reuses the frontier + write_policy; adds an *operation-coverage* objective so
  advertised-but-unexecuted ops are prioritized. *Metric: OBSERVED operation recall + dependency-edge
  precision; fixtures (B)(C)(G).* Flag `active_operation_triggers`.
- **Phase 4 — Async/deferred operation model.** Represent `synchronous=false`, schedule a deferred
  readback/poll after worker processing. *Metric: async-workflow completeness; fixture (H).* Flag
  `async_operation_followup`.
- **Phase 5 — Scope/selection fix for public origins & op backlog.** Operation-coverage scheduling +
  multi-origin start (public ∪ admin) under the same budget. *Metric: fraction of advertised ops
  executed; the team.html-class miss.* Reuses the scheduler; no rewrite.
- **Phase 6 — Bounded AI backup (only if §16-Q6 triggers).** Deterministic-first; AI only for
  genuinely open-ended reconstruction a parser cannot do, behind a budget. Not in this cycle.

---

## 12. Benchmark design and metrics

Four independent levels (the brief's), matched budgets, fixed seeds, held-out structures. Reuses the
existing fixture harness (`tests/fixtures/…`) and benchmark tiers A–D from the BUILD_SPEC.

- **M1 Operation recall** = discovered distinct operations / independently-established distinct
  operations (method-aware; instances of one template not double-counted).
- **M2 Contract completeness** = operations with correct method+params+encoding+required headers+auth+
  preconditions / discovered operations.
- **M3 Workflow completeness** = workflows executed **and** effect independently observed / relevant
  workflows.
- **M4 Downstream value (ultimate)** = independently **CAGE-confirmed** Agent-2 findings when fed the
  new artifact − baseline. This reuses the Arm A/B/C harness (`tooling/arm_experiment.py`): the
  decisive test is whether Arm B/C **reach** rises so that Agent-2 confirms ops it cannot today.

Secondary: time-to-discover, browser actions, restoration cost, network requests, model calls, false
equivalence, duplicate operations, invalid contracts, unresolved workflows, coverage by operation
family.

**Fixtures (deterministic, local; build/tune here — never against vuln labels):** (1) server-rendered,
(2) SPA, (3) AJAX-heavy, (4) modal/iframe, (5) multipart upload, (6) auth-dependent ops, (7) ops not
in visible navigation, (8) async job workflow, (9) multiple methods on one route, (10) similar-but-
distinct operations. Held-out structural variants test transfer. **The SiyuCMS/ComfyUI misses are used
only to characterize the existing failure; their endpoints are never hardcoded.**

---

## 13. Risks and trade-offs

- **Static over-inference (false operations).** Mitigation: INFERRED is a lead, never a finding;
  measure false-inference rate; never promote without observation.
- **Active triggering causing writes/side-effects.** Mitigation: all triggers pass the existing
  `write_policy` (`disposable`, benign/reversible only); no new bypass; destructive routes still
  aborted.
- **Budget blow-up** (more actions → slower). Mitigation: operation-coverage objective replaces blind
  breadth; strict per-pass caps; measure actions/op.
- **Graph drift / two stores.** Mitigation: Graph B is a projection from one producer, not a parallel
  store.
- **Overfitting to two apps.** Mitigation: held-out fixtures; no label tuning; claims require transfer.
- **SPA/canvas execution risk.** Mitigation: `allow_canvas_execution` stays opt-in and authorized-env-
  only.

---

## 14. Recommended first implementation milestone

**Milestone 1 = Phase 1 + Phase 2 (representation + static reconstruction), flags OFF by default.**

Rationale: it is the lowest-risk, highest-information step — it changes **no** runtime crawling
behavior, yet it (a) makes operations first-class so M1–M4 become measurable, and (b) tests the single
cheapest hypothesis for the `NOT_ADVERTISED` misses: *can static JS reconstruction surface `/view`,
`install_model`, and the UEditor action as INFERRED leads without any new interaction?* If yes, Phase 3
(active triggering) is validated as the promotion step; if no, we have proven those endpoints require
interaction and Phase 3 becomes the priority. Either outcome is decisive and cheap.

**Done =** Graph B emitted and unit-tested on fixtures; INFERRED operations produced with a measured
false-inference rate; a dry-run report of how many of the four retrospective misses appear as INFERRED
leads (characterization only). **No** real-target campaign; **no** default flips.

---

## 15. Explicit decisions — what NOT to build yet

- **No new crawler, scheduler, restoration system, or verifier rewrite.** They are solid; extend outputs.
- **No RL and no fine-tuning** this cycle.
- **No LLM-by-default.** AI only as a bounded backup for genuinely open-ended reconstruction, and only
  if §16-Q6 triggers after deterministic mechanisms saturate.
- **No second graph store** — Graph B is a projection.
- **No default-flag flips** until per-phase recall gains are measured on held-out fixtures.
- **No endpoint hardcoding** from the retrospective misses.
- **No destructive operations**; active triggering stays within `write_policy` disposable/benign bounds.

---

## 16. Final decisions (answers)

1. **Missing capability, or failing to use what it has?** **Both, split by operation.** For 3 of the 4
   retrospective misses (`/admin/upload`, `/view`, `install_model`) Agent 1 is **missing a capability**
   — active triggering of non-navigational operations and promotion of static API reconstruction;
   scheduling cannot recover them. For 1 (`team.html`) it is **failing to use what it has** —
   selection/scope under budget. The observation layer is not the problem.
2. **Single most important architectural change:** an **operation-centric layer (Graph B)** fed by
   **static API reconstruction (INFERRED)** and an **active operation-trigger pass (OBSERVED)**,
   linked to the existing State Graph — not a new crawler.
3. **Keep untouched:** the Playwright explorer/frontier, DevTools listener observer, auth/cookie
   capture, write policy, replay scheduler, restoration, and the state abstraction. Extend their
   *outputs*, not their logic.
4. **First milestone:** Phase 1+2 (operation projection + static reconstruction), flags OFF — makes
   M1–M4 measurable and cheaply tests the static-reconstruction hypothesis for the NOT_ADVERTISED
   misses, changing no runtime behavior.
5. **Conclusive improvement experiment:** the Arm A/B/C harness on held-out apps — supply Agent-2 the
   new operation artifact and measure whether **M4 (CAGE-confirmed findings)** and Arm-B/C **reach**
   rise above Agent-2-alone, with Operation-recall (M1) as the leading indicator. Today Arm B/C add 0
   because reach is empty; the milestone succeeds iff reach becomes non-empty for real operations.
6. **When would LLM/RL be justified?** Only after deterministic mechanisms **saturate** (static
   reconstruction + active triggering plateau on M1) *and* a residual class of operations remains that
   is provably open-ended (dynamically-synthesized endpoints with no static or interaction signal).
   Then a **bounded, offline** LLM reconstruction backup — never RL, never fine-tuning — gated on a
   measured recall gain over the deterministic baseline. Not this cycle.

---

### Appendix A — existing→proposed mapping (quick reference)

| Existing | Proposed extension | Status |
|---|---|---|
| `request_surfaces` (observed) | → Graph B operations (OBSERVED) | Phase 1 |
| `resource_spider` references | → INFERRED candidate operations | Phase 2 |
| frontier scheduler | + operation-coverage objective | Phase 3/5 |
| `functional_workflows` | + operation dependency edges | Phase 3 |
| (none) | async/deferred operation model | Phase 4 |
| `EvidenceStatus` | + `OperationStatus` ladder | Phase 1 |

### Appendix B — roadmap (prioritized)

1. **M1 (Phase 1+2):** operation projection + static reconstruction, flags OFF — *decisive & cheap.*
2. **M2 (Phase 3):** active operation-trigger pass — promote INFERRED→OBSERVED; biggest recall lever.
3. **M3 (Phase 4+5):** async model + scope/selection fix — team.html-class + deferred SSRF class.
4. **M4:** downstream Arm A/B/C re-run on held-out apps — prove or refute downstream value.
5. **Only if saturated (Phase 6):** bounded AI reconstruction backup.
