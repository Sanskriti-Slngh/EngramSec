# Agent 1 discovery — before/after comparison

The capability (`prefer_effect_controls`) was **developed and tuned only on independently-authored dev
fixtures**; the real siyucms target below was used **once, for final evaluation** (no tuning against it).
Metric = distinct page-level **create** forms captured (the high-value stored-content surface) on the
fixtures, and distinct admin **editor/create** forms on the real target. Equal budgets per comparison; the
only variable between arms is `prefer_effect_controls` (ON = `--effect-controls`; OFF is the default).

**Headline: the fix helps the fixtures (editors behind in-page modals) but REGRESSES the real siyucms admin
(editors behind navigation links), so it ships OFF by default.** Details in the real-target section below.

## Primary fixture — collapsed treeview menu → onclick modal → iframe editor (10 sections)

| arm | budget | transitions | sections reached | create forms | edit forms |
|---|---|---|---|---|---|
| baseline | 80 | 43 | 8 | **1** | 8 |
| **treatment** | 80 | 37 | 8 | **8** | 8 |
| baseline | 160 | 77 | 10 | **1** | 10 |
| **treatment** | 160 | 63 | 9 | **9** | 9 |

## Held-out fixture — STRUCTURALLY DIFFERENT (ARIA tabs + hidden panels + <details> + <object> editor; per-record crowding via <li>, not <table>) (10 panels)

| arm | budget | transitions | create forms | edit forms |
|---|---|---|---|---|
| baseline | 80 | 60 | **7** | 7 |
| **treatment** | 80 | 60 | **9** | 0 |

("panels reached" is omitted for the held-out: its tabs switch panels CLIENT-SIDE with no URL change, so a
URL-based visit count is not meaningful here — the create/edit form counts are the reach metric.)

## Real target — authenticated siyucms AdminLTE admin (editors behind NAVIGATION links) — REGRESSION

Read-only general profile, valid Playwright session, matched 130-action budget. Metric = distinct admin
editor/create form contracts captured. This is the evaluation step; the fix was developed only on dev fixtures.

| arm | editor/create forms captured | observations | distinct URLs reached |
|---|---|---|---|
| OFF | **4** | 84 | 2 |
| ON (fix) | **0** | 84 | 1 |

The fix **regresses** reach here (4 → 0): the admin reaches its editors by navigation links, and preferring
in-page effect controls over page-leaving links starves that navigation — ON stays stuck on the dashboard
(1 distinct URL). **Consequently `prefer_effect_controls` ships OFF by default** (opt-in only). See
`docs/agent1_discovery_design.md` §4.

## Reading

- **Create-form reach is the headline on fixtures with in-page modal editors.** On the primary fixture the page-level create control was stranded
  in frontier order behind N per-record edit controls (its frontier count grew 1→15 while never once being
  selected); preferring page-level in-page effect controls drives it on every reached section — **1→8 at
  matched budget (8×)**, holding edit coverage and using fewer transitions.
- **The gain transfers** to the structurally-different held-out app (none of the primary fixture's
  structure; per-record crowding expressed via `<li>` rather than `<table>`): create **7→9**. This exercises
  the `<li>`/`[role=listitem]` branch of the structural record-container detector, so the gain is not an
  artifact of the table-row shape.
- **Honest trade-off.** On the held-out, edit-form capture drops **7→0** at matched budget: its panels are
  all on ONE page (client-side tabs, no navigation/revisits), so once budget goes to the 10 page-level
  create controls there is too little left for the 30 per-record edit controls. On the primary fixture
  (separate-page sections that the explorer revisits) edit coverage is held (8→8). Net effect is a
  reprioritization toward page-level create/new surfaces — the high-value stored-content reach the
  downstream pipeline consumes — at some cost to per-record edit capture on deep single-page lists at tight
  budget. Both arms run equal budgets with restored starting states; the only variable is the flag.
