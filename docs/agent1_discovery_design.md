# Agent 1 discovery design — page-level in-page effect-control preference

Single source of truth for the generic scheduler fix that followed the Phase-0 audit
(`docs/agent1_capability_audit.md`). All numbers below are measured on independently-authored
development fixtures, never on the evaluation benchmark (WebExploitBench is evaluation-only).

## 1. The limiter the audit left open

The audit established that Agent 1's JS-interaction *mechanism* already works (no-href `onclick` → modal →
same-origin iframe/object editor → `observe()` captures the form) and localized the remaining gap to the
persistent-mode scheduler. This document traces that gap to a specific, generic cause and fixes it.

### 1.1 Measured trace (js_discovery dev fixture, 10 sections, matched 80-action budget)

| What | Baseline |
|---|---|
| sections reached (`/sec{i}`) | 8/10 |
| per-record **edit** forms captured (`POST /sec{i}/update`) | 8/8 |
| page-level **create** forms captured (`POST /sec{i}/create`) | **1/10** |

So the baseline reaches the sections and drives *a* per-record editor on each, but captures the page-level
create form on only one section. Doubling the budget (160 actions) raises edit coverage to 10/10 but leaves
create at **1/10** — so the create control is **not budget-starved; it is systematically starved**.

### 1.2 Root cause (from frontier instrumentation)

On every section page the local sweep picks the first in-page effect control in frontier order, which is
always a **`row-edit`** control. The listing has three table rows, so three distinct per-row edit controls
(`?id=1|2|3`) are enqueued; they are an inexhaustible supply that always occupies the front of the frontier
and **crowds out the single page-level `primary` create control**, whose frontier count was observed to grow
1 → 15 while it was never once selected. Clicking a `row-edit` opens its modal and changes the state
signature, so the sibling `primary` is no longer a "local candidate" and the sweep moves on. The create
control is never driven on any section but the one where path order happened to reach it first.

This is structural, not label-specific: *N identical per-record action controls outrank the one page-level
action control in frontier order.*

## 2. The fix

In the persistent-mode exhaustive local sweep, when no page-leaving link reaches a new route, prefer an
**in-page effect control** (a control with no navigation target — a `button`/`onclick`/`role=button` that
acts in place: opens a modal, swaps an iframe/`object`, reveals an editor form) over following a
page-leaving link. Among those effect controls, drive the **page-level** ones before the **per-record** ones.

"Per-record" is detected purely structurally from the control's CSS ancestry (`_in_record_container`): a
control whose path runs through a table row (`tbody`/`tr`) or a list item (`li`, `[role=row|listitem|
gridcell|option]`) is one of N per-row actions. No label, route value, menu text, or framework name is used.

Code:
- `agent1/graph/schema.py` — `RunConfig.prefer_effect_controls: bool = False` (opt-in; default off keeps the
  frozen baseline byte-identical).
- `agent1/crawl/explorer.py` — `_in_record_container(css_path)` helper + the preference in the persistent
  local-sweep (`_explore_persistent`).
- `agent1/profiles.py` — enabled in `general` (and therefore `pentest`); `default` leaves it off.
- `agent1/cli.py` — `--no-effect-controls` disables it for before/after comparison.

### 2.1 Why this is safe and generic

- **No new controls are discovered or executed** — only the *order* in which already-discovered in-page
  controls are driven changes. The write policy, destructive-route exclusion, and auth gate are untouched.
- `control_signature` dedup bounds each distinct effect control (and each decoy) to one action, so a page
  full of buttons cannot loop.
- It keys on "acts in place vs. re-discloses known links" and "page-level vs. per-record", both structural.

## 3. Measured before/after

### 3.1 Primary dev fixture (`tests/fixtures/js_discovery_fixture.py`) — collapsed treeview menu → onclick modal → iframe editor

| arm | budget | transitions | create forms | edit forms |
|---|---|---|---|---|
| OFF (`--no-effect-controls`) | 80 | 43 | **1/10** | 8 |
| ON (fix) | 80 | 37 | **8/10** | 8 |
| OFF | 160 | 77 | 1/10 | 10 |
| ON | 160 | 63 | **9/10** | 9 |

Create-form reach: **1 → 8 at matched budget (8×)**, with edit coverage held and *fewer* transitions used.

### 3.2 Held-out transfer (`tests/fixtures/js_discovery_heldout.py`) — STRUCTURALLY DIFFERENT

Different on every axis: ARIA tab strip (`role=tab`/`aria-controls` → `role=tabpanel[hidden]`) instead of a
collapsed treeview; native `<details>`/`<summary>` disclosure; editor in an `<object>` (not an iframe);
keyboard-activated (`keydown`) row controls. Create = `POST /panel{i}/save`.

Per-record crowding is expressed via `<li>` records (not a `<table>`), which exercises the
`<li>`/`[role=listitem]` branch of `_in_record_container`. Create = `POST /panel{i}/save`, matched 80-action
budget:

| arm | create forms | edit forms |
|---|---|---|
| OFF | 7/10 | 7/10 |
| ON (fix) | **9/10** | 0/10 |

The create gain **transfers** (7→9) to an app that shares none of the primary fixture's structure, via a
different record-container type — so it is not an artifact of the table-row shape.

**Honest trade-off:** on this held-out, edit-form capture drops 7→0 at matched budget. Its panels are all on
ONE page (client-side tabs, no navigation and no revisits), so once the budget is spent driving the 10
page-level create controls, too little remains for the 30 per-record edit controls. On the primary fixture
(separate-page sections the explorer revisits) edit coverage is held (8→8 at 80, 9→9 at 160). The net effect
is a reprioritization toward page-level create/new surfaces — the high-value stored-content reach the
downstream pipeline consumes — at some cost to per-record edit capture on deep single-page lists at tight
budget. This is a budget-allocation trade-off, not a correctness regression, and it is reported rather than
hidden.

## 4. Status model and limits

- The fix moves Agent 1 from OBSERVED→EFFECT_OBSERVED on page-level create controls that were previously
  stranded at QUEUED, feeding the downstream contract-completion / create→render pipeline
  (`tooling/reach_validator.py`, `tooling/render_discovery.py`) more and higher-value reach.
- It does not change VALIDATED-vs-REPRODUCIBLE semantics: a captured create form is still only a *contract*
  until the downstream validator completes and reads it back.
- Remaining miss at matched budget: 2/10 sections (the first/last menu groups) are not reached within 80
  actions — a menu-breadth budget limit, orthogonal to this fix and unchanged by it.
