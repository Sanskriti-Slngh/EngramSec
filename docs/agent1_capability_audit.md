# Agent 1 capability audit (Phase 0)

Single source of truth for the general-discovery work. All claims below are from reading the code at
HEAD and from measured runs on an independently-authored development fixture — never from the evaluation
benchmark (WebExploitBench is evaluation-only; it is not used to tune Agent 1).

Branch: `cleanup/agent1-graph-crawl-split`. Audited HEAD at time of writing: `9da8fcb` (+ dormant-flag
doc change). Prior relevant commits verified present: `91be914`, `351e30d`, `706c90b`, `f2d6745`,
`fe05d6c`, `5605c37`.

## 1. Exploration pipeline — call graph (verified in code)

```
agent1.cli map -> Explorer(config).run() -> _explore (fresh) | _explore_persistent (persistent)
  frontier: list[FrontierItem]            built by _enqueue (explorer.py ~2309) -> _sort_frontier
  schedule: _explore_persistent local/global pick (explorer.py ~2878)  OR  _attempt_frontier
  execute : BrowserSession.execute (explorer.py ~1556) ; locator via _locator_for ; SPA settle poll
  observe : BrowserSession.observe (explorer.py ~1209) -> _build_controls <- EXTRACT_SCRIPT (JS, all frames)
  change  : `ineffective` test (explorer.py ~3142): url | content_fingerprint | safe-control-set | network | dialogs
  signature: graph/state.py signatures() (raw + group), control_signature(), group_control_signature()
  restore : _restore / _direct_url_restore / _history_return / restoration.py evaluate()
  export  : graph/exporter.py write_outputs -> run.json, graph_a.json, request_surfaces, advertised_unexecuted
```

## 2. Capability matrix (from code, not expectation)

| Capability | Status | Evidence |
|---|---|---|
| No-`href` / `onclick` / role=button/tab/menuitem control discovery | implemented | EXTRACT_SCRIPT selector includes `[onclick],[role=…],[data-toggle],summary,[tabindex]`; a no-href `<a onclick>` becomes a `click` control |
| Iframe / child-frame observation (controls + forms) | implemented | `observe()` runs EXTRACT_SCRIPT per same-scope frame; editor opened in an iframe IS captured |
| Modal/iframe editor reached by a no-href button | implemented | fixture A2 (small): baseline reaches `/widgets/create` form via onclick→modal→iframe |
| Multi-signal change detection (not URL-only) | partial | `ineffective` uses content_fingerprint + control-set + network + dialogs; forms not in the test; content_fingerprint is `<main>`-scoped so a body-level modal's text is missed |
| SPA client-route (pushState/hash) | partial | `await_spa_route_change` polls for URL change (general profile); client-routed views with no observed item-detail link still unmapped |
| Stable locators / re-resolution (no stale handles) | implemented | `find_current` re-resolves by id→signature→role/label; `_locator_for` uses locators |
| Disclosure (collapsed menu/accordion/tab) detection | implemented (DORMANT) | `disclosesHidden()` flags aria-expanded/aria-controls→hidden/adjacent-hidden-submenu; **flag OFF by default** — no measured coverage gain yet |
| Restoration / replay | implemented | `_restore`, replay_scheduler, restoration.py; refuses frames/shadow for the contract path |
| Authorized write sweep | implemented | write_policy.py + focused_adaptive (pentest) |
| Contract completion / create→render (downstream) | implemented | tooling/reach_validator.py, render_discovery.py (validated earlier) |

## 3. Frozen baseline

- Fixture: `tests/fixtures/js_discovery_fixture.py` (10 sections behind non-ARIA collapsed disclosure
  toggles; each section = listing → no-href onclick → modal iframe → editor form; read-only, echoes POST).
- Command: `python -m agent1.cli map --url http://127.0.0.1:8099/ --profile general --hybrid-links
  --seconds 300 --max-transitions 60 --no-auth-gate --attestation "disposable: …"`.
- Metric: section editor forms captured (`POST /sec{i}/create`) / 10, at matched budget.

## 4. Traced failure, end-to-end (the one that matters)

**Observed on the fixture AND on the eval target (as an eval, not a tuning input):**

1. The generic JS mechanism is NOT the gap. Seeded directly on a listing page, Agent 1 clicks the
   no-href `onclick` add control, the editor opens in a same-origin iframe, and `observe()` captures its
   `POST …/create` form. Confirmed on the small fixture (baseline captures the form) and on the eval
   target seeded on its article list (baseline captured `addPost`/`editPost`).
2. The gap is **coverage at menu scale**. With N collapsed menu groups and a matched budget, Agent 1
   reaches only ~1 section's editor. Root causes, measured:
   - **`control_signature` collapses instance-like labels** (`normalize_instance_text`): numbered nav
     labels (`Group 1..10`) hash to ONE signature, so after the first is enqueued the rest are skipped
     as `already tried`. This is real but partly a fixture artifact — realistic distinct word labels
     (`Content`,`System`,…) do NOT collide. Code: `graph/state.py:control_signature`.
   - With distinct labels, coverage is **restoration/browser-action-budget bound**: OFF reached 1/10
     sections at `max_browser_actions=80` (43 transitions). Reaching 10 sections (expand group + nav +
     open modal, each with restoration cost when exploration leaves and must return) exceeds the action
     budget. Failure code: `FRONTIER_STARVATION` (valid toggles sit in `advertised_unexecuted`) driven by
     **state fragmentation** — each menu expand changes the state signature, so a sibling toggle enqueued
     at state A is not a "local candidate" at state B (`expected_source_group == live.group_signature`),
     forcing expensive non-local restoration for breadth even though the menu is present on every page.

## 5. What was tried and the honest result

- **Disclosure detection** (`disclosesHidden`, `Control.discloses_hidden`, flag): correct and committed,
  but **dormant** (profile flag OFF). Verified it flags the real collapsed groups structurally.
- **A `+priority` boost + "treat disclosure as novel-reaching" local-pick**: measured on the fixture →
  **NO coverage gain; a slight regression** (expands toggles without diving, or starves on restoration).
  Reverted the local-pick ordering; did not enable the boost in the profile. Per spec, no unvalidated
  improvement is shipped or claimed.

## 6. Decision

`FIX_THIS_LAYER` — the limiting layer is the **persistent-mode scheduler + state model** (local-candidate
matching across menu-expand state changes, and restoration-vs-local budget accounting), NOT control
discovery or JS interaction, which already work. A validated fix must raise section coverage at matched
budget on this fixture (and transfer to a held-out app) before being enabled. Candidate directions to
evaluate next, each on the fixture first: (a) let a control that is VISIBLE on the live page be a local
candidate regardless of the state it was first enqueued in (re-resolve against the live DOM), removing the
restoration tax for ubiquitous nav; (b) separate the discovery action budget from the restoration/replay
budget and instrument which bound each run; (c) a structural "disclosure reveals a distinct subtree"
signature so numbered/ instance-like group toggles are not collapsed by `normalize_instance_text`.

## 7. Resolution (follow-up)

Candidate (a) was implemented and **measured to give zero change** (`live_local_candidates`: OFF==ON,
byte-identical) — restoration was not the tax here (`live_state_stale=0`). Instrumentation then relocated
the real limiter precisely: the page-level **create** control is stranded in frontier order behind the N
per-record **edit** controls beside it (its frontier count grew 1→15 while never being selected), so only
ONE in-page effect control per section is driven and it is a per-row edit, not the create. The shipped fix
is `prefer_effect_controls` — prefer page-level in-page effect controls over per-record ones, keyed on a
structural record-container test. On dev fixtures: create-form capture 1/10 → 8/10 at matched budget (edit
held), transferring to a structurally different held-out fixture (7→9 via the `<li>` container path).

**BUT the real-target evaluation caught a regression:** on the authenticated siyucms AdminLTE admin (editors
reached by NAVIGATION links, not in-page modals) the same flag starves navigation and drops editor-form reach
**4 → 0** — the crawl gets stuck on the dashboard (all 84 observations on one URL). The two structures put
high-value surfaces in opposite places, so no static ordering wins both. **Decision corrected:
`prefer_effect_controls` ships OFF by default in every profile** (opt-in only); a safe default needs a
reserved effect-budget / interleave (candidate (b)), not replacement of navigation priority. Full measured
regression + next step: `docs/agent1_discovery_design.md` §4; scheduler contract:
`docs/agent1_state_graph_contract.md`; before/after and events (incl. the siyucms real-target row):
`reports/agent1_discovery_*`.
