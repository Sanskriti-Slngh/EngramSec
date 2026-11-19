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
- `agent1/profiles.py` — **OFF by default in every profile** (opt-in only; see §4 for why). `default`,
  `general`, and `pentest` all leave it unset.
- `agent1/cli.py` — `--no-effect-controls` forces it off for before/after comparison; the profile default is
  already off, so it is enabled only by an explicit `RunConfig(prefer_effect_controls=True)`.

### 2.1 Correctness properties (NOT a claim that it is a safe default — see §4)

These hold regardless of app structure, and are why the flag is safe to *offer* as an opt-in:
- **No new controls are discovered or executed** — only the *order* in which already-discovered in-page
  controls are driven changes. The write policy, destructive-route exclusion, and auth gate are untouched.
- `control_signature` dedup bounds each distinct effect control (and each decoy) to one action, so a page
  full of buttons cannot loop.
- It keys on "acts in place vs. re-discloses known links" and "page-level vs. per-record", both structural.

What these properties do **not** guarantee is reach: by preferring in-page effects over page-leaving links it
can **starve navigation** on apps whose high-value surfaces are behind links, which is exactly the measured
siyucms regression in §4. Hence: correct and bounded, but not a safe default.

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

## 4. Real-target evaluation — a REGRESSION, and the corrected decision

The dev-fixture gains do **not** transfer to the real evaluation target, and the capability is therefore
**NOT enabled by default.** Measured on the authenticated siyucms AdminLTE admin (read-only general profile,
valid Playwright session, matched 130-action budget; evaluation-only, no tuning):

| arm | distinct editor/create form contracts captured | observations | distinct URLs reached |
|---|---|---|---|
| OFF (`--no-effect-controls`) | **4** (`Admin/edit`, `Admin/editPost`, `Debris/addPost`, `System/editPost`) | 84 | 2 |
| ON (fix) | **0** | 84 | **1** (stuck on the dashboard) |

**Root cause.** The siyucms admin reaches its editors by **navigation links** (`/admin/Admin/editPost.html`
…). The fix prefers in-page effect controls **over** page-leaving links, so it never follows the links that
reach the editors — all 84 ON observations stay on `/admin/Index/index.html`, and editor-form reach drops
4 → 0. The dev fixtures put editors behind **in-page modals** (where the preference helps); the real admin
puts them behind **links** (where it hurts). A single static ordering cannot win both, because the two app
structures place high-value surfaces in opposite locations relative to the page.

**Corrected decision.** `prefer_effect_controls` is left as an **opt-in flag, OFF by default** (the `default`
and `general`/`pentest` profiles do not set it). The structural detector, fixtures, and CLI switch remain so
the capability can be enabled for a target known to use in-page modal editors, and so the regression is
reproducible. A safe *default* would need a **reserved effect-control budget / interleave** (spend part of
the per-state budget on in-page effects without ever starving navigation — audit candidate (b)), not a
replacement of navigation priority. That is the validated next step; it is not shipped here because it was
not yet measured to be non-regressing on the real target.

This is the outcome the spec's real-target evaluation step is designed to surface: a change that looks like a
clean win on a purpose-built fixture, caught as a regression on the real application before being shipped.

## 5. Status model and limits

- The fix moves Agent 1 from OBSERVED→EFFECT_OBSERVED on page-level create controls that were previously
  stranded at QUEUED, feeding the downstream contract-completion / create→render pipeline
  (`tooling/reach_validator.py`, `tooling/render_discovery.py`) more and higher-value reach.
- It does not change VALIDATED-vs-REPRODUCIBLE semantics: a captured create form is still only a *contract*
  until the downstream validator completes and reads it back.
- Remaining miss at matched budget: 2/10 sections (the first/last menu groups) are not reached within 80
  actions — a menu-breadth budget limit, orthogonal to this fix and unchanged by it.

## 6. The resolution — fairness-aware scheduling (`fair_frontier_scheduling`, the shipped default)

§2–§4 left two OPPOSING single-rule failures: static frontier order starves the page-level CREATE behind
per-record EDIT controls (dev fixture), while unconditional effect priority starves NAVIGATION links (real
siyucms admin). No static ordering wins both. The resolution is one generic mechanism, not another static
rule: a **deficit round-robin across scheduling classes** in the persistent local sweep
(`Explorer._fair_local_pick`).

**Mechanism.** Two classes of the current page's local candidates:
- `nav` — a control with a page-leaving navigation target (a link); ranked route-novel first.
- `effect` — an in-page control with no navigation target (opens a modal/editor in place); ranked
  page-level before per-record (the one genuinely-distinct create above the N near-duplicate per-record
  controls — "distinguish genuinely different pending actions from duplicated controls").

Among the classes with an eligible candidate, serve the one owed the most service (highest deficit); ties
break toward `effect` so a page's own distinct action is driven before navigating away. The served class
resets its deficit to 0; every other eligible class accrues +1. A class eligible but unserved therefore
waits at most (#eligible − 1) picks — **bounded, measurable starvation** (`_sched_starvation_events`, 0 in
every run). Local-vs-global breadth (the recovery/restoration class) stays governed by the existing burst
cap, so no class is excluded from action accounting. Keys on nav-vs-in-place and page-level-vs-per-record —
never a label, route value, percentage, or framework. Enabled in `general`/`pentest`; `default` frozen.

**Measured (matched budget; dev fixtures tuned the design, real targets used once for evaluation):**

| scenario | baseline | unconditional effect | **fair (shipped)** |
|---|---|---|---|
| primary fixture — create / edit forms | 1 / 8 | 8 / 8 | **8 / 8** |
| held-out fixture — create / edit forms | 7 / 7 | 9 / 0 | 9 / 0 |
| **siyucms admin** — editor/create forms (URLs) | 3 (2) | **0 (1) — regression** | **5 (4)** |
| **white-jotter** — form contracts / routes | 1 / 2 | 1 / 2 | **1 / 2** |

Fair **recovers the create gain** (primary 1→8) with **edit held** (8→8), **reverses the siyucms
regression AND exceeds baseline there** (effect 0 → fair 5 > baseline 3; it drives in-page modal editors
*and* navigates), and is **neutral on white-jotter** (no transfer regression). Allocation is balanced
(siyucms effect:24/nav:23; primary nav:10/effect:9) and starvation events are 0. Fixture runs are
deterministic across repeats; the live admin shows minor run-to-run variation in the absolute count, but the
ordering fair ≥ baseline > effect is robust. Raw fixture runs: `reports/agent1_sched_matrix.json`;
per-application breakdown: `reports/agent1_sched_comparison.md`.

**Residual — a genuine operation-family loss, reported not hidden.** On the held-out single-page app (no
navigation class; 30 per-record edit controls on one URL) fair captures create 7→9 but per-record edit 7→0.
Grouping captured forms by contract SHAPE (method + path template + field set) shows this is **not** merely
redundant per-instance loss: baseline captures **2 unique shapes** — `create` (POST `/panel{N}/save`, fields
{detail,kind,name,rank}) and `edit` (POST `/panel{N}/update`, fields {id,name}) — while fair captures **1**,
losing the entire `/update` operation family (0 of that shape). The cause: the zero-starvation guarantee holds
BETWEEN the nav and effect classes, but WITHIN the effect class page-level is ranked strictly above
per-record, so on a single-page app whose only route to the edit family is per-record controls, that family
can be starved before budget runs out. On the primary fixture fair keeps both families (create 8, edit 8)
because its sections are separate pages the crawler revisits — the edit controls are re-reached there.
Splitting `effect` into page-level/per-record sub-classes (a 3-class round-robin) was measured and REJECTED:
it restored held-out edit to 7/7 but HALVED the primary create gain (8→5), losing the core objective. The
2-class design is kept for the primary goal; the intra-effect operation-family fairness is tracked as
follow-up work (§7).

## 7. Follow-up — intra-effect operation-family fairness, and the end-to-end result

Two open items from §6, both measured not assumed:

1. **Intra-effect operation-family starvation (the held-out edit 7→0).** The deficit round-robin bounds
   starvation BETWEEN the nav and effect classes, but WITHIN the effect class page-level is ranked strictly
   above per-record, so a distinct operation family reachable only via per-record controls (the `/update`
   family on a single-page app) can be starved. Contract-shape analysis confirmed this is a genuine
   family loss (baseline 2 shapes → fair 1), not duplicate-instance loss. The naive fix (a 3-class split)
   regressed the primary goal (create 8→5), so it is not shipped. A proper fix is a weighted/aged sub-rotation
   inside the effect class that guarantees each distinct contract SHAPE bounded service without demoting the
   genuinely-distinct page-level action — to be designed and validated on the dev fixtures before shipping.

2. **End-to-end confirmed-vulnerability recall (the question that matters).** Running the full pipeline
   (Agent 1 → contract recovery → vuln tooling) OFF vs ON at frozen `5303475`, fair did **not** raise
   confirmed recall: siyucms 4=4, white-jotter 4=4 (identical), comfyui 0-vs-1 (a stochastic generator draw,
   not a scheduler effect). Fair improves REACH (siyucms editor contracts 3→5) but the remaining vuln misses
   are blocked upstream/downstream of the scheduler (auth transport, OOB verification, exploit-execution
   precision). Full breakdown + earliest-blocking-layer table: `reports/agent1_e2e_eval.md`. Net: fair is a
   validated reach/scheduling improvement, but reach is not the binding constraint on vulnerability recall
   today.
