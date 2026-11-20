# Overnight Agent 1 research campaign — coverage of distinct website functionality

**Branch:** `research/agent1-overnight-coverage` (from `13bc35f`)
**Started:** 2026-11-20
**Objective:** increase *validated* and *reproducible* workflow coverage on unseen apps via a general, OFF/ON-gated mechanism — without site-specific rules, without rebuilding existing capability, without trading verification integrity for numbers.

This log is the durable checkpoint record (spec §11). It survives context compaction. Each experiment records: commit, hypothesis, exact command, run paths, baseline/treatment, regressions, interpretation, next step.

---

## Phase A — audit & baseline

### A.0 Environment verified (2026-11-20)
- Targets live (docker): siyucms `:61663`, white-jotter `:18443`, comfyui `:8288`, prestashop `:61894`.
- Regression guards to preserve: siyucms cross-zone XSS recall **5/6** (`13bc35f`); IDOR admissibility (`INSUFFICIENT_EVIDENCE`/`BLOCKED_NEEDS_IDENTITY`).

### A.1 Existing infrastructure audit (do not rebuild)
Confirmed present in-code before any change:
- **CLI** `agent1/cli.py`: `map|resume|deepen`; profiles `default|general|pentest`; `--policy` ∈ {exact, grouped, coverage, breadth, multidimensional, hierarchical, selective_model, model_all}.
- **Frontier scorer** (`crawl/explorer.py` ~L2360–2475): novelty across *target*, *component*, *form-shape*, *disclosure*, global-chrome dedup (`duplicate_controls_suppressed`), ineffective-action penalty, record-instance awareness.
- **Hierarchical** (`crawl/hierarchical.py` `AreaTourPlanner`): bounded multi-area tour, exhaust-local-then-switch, restoration-cost aware — a scheduling layer that never merges browser states.
- **Fair scheduling** (`fair_frontier_scheduling`): deficit RR across `nav`/`effect` classes (shipped ON in general/pentest).
- **Cross-zone effect location** (`tooling/render_discovery.py`, `reach_validator.py`): multi-context observation, benign-nonce stored-effect correlation, identifier-prereq seeding.
- **Dev fixtures** (`development_apps/`): asset_storm, branch, breadth_starved(+variants), coverage, gated_get, heldout_shop, hybrid, js_heavy, phase2, replay, restoration, role, spa_router, stateful, volatile, workflow, transfer_library. Ground truth JSON: `coverage_lab`, `heldout_shop` (schema: areas/controls/requests/instances/contexts, each scoped applicable|blocked|outside).

### A.1b Harness reality check (code over prompt, spec §1)
- **Two ground-truth schemas coexist.** (a) *Simple* schema (areas/controls/requests/instances/contexts, each `scope` applicable|blocked|outside): `development_apps/coverage_lab_ground_truth.json`, `heldout_shop_ground_truth.json`, `evaluation_ground_truth/js_heavy_lab.json`. (b) *Capability* schema `capability-ground-truth/1` (`evaluation/ground_truth.py`: behavioral_class, operations, effect_risk, entry_points).
- **The heavy `comprehensive_*` harness is retired.** `evaluation/comprehensive_eval.py` was deleted in `e77c543` ("delete unused ACG subsystem"); `comprehensive_setup/summary`, `fix_dev_regression`, `recovery_transfer` import it and currently cannot run. **Do not resurrect** — the maintainer removed the ACG subsystem on purpose. Capability annotations in `evaluation/annotations/` (js_heavy, replay, stateful, whiteboard) are orphaned by that deletion.
- **Self-contained (working) dev scorers:** `evaluation/spa_router_benchmark.py`, `workflow_scheduling_ab.py`, `wxb_functional_reachability.py`, `t2v_eval.py`, `t2r_scorecard.py`, `sim_scorecard.py`; plus per-lab pytests `tests/test_*_lab.py` (branch, breadth_starved(+variants), gated_get, spa_router, workflow, ...). These are the iteration harnesses.

### A.2 Measurement spine (built)
Decision: the server-side **snapshot oracle** (each lab's `STATE.snapshot()["functions"]` = capabilities actually served) is the authoritative, agent-independent measure — stronger than the orphaned areas/controls JSONs, and already the basis of `workflow_scheduling_ab.py`. Built two tools:
- **`evaluation/coverage_ab.py`** — general multi-fixture A/B. `BASE` = the shipped `pentest` profile (byte-faithful to what Agent 1 runs on a disposable target) + matched budgets; an *arm* = a RunConfig-override dict, so any OFF/ON mechanism is measured at matched budget, child-process-per-(fixture,arm,trial) = clean reset. Scores **operation-family recall** (`served∩inventory / inventory`), **deep recall** (excl. always-reachable — the discriminating signal), **replay-validated transitions** (reproducible), **write-unlock chains** (multi-step), **advertised_unexecuted** (starvation), efficiency (recall/100 actions). Fixtures: workflow, branch, breadth_starved, gated_get, asset_storm.
- **`evaluation/coverage_diagnostic.py`** — earliest-proven-miss classifier: PREREQUISITE_INCOMPLETE / BUDGET_STARVATION(deep_stranded|breadth_saturation) / OBSERVATION_GAP / EFFECT_GAP, from prerequisite structure + frontier exit state + stranded-template analysis.

**Instrumentation gap fixed:** persistent mode (the shipped profile) never recorded the terminal frontier (`unexecuted_frontier` was empty), so the diagnostic was blind under the real config. Added a read-only terminal-frontier snapshot to `_explore_persistent` (gated by `record_unexecuted_frontier`, recomputes exit reason from the same monotonic terminal conditions; changes no scheduling). 49 lab/explorer tests green.

### A.3 Leading evidence (pre-baseline, from gated_get traces)
gated_get_lab isolates depth-vs-breadth. At 30s the agent reaches *part* of the deep subtree (reports/settings) but strands `billing_*`, `reports_annual/export`; it exits on the **time deadline with 109 items queued** — budget-bound, not observation-bound. The frontier is clogged with **duplicate global-nav links re-enqueued from every page** (`9×/`, `9×/wiki`, `8×/notes`...), and `duplicate_controls_suppressed=0`: the global-chrome frontier dedup that `multidimensional`/`hierarchical` policies apply (`explorer.py` ~L2375) **is hard-excluded under the shipped `coverage` policy**. The gated_get section links live in `<nav aria-label='main'>` → they are `global_component`, so each distinct nav destination is enqueued once-per-source-page instead of once.

**Candidate C1 (gated, context-scoped global-chrome frontier dedup under `coverage`):** extend the existing proven dedup to the coverage policy behind a flag, using a **context-scoped** key (`+ session_context`) so cross-zone exploration (the siyucms 5/6 guard) is NOT regressed by deduping a nav link across auth zones. Must verify against siyucms before keeping. Structural, bounded, order-only, OFF by default.

### A.4 Baseline (DONE — `bi7d7e8v2`, 5 fixtures × 3 trials × 60s, pentest profile)
Deterministic (trials identical). `evaluation/results/coverage_ab.json`.

| Fixture | recall | deep_recall | exec/inv | replay | always-missed |
|---|---|---|---|---|---|
| workflow_lab | 0.857 | 0.778 | 12/14 | 5 | task_create (write), task_detail (unlock of it) |
| branch_lab | **1.00** | 1.00 | 12/12 | 5 | — saturated |
| breadth_starved_lab | 0.70 | 0.531 | 35/50 | 2–3 | 10 template-distinct-deep (ops_*, reports_funnel/*_detail) + 5 release_*_changelog (semantic-only) |
| gated_get_lab | 0.786 | 0.70 | 11/14 | 6 | billing_invoices, reports_annual, reports_export |
| asset_storm_lab | **1.00** | 1.00 | 9/9 | 9 | — saturated |

`advertised_unexecuted` ≈ 1750–1990 on the labs (vs 206 on the small asset_storm) — the frontier is dominated by re-enqueued chrome + breadth.

### A.5 DIAGNOSTIC — ranked bottleneck (Phase-A deliverable)
`agent1/reports/coverage_diagnostic.json`. **Every fixture exits on the time deadline.** Of 20 persistent misses:
- **19 BUDGET_STARVATION** — deep distinct functional surface stranded behind breadth, at the time deadline, with navigable work still queued. *Not* observation, execution, contract, or restoration failures.
- **1 PREREQUISITE_INCOMPLETE** — workflow_lab `task_detail`, downstream of the starved write `task_create`.

**Recoverable coverage estimate (evidence-based):**
- *Reorder-recoverable, same budget* (deep distinct template stranded behind breadth chrome): breadth_starved ~10 template-distinct-deep + gated_get 3 + workflow 2 (incl. the starved write chain) ≈ **15 operation families** across 3 fixtures. These are the C1 / ordering target.
- *Not structurally recoverable* (no template tell; LLM NO-GO per [[agent1-llm-augmentation-decision]]): breadth_starved 5 `release_*_changelog` — reportable residual, **not** an optimization target.

Ranked lost-coverage sources, biggest first: **(1) global-chrome + breadth re-enqueue crowding the frontier under the `coverage` policy → budget starvation of deep surface** (the dominant, general cause; targeted by C1). (2) Starved prerequisite writes (workflow task_create). (3) Semantic-only deep surface (residual, out of scope).

Refined counts (semantic split): **14 BUDGET_STARVATION + 1 PREREQUISITE = 15 budget/reorder-recoverable** operation families; **5 SEMANTIC_RESIDUAL** (breadth_starved release changelogs — no structural tell; LLM NO-GO; reportable residual, not an optimization target). Conservative reorder-only estimate (never-observed deep templates stranded behind breadth): 10 in breadth_starved.

### B / Phase D — candidate experiments
**C1 — context-scoped global-chrome frontier dedup under `coverage`** (schema flag `global_chrome_frontier_dedup`, default OFF).

*C1 v1 (A/B `bnd1ovp9m`, 3 trials):* **split result — wins on GET-depth fixtures, REGRESSES write-unlock fixtures.**
| Fixture | baseline r/deep | C1v1 r/deep | |
|---|---|---|---|
| gated_get | .786/.70 | **1.00/1.00** | ✅ |
| breadth_starved | .70/.531 | **.78/.719** | ✅ (deep +.19) |
| asset_storm | 1.0/1.0 | 1.0/1.0 | = |
| workflow | .857/.778 | **.50/.556** | ❌ |
| branch | 1.0/1.0 | **.833/.75** | ❌ |

Root cause (proven, not guessed): on write-unlock fixtures the dedup suppressed section-nav links **to routes not yet visited**, so the frontier emptied early (`frontier_empty` at 31 actions vs 100), the write-sweep never ran (`promotable=0`), and the broad section surface was never visited — losing even always-reachable caps. The mechanism interfered with a different app structure exactly as the spec warns.

*C1 v2 (fix):* suppress a chrome link **only when its target route is already observed** — never a link to unvisited surface (a section first seen deep, or one a write just unlocked is always kept). Principled correctness fix, not tuning. **Confirmed (3 trials, `b959xxmht`):** gated_get .786→**1.00** (deep .70→1.00); breadth_starved .70→.72; workflow .857→.857; branch 1.0→1.0; asset_storm 1.0→1.0. **DECISION: KEEP (safe gated flag).** One clear win (gated_get-class: deep surface stranded behind nav-chrome re-enqueue), zero regression.

### B / C2 — template-novelty priority (schema flag `template_novelty_priority`, default OFF)
Hypothesis: boost a control whose target route-TEMPLATE is novel + cancel its depth penalty → descend deep distinct subtrees (breadth_starved hub children). Full arm matrix (recall, 3 trials, `bmxwkvu4r`):

| Fixture | baseline | C1 | C2 | C1+C2 |
|---|---|---|---|---|
| gated_get | .786 | **1.00** | .786 | .929 |
| breadth_starved | .70 | .72 | .68 | **.74** |
| workflow | .857 | .857 | **.714** | **.571** |
| branch | 1.0 | 1.0 | 1.0 | **.917** |
| asset_storm | 1.0 | 1.0 | 1.0 | 1.0 |

**DECISION: NO-GO.** C2 alone regresses the write-unlock workflow fixture and doesn't help gated_get; combined wins breadth_starved but regresses workflow/branch and *lowers* gated_get below C1-alone. Trace cause: the template boost + depth-penalty cancel pulls selection toward novel-template nav links and away from the write-sweep (workflow loses feedback_submit, task_create, project_members) — two mechanisms interfering, the exact failure mode the spec warns of. Flag kept OFF, documented; **C1 carried forward alone.**

**Residual (honest):** breadth_starved's ~10 template-distinct deep caps (ops_*, reports_funnel_detail, reports_*_detail) are reachable by template-boosting only at the cost of write-fixture regressions. No safe mechanism found that cracks deep-hub descent *and* preserves write-unlock coverage. Reported as an open bottleneck, not chased with further heuristic tuning (spec §13).

---

## Experiment index
See `reports/overnight_experiment_index.json` (machine-readable).

## Candidate grid (Phase B — to be prioritized by Phase-A evidence)
| ID | Mechanism | RQ | Status |
|----|-----------|----|--------|
| B1 | operation-family-aware representative exploration | RQ2 | planned |
| B2 | hierarchical region obligations | RQ2 | partly exists (AreaTourPlanner) — audit gap |
| B3 | state-equivalence / novelty correctness | RQ1/RQ2 | planned |
| B4 | workflow recovery / effect observation gaps | RQ3 | planned |
| B5 | saturation detection & region switch | RQ2 | planned |
| B6 | bounded AI fallback (only if a proven semantic bottleneck) | RQ1 | conditional |

---

## Research log (append-only)
- **2026-11-20** — Branch created. Env + infra audit complete. Harness-mapping subagent dispatched; baseline run next.
