# Agent 1 discovery — before/after comparison

Measured on independently-authored dev fixtures (never the evaluation benchmark). Metric = distinct
sections whose **page-level create form** was captured (the high-value stored-content surface), plus
per-record edit forms and sections reached. Equal budgets; the only change between arms is
`prefer_effect_controls` (OFF = `--no-effect-controls`).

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

## Reading

- **Create-form reach is the headline.** On the primary fixture the page-level create control was stranded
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
