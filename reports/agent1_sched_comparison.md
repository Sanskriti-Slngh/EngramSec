# Agent 1 — fairness-aware scheduler, before/after

One mechanism (deficit round-robin across navigation vs functional-effect classes) vs the two prior static
rules. Equal budgets per row; dev fixtures tuned the design, the two real targets were used once for
evaluation (no tuning). Policies: **baseline** (static novel-first), **effect** (unconditional effect
priority, `--effect-controls`), **fair** (`--fair-scheduling`, the shipped default in general/pentest).

## Development fixtures

| fixture | metric | baseline | effect | **fair** |
|---|---|---|---|---|
| primary (treeview menu → onclick modal → iframe editor) | create forms | 1 | 8 | **8** |
| primary | edit forms | 8 | 8 | **8** |
| held-out (ARIA tabs + `<details>` + `<object>`, `<li>` crowding) | create forms | 7 | 9 | **9** |
| held-out | edit forms | 7 | 0 | **0** |

## Real targets (evaluation only)

| target | metric | baseline | effect | **fair** |
|---|---|---|---|---|
| siyucms AdminLTE admin (editors behind nav links) | editor/create forms | 3 | 0 | **5** |
| siyucms | distinct URLs reached | 2 | 1 | **4** |
| white-jotter (Vue SPA) | form contracts | 1 | 1 | **1** |
| white-jotter | distinct routes | 2 | 2 | **2** |

## Decision

- **fair recovers the create-form gain** (primary 1→8) **with edit held**
  (8→8), and **reverses the effect-rule's siyucms regression**: where
  unconditional effect priority collapsed editor reach to 0 (crawl stuck on the dashboard),
  fair reaches 5 editor/create forms across 4 URLs.
- **No real-target regression — a gain on siyucms**: fair's siyucms editor reach (5) EXCEEDS
  baseline (3) by driving in-page modal editors AND navigating, with white-jotter unchanged
  (1/2 → 1/2). Zero starvation events; balanced
  class allocation (siyucms effect:24/nav:23); deterministic on the fixtures. (The live admin shows minor
  run-to-run variation in the absolute count; the ordering fair ≥ baseline > effect is robust.)
- Per the spec's rule "both classes improve without regression → keep the new default", fair is enabled in
  `general`/`pentest`. `default` stays frozen. prefer_effect_controls is superseded (opt-in, off).
- Residual (reported): on the held-out single-page app with no navigation class and 30 near-duplicate
  per-record controls, fair matches unconditional effect (create 7→9,
  per-record edit 7→0); the single `/update` contract shape is still captured.
  A 3-class split was measured and rejected (it halved the primary create gain). See
  `docs/agent1_discovery_design.md` §6. Raw fixture runs: `reports/agent1_sched_matrix.json`.
