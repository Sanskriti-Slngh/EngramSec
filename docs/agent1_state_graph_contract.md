# Agent 1 state-graph & scheduler contract

The invariants the persistent-mode explorer relies on, and where the page-level effect-control preference
(`docs/agent1_discovery_design.md`) fits. Verified against the code at HEAD; not aspirational.

## 1. State identity

- `graph/state.py:signatures()` returns a **raw** `state_signature` (exact DOM/URL fingerprint) and a
  coarser **group** `group_signature` (structural equivalence class — the same "kind of page").
- `control_signature()` identifies a control by shape (`interaction`, `role`, `component`, and
  `normalize_instance_text(label)` so `Item 1`/`Item 2` do not multiply the graph). `group_control_signature`
  is its group-scoped form.
- `record_instance()` distinguishes list records (e.g. `?id=`) so the same template at different records is
  not collapsed when `state_aware_exploration` is on.

## 2. Status model (an observed control advances; it never silently disappears)

```
OBSERVED -> QUEUED -> ATTEMPTED -> EFFECT_OBSERVED -> PARTIAL_CONTRACT -> VALIDATED_CONTRACT -> REPLAY_VERIFIED
```

- A control seen in `observe()` is OBSERVED; `_enqueue` makes it QUEUED (frontier item) unless its
  `tried_key = identity:control_signature` is already present.
- `_attempt_frontier` drives it (ATTEMPTED). The `ineffective` test (`url | content_fingerprint |
  safe-control-set | network | dialogs`) decides EFFECT_OBSERVED vs. no-effect.
- Downstream (`tooling/reach_validator.py`, `tooling/render_discovery.py`) raise a captured form from a
  PARTIAL_CONTRACT to VALIDATED_CONTRACT (benign nonce create + readback) and, on UI replay, REPLAY_VERIFIED.
- **VALIDATED vs REPRODUCIBLE is preserved:** a captured create form is a *contract*, not a validated
  workflow, until the validator completes it and reads it back.

## 3. The local-candidate contract (persistent mode)

`_explore_persistent` picks the next action against the LIVE observation:

- A frontier item is a **local candidate** iff `candidate.expected_source_group == live.group_signature`
  **and** `session.find_current(live, candidate.action) is not None` (it re-resolves on the live DOM). Local
  candidates cost no restoration; non-local items pay `1 + path_action_cost` to restore their source state.
- With `exhaustive_local_controls`, the sweep drives the current state's own candidates before paying
  restoration for global breadth, preferring a candidate whose static target reaches a **route not yet
  seen** (`novel`).

### 3.1 Where create controls were stranded (the defect the fix addresses)

An in-page **effect control** (a no-href `button`/`onclick`/`role=button` that opens a modal, swaps an
iframe/`object`, or reveals an editor form) carries **no navigation target**, so it can never be
"route-novel" and is passed over for nav links and, worse, for the **N per-record** effect controls beside
it (one per table row / list item). Measured: the single page-level create control's frontier count grew
1→15 while it was never selected (`docs/agent1_discovery_design.md` §1.2).

### 3.2 The contract addition (`prefer_effect_controls`, opt-in, OFF by default)

When an in-page effect control is present the sweep prefers it over a page-leaving link, and among effect
controls prefers the **page-level** ones over **per-record** ones. "Per-record" is
`_in_record_container(css_path)` — the control's DOM ancestry runs through a `tbody`/`tr` or an
`li`/`[role=row|listitem|gridcell|option]`. This is:

- **Structural** — keyed on the record container in the CSS path, never a label, route value, menu text, or
  framework name.
- **Bounded** — `control_signature` dedup means each distinct effect control (and each decoy) costs at most
  one action; no loop is possible.
- **Order-only for discovery** — it changes *which already-discovered control is driven next*, never which
  controls are discovered, nor the write policy / destructive-route exclusion / auth gate.

**It is NOT a safe default and ships OFF in every profile.** Preferring in-page effects over page-leaving
links starves navigation on apps whose high-value surfaces are behind links: on the real siyucms AdminLTE
admin it dropped editor-form reach 4 → 0 (all observations stuck on the dashboard). It helps only where
editors live behind in-page modals (the dev fixtures). A safe default needs a reserved effect-control budget
/ interleave so navigation is never starved — not this replacement ordering. See
`docs/agent1_discovery_design.md` §4.

### 3.3 The shipped default (`fair_frontier_scheduling`, ON in general/pentest)

The reserved-service mechanism §3.2 called for. `_fair_local_pick` runs a **deficit round-robin** across two
scheduling classes — `nav` (page-leaving links, ranked route-novel first) and `effect` (in-page modal/editor
controls, ranked page-level before per-record). Among classes with an eligible candidate it serves the one
owed the most service (highest deficit); ties break toward `effect` so a page's own distinct action is driven
before navigating away. Served class deficit → 0; other eligible classes accrue +1. A class eligible but
unserved waits at most (#eligible − 1) picks — **bounded starvation**, counted in `_sched_starvation_events`
(0 in every run). Local-vs-global breadth stays under the burst cap, so no class escapes action accounting.

This keeps the create-rescue of §3.2 WITHOUT its navigation starvation: primary fixture create 1→8 (edit
held 8→8); siyucms editor reach 3→5, EXCEEDING baseline (pure-effect regressed it to 0); white-jotter
unchanged. It supersedes `prefer_effect_controls` and is the safe default the audit called for. See
`docs/agent1_discovery_design.md` §6 and `reports/agent1_sched_comparison.md`.

## 4. Safety & budget invariants (unchanged by the fix)

- Read-only `general` profile issues no writes/POSTs; `pentest` adds authorized writes under the disposable
  write policy and an attestation beginning `disposable:`.
- Budgets (`max_browser_actions`, `max_transitions`, `max_seconds`, discovery-HTTP) are hard stops checked
  each loop; the fix spends the SAME budget, only differently ordered.
- `default` profile leaves `prefer_effect_controls` off, so the frozen baseline is byte-identical.

## 5. Multi-context observation (the shared graph retains >1 session/entry point)

A single application is observed from several legitimate (entry point, session) views, retained together so a
write made in one context can be correlated with an effect OBSERVED in another — without sharing a route,
controller, object id or session:

- `render_discovery.ObservationContext(label, surfaces, auth)` is one such view. `auth=None` reads surfaces
  anonymously (the public front end); a cookie `Auth` reads them under an authenticated identity. The
  authenticated deepen crawl starts inside the auth zone (§3, `67bde52`) and observes the admin editors; a
  bounded, cached ANONYMOUS crawl of the public root (reusing `agent1_map`, no new crawler) supplies the
  public context.
- **Effect location is cross-zone and provenance-aware.** `discover_effect_location` plants one benign nonce
  through the (prerequisite-seeded, reach-completed) write contract, then searches every context's surfaces
  READ UNDER THAT CONTEXT'S SESSION. An effect visible only to the operator (an unpublished draft) is reported
  as authenticated, never as a public effect. The nonce is never placed in a request URL, so a hit is a STORED
  effect, not a reflection. Unlocated effects are explicit obligations (`WRITE_VALIDATED_EFFECT_UNLOCATED` /
  `WRITE_FAILED`), never fabricated edges.
- **The identifier prerequisite** (an edit/overwrite write whose `filename`/`id`/`slug` must name an EXISTING
  object) is seeded from an observed instance — the "edit-control → identifier" edge
  (`observed_identifier_values`), bounded and ordered by a generic shared-fragment prior. No value is
  hardcoded; the template→render mapping is learned by the nonce-search.

See `reports/agent1_crosszone_workflow.md` for the measured SiyuCMS result (admin `editPost` → public `/`
render, browser-exec CONFIRMED) and the fixture coverage.
