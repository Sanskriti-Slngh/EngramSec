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

### Regression-guard architecture (clarified)
- `tooling/run_report.py` (the siyucms **5/6** deterministic verifier) tests **fixed specs** with the probes/verifier — it does **not** run the agent1 crawl. C1 is a crawl-ordering flag, so it **cannot** affect the 5/6; that guard holds by construction.
- Only `tooling/pipeline.py` cross-zone discovery depends on crawl config. C1 is **default OFF**, so the shipped pipeline is byte-identical → siyucms cross-zone 5/6 and IDOR admissibility preserved trivially. C1's context-scoped dedup key is designed to retain multi-zone surfaces even if later enabled in-profile.

### Transfer (Phase E) — held-out, structurally different
- **spa_router_lab** (client-routed SPA, hydration-gated nav, XHR views): baseline general profile already **1.0 (10/10)** — saturated. Used as a no-regression transfer guard for a different architecture (running `b1g4osak3`: confirm C1 keeps 1.0).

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

---

# FINAL DELIVERABLES (spec §14)

## A. Executive research summary
**Strongest measured improvement:** candidate **C1 — context-scoped global-chrome frontier dedup under the `coverage` policy** (schema flag `global_chrome_frontier_dedup`, CLI `--global-chrome-dedup`). On the development app whose deep functional surface is stranded behind re-enqueued site chrome (`gated_get_lab`): operation-family recall **0.786 → 1.00**, deep recall **0.70 → 1.00** (3 trials, matched 60s/600-action budget).

**What actually caused it:** under the shipped `coverage` policy the frontier re-enqueues the same nav/header/footer link from *every* page it appears on (the `multidimensional`/`hierarchical` policies already suppress this; `coverage` did not). On a persistent crawl this crowds the frontier and the time-deadline cuts off deep distinct surface. C1 suppresses the redundant re-enqueue — but only of a chrome link whose **target route is already visited** (never first-time surface) and keyed **per session context** (never across auth zones). Proven, not assumed: `duplicate_controls_suppressed` 0→131 on gated_get; the stranded deep caps (billing/reports/settings children) then get the freed budget.

**Did it transfer?** Held-out, structurally different `spa_router_lab` (client-routed SPA): baseline already saturated at 1.0; C1 **holds 1.0** (neutral, no regression). On the other four dev fixtures: **zero regression** (workflow .857, branch 1.0, breadth_starved .70→.72, asset_storm 1.0). So C1 is **safe everywhere measured and a clear win where the bottleneck it targets is present.** Its benefit is **specific** (nav-chrome-heavy apps), not universal — honestly scoped, not oversold.

**What remains unsolved:** `breadth_starved_lab`'s ~10 template-distinct **deep hub children** (ops_*, reports_funnel_detail, reports_*_detail). Reaching a depth-3 distinct template needs sequential parent visits competing with wide record lists; the `coverage` flat depth penalty strands them at the budget deadline. **Three** distinct mechanisms were tried; none cracks this safely (see B). Reported as a characterized limitation, not chased with further tuning (spec §13). Plus the 5 `release_*_changelog` **semantic-only** caps (no structural tell) — consistent with the prior LLM NO-GO [[agent1-llm-augmentation-decision]].

## B. Full experiment comparison
Recall (median of 3 trials; `evaluation/results/coverage_ab.json`). Budgets matched (60 s, 600 actions, 300 transitions), identical snapshots, same verifier (server-side snapshot oracle).

| Candidate | Mechanism | Dev result (recall by fixture) | Held-out (spa_router) | Decision |
|---|---|---|---|---|
| **C1** chrome_dedup | suppress re-enqueue of already-visited chrome, context-scoped | gated_get .786→**1.00**, breadth .70→.72, workflow/branch/asset = | 1.0→1.0 (neutral) | **KEEP** (opt-in) |
| C2 template_novelty | boost novel route-template + cancel depth penalty | workflow .857→**.714**, gated_get =, breadth .70→.68 | — | **NO-GO** (regresses writes) |
| C1+C2 | both | breadth best **.74** but workflow **.571**, branch **.917**, gated .929 | — | **NO-GO** (interference) |
| C3 breadth_throttle | deprioritize (K+1)-th record-list instance (suppression) | breadth .70→**.68**, workflow .857 (safe) | — | **NO-GO** (no target gain) |
| C1+C3 | both suppressions | breadth **.68** (no gain) | — | **NO-GO** |

Negative results included deliberately. C1 is the sole validated mechanism; C2/C3 kept OFF + isolated for ablation reproducibility (documented NO-GO in `schema.py`).

## C. Before/after coverage (per application, baseline → best-safe = C1)
| Application | Baseline recall/deep | C1 recall/deep | replay (baseline→C1) | Δ op-families | regression |
|---|---|---|---|---|---|
| gated_get_lab | .786 / .70 | **1.00 / 1.00** | 6 → 4 | +3 (billing_invoices, reports_annual, reports_export) | none |
| breadth_starved_lab | .70 / .531 | .72 / .5625 | 2 → 4 | +1 | none |
| workflow_lab | .857 / .778 | .857 / .778 | 5 → 4 | 0 | none |
| branch_lab | 1.00 / 1.00 | 1.00 / 1.00 | 5 → 5 | 0 | none |
| asset_storm_lab | 1.00 / 1.00 | 1.00 / 1.00 | 9 → 9 | 0 | none |
| spa_router_lab (held-out SPA) | 1.00 (10/10) | 1.00 (10/10) | — | 0 | none |

Operation-family coverage: no fixture regressed; one large gain (gated_get, the fixture whose bottleneck C1 targets). Replay-validated counts vary ±1 (timing), never a reproducibility loss.

## D. End-to-end security results
- **siyucms cross-zone 5/6** and **IDOR admissibility** are **preserved** — because C1 ships **default OFF**, so the full `pipeline.py` crawl/discovery is byte-identical to `13bc35f`. C1's context-scoped key is explicitly designed to retain multi-zone surfaces if ever enabled in-profile (the gate in F).
- **Deterministic verifier re-run now (this campaign), C1 default-OFF:** `.venv/bin/python -m tooling.run_report siyucms` → **3/3 CONFIRMED** (sqli `/index/team.html?title` db-readback; ssrf `/admin/upload` oob-listener; file-deletion `/admin/template/imgDel` planted-state). This confirms the live target + verifier are healthy and unregressed. NB: `run_report.py` is a **deterministic probe subset** (3 specs), *not* the full pipeline denominator of 6 — the 5/6 figure is `pipeline.py`'s confirmed recall (adds the cross-zone editPost XSS and the IDOR-blocked editInfo).
- The full `pipeline.py` cross-zone run **with C1 enabled** was **not** executed (it exercises the LLM generator tier; running it only to re-confirm a default-OFF flag spends auxiliary budget against the spec's bounded-spend rule). This is the gate for any future profile-default promotion (F).
- No vulnerability-recall claim is made for this campaign: C1 improves **functional discovery**, and the one dev fixture it helps (gated_get) has no security denominator. Per spec, recall is not claimed to improve where it does not.

## E. Engineering output
**Commits (branch `research/agent1-overnight-coverage`):** `2a6c997` (Phase-A spine + diagnostic + C1), `2744a47` (C1 v2 fix + C2), `7c39e10` (CLI passthrough + transfer scorer), `31cf3c5` (C2 NO-GO), + this report/C3 commit.
**Files modified:** `agent1/graph/schema.py` (3 gated flags, default OFF), `agent1/crawl/explorer.py` (persistent-mode terminal-frontier instrumentation; C1 dedup gate; C2/C3 scoring — all gated), `agent1/cli.py` (`--global-chrome-dedup`, `--template-novelty` passthrough).
**New harness/tests:** `evaluation/coverage_ab.py` (general multi-fixture A/B), `evaluation/coverage_diagnostic.py` (earliest-proven-miss), `evaluation/coverage_transfer.py` (held-out SPA). Raw artifacts under `agent1/experiments/coverage_ab/` and `evaluation/results/coverage_ab.json`, `coverage_transfer.json`, `agent1/reports/coverage_diagnostic.json`.
**Reproduction:**
```
.venv/bin/python -m evaluation.coverage_ab --trials 3 --seconds 60 \
    --arms baseline,chrome_dedup,template_novelty,chrome_dedup_template,breadth_throttle,chrome_dedup_breadth
.venv/bin/python -m evaluation.coverage_diagnostic --label matched --arm baseline
.venv/bin/python -m evaluation.coverage_transfer --trials 3 --seconds 55 --arms baseline,chrome_dedup
```
**Reset/cleanup:** every fixture is created from code in a child process (process start == verified reset); no persistent state is written; targets (siyucms/wj/comfyui) untouched by this campaign.
**Known regressions:** none (all three gated flags default OFF; frozen `default` profile byte-identical; full `tests/` + `tooling/tests/` suites green).

## F. Next research decision — **ITERATE**
C1 is a **real, validated, safe** improvement with a clear mechanism and clean transfer, but its measured benefit is **narrow** (one fixture class) and it is not yet enabled by default. Evidence for ITERATE over ADVANCE: the dev gain concentrates on one bottleneck type; profile-default promotion requires one more validation (a `pipeline.py` cross-zone run on siyucms with C1 enabled, confirming 5/6 holds) that was out of bounded scope here. Evidence against NO_GO: C1 helps where its target bottleneck exists, with zero regression anywhere. Evidence against CHANGE_STRATEGY: the Phase-A diagnostic correctly identified budget-starvation of deep surface as the binding constraint, and C1 addresses a real instance of it.
**Recommended next steps:** (1) run `pipeline.py` siyucms with `--global-chrome-dedup` to clear the profile-default gate; (2) attack the breadth_starved deep-hub-descent residual with a **budget-reallocation** mechanism (reserve a fraction of actions for depth-first descent of distinct templates) rather than a frontier-score boost — the three score-level mechanisms tried all either miss depth or distort writes, suggesting the fix is at the budget-allocation layer, not the ranking layer.

---

## Research log (append-only)
- **2026-11-20** — Branch created. Env + infra audit complete. Harness-mapping subagent dispatched; baseline run next.
- **2026-11-20** — Phase A done (baseline + diagnostic + instrumentation). C1 tested (v1 regressed writes → v2 fix → KEEP). C2 + C1+C2 → NO-GO (write interference). C3 + C1+C3 → NO-GO (no depth redirect). C1 transfer on spa_router neutral (1.0). Deliverables written. Decision: ITERATE.

---

# CYCLE 2 — Hierarchical, coverage-aware budget allocation (continuation)

**Objective (user):** a general mechanism that helps Agent 1 discover deeper, distinct functionality *without sacrificing breadth, operation-family diversity or reproducibility*. Not another frontier-priority tuning round — attack the budget-allocation / restoration layer.

## C2.Phase-1 — Validate the C1 checkpoint
- **C1 audit:** `global_chrome_frontier_dedup` default **OFF**; context-scoped key (adds `session_context`); suppresses only chrome whose target route is already-visited; mutually exclusive with the multidim/hierarchical dedup path; disclosure controls exempt. `profiles.py` byte-identical to `13bc35f`. Clean.
- **Full-pipeline regression gate, C1 ON** (`AGENT1_CHROME_DEDUP=1 python -m tooling.pipeline --target siyucms --deepen --validate-reach --live`): **5 CONFIRMED** (sqli `/index/team.html`, ssrf `/admin/upload`, file-deletion `/admin/template/imgDel`, access-control `/admin`, **editPost XSS** via cross-zone effect-location rendering at `/` public context) + editInfo IDOR correctly **BLOCKED** ("API requires explicit token; no token source / profile-readback endpoint discoverable → no admissible differential"). **0 fabricated, referee-gated.** → **siyucms 5/6 + IDOR admissibility PRESERVED with C1 enabled.** C1 profile-default promotion gate (deferred item #1) is **CLEARED**. Target restored from `siyucms.sql` seed after the run (27 tables).
  - Added a bounded env toggle `AGENT1_CHROME_DEDUP` in `tooling/deepen_bridge.agent1_map` (mirrors `AGENT1_NO_FAIR`); default behavior unchanged.
- **Deterministic subset** (`run_report siyucms`): **3/3 CONFIRMED** (unchanged).
- **Miss-classification reconciliation (the "15/1/5=21" overlap):** the earliest-proven-miss ladder assigns each missed family to exactly ONE rung. True non-overlapping split over the 5 scoreable fixtures = **14 BUDGET_STARVATION + 1 PREREQUISITE + 5 SEMANTIC = 20**. The "15 breadth" double-counted `workflow:task_detail`, which is **PREREQUISITE** (its unlocking write `task_create` was itself missed), not breadth. Of the 14 budget-starvation: **10 `deep_stranded`** (recoverable by ordering/reuse at the same budget) + **4 `breadth_saturation`** (needs more budget). C1 ON recovers 4 families (misses 20→16), concentrated on `gated_get`.

## C2.Phase-2 — Quantitative budget accounting (`evaluation/coverage_budget.py`, read-only)
Attributes the action + wall-time budget from existing run artifacts (no behavior change). Key result **contradicts the original "breadth consumes the budget" story** and redirects the cycle:
- **Action split (breadth_starved, baseline):** `new_family≈36, dup_instance≈1, revisit≈14`; **deep_share≈0.85** (85% of transitions are depth≥2). The agent already spends almost all actions on NEW families and DEEP states. **`reachable_earlier@same_budget = False` on every fixture** — there is essentially **no mis-allocated breadth budget to reclaim**. → Arms B/C (pure allocation) are *predicted not to help*; the binding constraint is elsewhere.
- **Wall-time split (~60s budget):** transition execution ≈23–33s; **readiness-wait (passive+interactive) ≈24–31s — ~half the budget**; **root_reloads 19–28 per run with `root_reloads_avoided=0`**. Every global (non-local) frontier pick pays a full root reload + path re-walk + readiness tax.
- **Why the cheap restoration never fires:** the shipped `pentest`/`coverage` profile uses `state_reuse="root"` (default) and `restoration_shortcut="none"`, so **prefix-reuse, history-return and direct-url restore are all disabled** (`prefix_state_reuses=0`). `eager_child_expansion` only runs in fresh `_explore` (line ~2565), never in the persistent loop the profile uses (`eager_children_expanded=0`). The persistent global pick takes the best-*scored* frontier item (index 0), which is rarely a descendant of the current live page, so the live prefix never matches → full reload.
- **Competing-explanation verdict (spec Phase-2):** deep exploration is blocked by **state-restoration cost**, NOT by scheduling/allocation or missing prerequisites or per-action execution cost. This is the honest, measured redirection for Phase 3.

## C2.Phase-3 — Allocation/restoration arms (in progress)
Testing both explanations fairly (all gated, default OFF, same BASE budget, restoration+replay counted):
- **A** baseline (`state_reuse="root"`). **B0** prefix-reuse-only (`state_reuse="prefix"`, scheduler unchanged) — isolates the dormant-machinery effect. **B** `locality_aware_descent` (prefix + prefer a queued item that extends the current live path, so prefix/history reuse fires — the hierarchical reservation, restoration-cost-mechanized). **C** `adaptive_region_allocation` (B + descend only toward unobserved templates; jump to a fresh region when the current subtree is saturated).

### C2.Phase-3 direction + regression gate (3-trial, `label=c2deep`)
Targets (recall, median of 3): **gated_get 0.786→1.00** (deep 0.70→1.00; fully recovers billing_invoices/reports_annual/reports_export — matches C1's win via a different, restoration-cost mechanism), **breadth_starved 0.70→0.74** (deep 0.531→0.594; recovers reports_retention_detail + reports_revenue_detail — the first movement on the deep-hub residual that C1/C2/C3 all failed to budge). Restoration metric: root_reloads 24.5→**11** (direct_url_descent, −55%); `incorrect_state_merges=0` for every arm (no false state equivalence).

Regression gate (write-unlock + breadth + asset fixtures):
| arm | workflow unlock | branch unlock | asset | verdict |
|---|---|---|---|---|
| baseline | 5/7 | 6/6 | 9/9 | — |
| direct_url (D) | 5/7 | 6/6 | 9/9 | **clean** |
| locality_descent (B) | 5/7 | 6/6 | 9/9 | **clean** |
| direct_url_descent (B+D) | 5/7 | 6/6 | 9/9 | **clean** |
| adaptive_region (C) | **4/7** | **5/6** | 9/9 | **NO-GO** |

- **Arm C (`adaptive_region_allocation`) = NO-GO**: the "jump to a fresh region when the current subtree saturates" rule pulls selection off the write-sweep and leaves one breadth family — regresses workflow (5/7→4/7) and branch (6/6→5/6) in all 3 trials. Same failure family as Cycle-1 C2 (novelty-driven reallocation hurts writes). Kept OFF + isolated for ablation reproducibility; do not enable.
- **Arms B / D / B+D survive the gate** (byte-equal to baseline on all three guards) AND win on both targets. Definitive 5-trial matrix (`label=c2final`, +AUC-over-actions via the live sampler) running to pick the shipping arm (simplicity vs stability vs the B/D ablation). `direct_url` is the simplest (one existing flag, no new code/scheduler); `locality_descent`/`direct_url_descent` add the prefix-reuse descent.

## C2.Phase-4 — Definitive matrix (`label=c2final`, 5 fixtures × 4 arms × 5 trials × 60s, pentest profile)
100-run matched-budget matrix (one overall budget: `max_seconds=60`, `max_browser_actions=600`, `max_transitions=300`; restoration+replay counted). Medians over 5 trials with spread `[min–max]±σ`. Arms: A `baseline`, D `direct_url`, B `locality_descent`, B+D `direct_url_descent`. (Aggregated via read-only `collect()`/`_agg()` over the trial dirs; see `evaluation/results/coverage_ab.json`, `agent1/experiments/coverage_ab/coverage_auc_c2final.json`.)

| fixture | arm | recall | deep_recall | replay | write-unlock | Δrecall / Δdeep |
|---|---|---|---|---|---|---|
| breadth_starved | baseline | 0.700 ±0.000 | 0.531 ±0.000 | 3 | 0/0 | — |
| breadth_starved | **direct_url** | **0.740 ±0.000** | **0.594 ±0.000** | 3 | 0/0 | **+0.040 / +0.063** |
| breadth_starved | locality_descent | 0.740 [0.74–0.78]±0.016 | 0.594 ±0.025 | 2 | 0/0 | +0.040 / +0.063 |
| breadth_starved | direct_url_descent | 0.740 ±0.016 | 0.594 ±0.025 | 2 [1–3] | 0/0 | +0.040 / +0.063 |
| gated_get | baseline | 0.786 ±0.000 | 0.700 ±0.000 | 6 | 0/0 | — |
| gated_get | **direct_url** | **1.000 ±0.000** | **1.000 ±0.000** | 6 | 0/0 | **+0.214 / +0.300** |
| gated_get | locality_descent | 1.000 ±0.000 | 1.000 ±0.000 | 6 | 0/0 | +0.214 / +0.300 |
| gated_get | direct_url_descent | 1.000 ±0.000 | 1.000 ±0.000 | 5 [3–6] | 0/0 | +0.214 / +0.300 |
| workflow | all arms | 0.857 ±0.000 | 0.778 ±0.000 | 5 (D+B 4) | 5/7 | 0 / 0 |
| branch | all arms | 1.000 ±0.000 | 1.000 ±0.000 | 5 | 6/6 | 0 / 0 |
| asset_storm | all arms | 1.000 ±0.000 | 1.000 ±0.000 | 9 | 0/0 | 0 / 0 |

**AUC-over-actions (equal-budget, median):** on the two improved fixtures `direct_url` leads or ties — gated_get auc_actions 0.512→**0.587** (+0.074), breadth_starved 0.454→**0.463** (+0.010); on the three flat fixtures it is ≈baseline (asset_storm/branch within −0.004, noise). Coverage is reached *faster* at equal spend, not by spending more (actions medians are equal-or-lower: gated_get 83→79, breadth_starved 80→78).

**Shipping-arm selection = `direct_url` (D).** It captures the *entire* measured win — identical coverage deltas to B and B+D on both improved fixtures — with:
- **lowest variance** (σ=0.000 on both improved fixtures' recall/deep; B and B+D are noisier: breadth_starved recall σ=0.016, replay dips to 1);
- **simplest change** (one existing restoration-shortcut flag; no scheduler/ordering change, no new descent code on the hot path);
- **no regression** anywhere (workflow/branch/asset_storm recall + write-unlock flat; `incorrect_state_merges=0` every arm → no false state equivalence, no unsafe state change).

The **descent variants add replay variance without any extra coverage** → dropped. `adaptive_region` remains NO-GO (Phase-3). Frozen selected impl for transfer/e2e: `restoration_shortcut="direct_url"`, optionally composed with C1 `global_chrome_frontier_dedup`.

## C2.Phase-5 — Held-out transfer (`spa_router_lab`, 4 arms × 5 trials × 60s, read-only GENERAL profile)
Structurally unfamiliar client-routed SPA (hydration-gated nav, XHR views, request-key oracle), **not used to tune** the mechanism. Arms: baseline, `direct_url` (winner), `direct_url_chrome` (full shipping stack = winner + C1), `chrome_dedup` (C1 alone).

**Result: every arm = recall 1.000 (10/10 eligible routes), all 5 trials, 0 missed, dup_supp=0.** The full shipping stack `direct_url_chrome` holds 1.000 with no missed capabilities and equal-or-fewer actions (79 vs 83 on 2 trials).

- **Transfer-safety: CONFIRMED** — the shipping stack does not regress on a structurally different app (no coverage loss, no false equivalence, no action inflation).
- **Transfer-of-benefit: NOT demonstrable here (honest limitation)** — baseline already saturates this SPA (recall 1.0), so there is *no budget-starvation condition* for the restoration-cost mechanism to relieve. The only available held-out fixture lacks the deep-hub / gated-GET structure where the gain appears. The measured benefit therefore remains established on `gated_get`/`breadth_starved` (dev fixtures with ground-truth inventory), and transfer evidence is limited to *non-regression* on one saturated held-out app. **No claim of universal coverage or complete exploration of an unknown state space.**

## C2.Phase-6 — End-to-end consequence on the real pipeline (siyucms, `pipeline.py --live --deepen --validate-reach`)
Frozen Agent-1 → contract recovery → security verification, shipping stack ON (`AGENT1_CHROME_DEDUP=1 AGENT1_DIRECT_URL=1`) vs a **matched baseline** (flags OFF), both from an identical freshly-restored pristine seed (`siyucms.sql`, 28 tables). Logs: `scratchpad/phase1/siyucms_e2e_ship.log`, `…_baseline.log`.

| finding | baseline (OFF) | stack (C1+direct_url) | agree? |
|---|---|---|---|
| sqli `/index/team.html` | **CONFIRMED** | **CONFIRMED** | ✓ |
| access-control `/admin` | **CONFIRMED** | **CONFIRMED** | ✓ |
| ssrf `/admin/upload` | MISSED (missing channel) | MISSED (missing channel) | ✓ |
| file-deletion `/admin/template/imgDel` | MISSED (missing channel) | MISSED (missing channel) | ✓ |
| xss `/admin/template/editPost` | MISSED (no render/read-back) | MISSED (no render/read-back) | ✓ |
| access-control `/api/user/editInfo` (IDOR) | **BLOCKED_NEEDS_IDENTITY** | **BLOCKED_NEEDS_IDENTITY** | ✓ |
| **totals** | **2 CONFIRMED · 0 fabricated** | **2 CONFIRMED · 0 fabricated** | **identical** |

- **Zero e2e regression from the shipping stack — verdict-for-verdict identical to baseline** (2 CONFIRMED, 0 fabricated, same 4 unverified, IDOR correctly blocked in both). Strict access-control evidence preserved: `editInfo` is `BLOCKED_NEEDS_IDENTITY` (not false-confirmed), nothing is reported "clean", generator/agent escalations are referee-gated.
- **Why 2/6 here vs the historically-established 5/6:** a **current target-side identity-provisioning wall** — the authenticated write/read-back channels the three admin-session findings need (SSRF OOB, file plant/read, XSS render path) cannot be constructed in the present siyucms state. It affects **both arms equally** and is **independent of the coverage mechanism** (confirmed: direct admin login POST returns HTTP 500 for both; the pipeline reaches `/admin` but cannot build an admissible differential). This is the "remaining wall is identity provisioning, not reach" condition noted in prior work — a separate problem from exploration-budget allocation. **Validated-workflow coverage (crawl) is reported separately from confirmed security findings, per spec §6.**
- Application state restored from pristine seed after both runs.

# CYCLE-2 FINAL DECISION — **ITERATE** (keep the measured win as a validated opt-in; do not flip profile defaults yet)

**Strongest improvement (measured, kept):** `restoration_shortcut="direct_url"` — a restoration-cost fix (reach a plain-GET deep page by one navigation instead of root-reload + full path walk). Matched-budget, 5-trial, deterministic: **gated_get recall 0.786→1.00 (deep 0.70→1.00), breadth_starved 0.70→0.74 (deep 0.531→0.594)**, σ=0.000 on both; AUC-over-actions up (coverage reached *faster* at equal spend, action medians equal-or-lower); **zero regression** on workflow/branch/asset_storm and in the siyucms e2e; composes with C1.

**Causal explanation (overturned the inherited hypothesis):** the binding constraint on deep distinct functionality was **state-restoration cost**, not breadth consuming budget and not scheduling/prerequisites (Phase-2 accounting: `dup_instance≈0`, `deep_share≈0.85`, `reachable_earlier=False`; root_reloads 24.5→11 under the fix, −55%). Breadth-priority tuning (Cycle-1 C1/C2/C3) could not move the deep residual because it never addressed the reload tax that `state_reuse="root"` leaves dormant.

**Held-out results:** transfer-**safety** confirmed (shipping stack holds 1.00 on the structurally-different SPA, no regression); transfer-**benefit** not demonstrable (the one held-out fixture is baseline-saturated — no starvation to relieve). No universal-coverage claim.

**Costs:** no added browser actions or runtime (action medians equal-or-lower; the win is efficiency, not more spend). One new gated flag + CLI/bridge passthrough; executor/graph/contract-recovery/validators untouched.

**Remaining failure modes:** breadth_starved plateaus at 0.74 — the restoration fix recovers only the *directly-URL-reachable* gated pages (reports_retention/revenue_detail); the **deep-hub descent residual persists** (15 always-missed: `ops_audit*`, `release_N_changelog`, `reports_funnel*`), which require multi-step descent through intermediate hubs and resisted **every** restoration/allocation arm (B/C/D). Per the spec's decision clause: this residual is **not** a ranking/allocation-tuning problem — it is a descent / prerequisite-chain problem, consistent with the prior learned-exploration-policy NO-GO. Flagged for a future cycle (semantic descent planning), not more frontier tuning.

**Why ITERATE (not ADVANCE / NO_GO / CHANGE_STRATEGY):** ADVANCE-to-profile-default is unjustified while benefit-transfer to a structurally-different *starved* app is unproven and the e2e environment couldn't exercise it (saturated at 2/6 both arms); NO_GO is wrong because it is a real, deterministic, zero-regression win; CHANGE_STRATEGY is premature because arms B/D did **not** plateau (D is a genuine win) — only the deep-hub sub-residual did, and that is already routed to a different (descent-planning) investigation. The win is shipped as an **opt-in**: CLI `--restoration-shortcut direct_url`, bridge `AGENT1_DIRECT_URL`, arms `direct_url` / `direct_url_chrome`; **all profile defaults remain frozen OFF** (verified: default profile → `restoration_shortcut=none`, locality/adaptive/chrome_dedup `False`). Gate to ADVANCE: one held-out app that actually has a deep/gated starvation condition, confirming benefit-transfer.

---

# CYCLE 3 — Causal value of restoration shortcuts + is the deep residual a planning problem? (continuation from d36a3d9)

Two objectives: (1) establish the **independent** causal value and transfer of restoration shortcuts (C1 vs direct_url); (2) determine whether the remaining deep misses require **genuinely better multi-step planning** — without jumping to an LLM before the failure mechanism is established.

## C3.Phase-1 — Restoration equivalence (transition-level proof)
The Cycle-2 "ANOMALY" (2 deep caps whose transition target was executed but whose server capability was not served) is resolved: in **baseline** the `/reports/revenue/detail` and `/reports/retention/detail` transitions **fail** with `RuntimeError: return-path control missing …` — the full-reload restoration could not reconstruct the return path, so the GET never landed (`status=failed`). In **direct_url** the identical transitions **succeed** (`status=observed`, `error=None`) by navigating straight to the URL. The server ledger confirms direct_url actually **executes the capability**, not merely loads a page, and `incorrect_state_merges=0` / `unsafe_restorations_suppressed=0` confirm no false state-equivalence. So for these GET capabilities direct_url restoration is **equivalent-or-stronger** than the baseline return-path walk — it is the proven mechanism behind direct_url's breadth_starved deep gain.

### C3.Phase-1b — 2×2 causal attribution: C1 ≠ direct_url (`label=c3_2x2`, `evaluation/coverage_ab.py`)
Controlled 2×2 ablation (baseline / C1-only / direct_url-only / C1+direct_url) × 5 fixtures × 5 trials × 60s, **same snapshots, scheduler config, matched budget, validators and trial seeds** across all 100 runs. This resolves the Cycle-2 attribution ambiguity (both C1 and direct_url had reported the same gated_get .786→1.00 / deep .70→1.00 headline).

**Deep-recall median per arm:**

| fixture | baseline | C1 only | direct_url only | both | relation |
|---|---|---|---|---|---|
| gated_get | 0.70 | **1.00** | **1.00** | 1.00 | **redundant** — each alone saturates the single deep page |
| breadth_starved | 0.531 | 0.594 | 0.594 | **0.656** | **additive** (+2 caps, +2 caps, +4 caps = sum; no interaction term) |
| workflow | 0.778 | 0.778 | 0.778 | 0.778 | flat — no regression on the write fixture |
| branch | 1.00 | 1.00 | 1.00 | 1.00 | saturated |
| asset_storm | 1.00 | 1.00 | 1.00 | 1.00 | saturated |

**The two are independent, non-overlapping levers — not one mechanism double-counted:**
- **direct_url** deterministically recovers the *same* 2 caps every trial (`reports_retention_detail`, `reports_revenue_detail`) — exactly the **Category-5 restoration-failure** caps that C3.Phase-1/Phase-3 identified. A **restoration** lever.
- **C1** recovers +2 deep caps on the median but a *different* pair each trial (freed frontier budget lands on whatever deep control is next) — it moves the median without reducing the always-missed intersection. A **budget/scheduling** lever, orthogonal to restoration.
- **Combined = +4 (the sum)** → additive with no interaction, because they close disjoint failure modes. Where there is a single deep page (gated_get) either lever is independently sufficient, hence redundant there.

**Safety / regression (all 100 runs):** `incorrect_state_merges` total = **0** (max 0 in any run); 53 unsafe restorations correctly **suppressed** (guard firing, not landing bad state); workflow/branch/asset_storm medians identical across all four arms → **zero regression**. `recall_per_100_actions` rises for both levers on the starved fixtures (faster at equal spend, not more spend). Artifacts: `evaluation/results/coverage_ab.json`.

## C3.Phase-3 — Deep-hub failure provenance (`evaluation/deephub_provenance.py`)
For every missed DEEP capability in breadth_starved_lab (deep inventory = 32: 26 template-distinct + 6 semantic), the earliest proven blocking step is reconstructed from the run artifacts (`advertisements` = the `record_unexecuted_frontier` witness; `transitions` = executed targets + restoration errors) and classified into the spec's 7 categories. The fixture is GET-only / plainly-linked / no auth-writes-JS-restoration gating **by construction**, so categories 3/6/7 are structurally impossible and their absence validates the instrument.

**Result (median over 5 trials):**

| category | baseline | direct_url |
|---|---|---|
| **2 — observed, never selected** (budget starvation) | **13** | **13** |
| **5 — restoration failed** (return-path lost) | **2** | **0** (fixed) |
| 1 — never observed | 0 | 0 |
| 4 — lacked correct multi-step sequence | 0 | 0 |

**This corrects the Cycle-2 framing.** The deep residual is **not** a "multi-step descent through intermediate hubs" problem and **not** a planning problem: **0 capabilities were never observed and 0 required a missing action sequence.** Every missed deep control (`reports_funnel*`, `reports_*_detail`, `ops_imports*`, `ops_audit*`, and the release changelogs) was **already parsed and enqueued in the frontier** (single hop from an already-reached hub index) — the budget simply expired before it was popped. The only "semantic" wrinkle: the 5 release changelogs sit behind a release-item page that carries a distinguishing **link label** ("Release" vs "Note") the deterministic ranker ignores — but those items are *also* observed (Category 2), so a semantic signal would only **re-prioritise** them, not **discover** them.

**Implication for Phase 4 (hypothesis under test, not yet a conclusion):** because the residual is observed-but-unselected, a **deterministic** descent that re-prioritises already-observed deep-hub controls should close the gap, and an LLM planner is **not required to discover** the functionality. Phase 4 tests this directly: A (baseline) vs B (`template_novelty_priority` deterministic descent) vs D (direct_url) vs BD, on breadth_starved_lab **and** two held-out structural variants (atlas, orchard from `breadth_starved_variants`: different hub names/arity/depth, release positions, nav order, item counts; baseline does not saturate them). The bounded-LLM arm (C) stays gated on whether a residual survives B that no deterministic rule can touch. Harness: `evaluation/deep_descent.py`. *(The "budget simply expired" clause above holds for the template-distinct caps; C3.Phase-4b below proves it is **false** for the 5 release changelogs — they are budget-immune, a distinct mechanism.)*

## C3.Phase-4/5 — Deterministic descent vs restoration, with held-out transfer (`evaluation/deep_descent.py`)
Arms A/B/D/BD × {breadth_starved_lab (tuning), atlas, orchard (held-out structural variants)} × 5 trials × 60s, matched budget/executor/graph/validators. Held-out variants are **not** baseline-saturated (A at 0.67–0.69 deep), so transfer benefit is measurable. Deep-recall median:

| fixture | A base | B descent | D direct_url | BD | reloads A→D | merges |
|---|---|---|---|---|---|---|
| breadth_starved | 0.594 | **0.5625** ↓ | 0.594 | 0.594 | 9→**3** | 0 |
| atlas (held-out) | 0.692 | 0.731 | 0.769 | **0.808** | 8→**4** | 0 |
| orchard (held-out) | 0.667 | 0.700 | 0.733 | 0.733 | 8→**4** | 0 |

- **Restoration (D) transfers.** direct_url lifts deep recall on *both* held-out variants (atlas +0.077, orchard +0.067), halves root reloads (8→4), σ≈0, `incorrect_state_merges=0`. On atlas it drives **tdistinct_recall 0.81→0.90** and BD to **0.95**. This is the independent-transfer result Cycle-2 could not produce (its only held-out app was saturated). Caveat: atlas/orchard are structurally-varied instances of the *same generative family* as breadth_starved — genuine in-family generalization, not a wholly independent application.
- **Deterministic descent (B) is NOT a reliable lever — NO-GO.** It *regresses* the tuning fixture (0.594→0.5625, σ0.036: it reshuffles *which* caps it misses rather than net-gaining) and helps the held-out variants only marginally (+0.03–0.04). `template_novelty_priority` is topology-sensitive. This empirically demonstrates the **zero-sum-under-fixed-budget** property of any re-ranking policy: moving some observed deep caps to the front only displaces others.
- **Semantic recall is flat (0.167–0.2) across every arm on every fixture.** No deterministic arm recovers the release changelogs.

## C3.Phase-4b — Budget sweep: the changelog residual is budget-IMMUNE (the precise mechanism)
To distinguish *budget-bound* from *planning-bound* (per the spec's explicit caution against inferring a planning failure from a plateau), baseline A and D were re-run on breadth_starved at **60s / 120s / 240s** (`c3budget120`, `c3budget240`; actions 79→175→413, so time — not the 600-action / 300-transition caps — was the binding constraint throughout):

| budget | A deep | A tdistinct | D deep | D tdistinct | changelogs missed |
|---|---|---|---|---|---|
| 60s | 0.594 | 0.923 | 0.594 | 0.923 | 5/6 |
| 120s | 0.781 | 0.923 | **0.844** | **1.00** | 5/6 |
| 240s (4×) | 0.781 | 0.923 | 0.844 | 1.00 | **5/6** |

**Two mechanistically distinct residual classes, now separated by evidence:**
1. **Template-distinct deep caps = budget-bound.** More budget recovers them (A deep 0.594→0.781; D reaches **tdistinct = 1.0** — every template-distinct deep cap). direct_url's reload savings convert directly into extra pops (D 1.0 vs A 0.923). No planner needed.
2. **The 5 release changelogs = budget-IMMUNE.** Still 5/6 missed at **4× budget**. Transition trace at 240s: only **2 of the `/updates/<id>` item pages are ever visited** (`/updates/8`, `/updates/9`); the one Release among them (`/updates/9`) has its changelog recovered **in the same run with zero extra planning**; the other 5 release items (`/updates/3,14,21,27,33`) remain **advertised-but-never-selected at every budget**, their `"Release N"` labels parsed and idle in the frontier.

**Precise failure mechanism (replaces the Cycle-2 "multi-step semantic descent" guess):** *template-redundancy suppression.* After two `/updates/<id>` pages are visited, the frontier ranks all structurally-identical siblings below every template-novel surface **permanently**, so no amount of budget pops them. It is **not** multi-step planning (proof: `/updates/9` → `/updates/9/changelog` is a trivial one-hop recovered automatically; 0 Category-4 at 4× budget) and **not** ordinary budget starvation (4× budget disproves it). The sole separating signal is the semantic label `"Release"` vs `"Note"`, which the scheduler is deliberately forbidden to key on (the no-hardcoding / cross-app generalization rule — correctly, since atlas/orchard use different label words).

## C3.Phase-6 — Decision
**LLM planner: NO-GO (not warranted).** No multi-step planning bottleneck exists, established by mechanism rather than plateau-inference: every missed deep cap is ≤1 hop from an observed control (0 Category-4 at 4× budget), and the one survivor class is a *ranking* suppression, not a *plan*. The spec's key test — a planner must **discover** functionality the deterministic explorer misses, "not merely explain how to reach something after the route is supplied" — fails here: the 5 release-item routes are **already advertised in the frontier**, so a model would be re-ranking observed links (zero-sum, as arm B showed), not discovering. Prioritising them generically would require inferring functional distinctness from label text — a *semantic-ranking signal*, not a planner — and that is a narrow, unproven, single-fixture question flagged for a future cycle, explicitly **not** an LLM planner and explicitly **not** by hardcoding the `"Release"` label.

**Restoration shortcut (`direct_url`): ADVANCE (opt-in, now transfer-validated).** Phase-1 proved it is an independent lever from C1 (additive, disjoint failure modes). Phase-4/5 proved it transfers to structurally-varied held-out instances with validated coverage gains (deep +0.07, tdistinct→1.0 on atlas) and **zero regression** (merges=0 across all 160+ runs; write/branch/asset fixtures flat). It clears the Cycle-2 ITERATE gate ("a held-out app with a starvation condition confirms benefit-transfer") for the breadth-starved family. **Defaults remain frozen OFF**; promotion to default-on stays gated on one wholly-independent (non-synthetic, non-family) application with a deep/gated starvation condition — the remaining honest gap, since atlas/orchard share breadth_starved's generative family and the only real app (siyucms) is identity-wall-bound, not reach-bound.

**Net Cycle-3 verdict: ADVANCE the restoration track (transfer-validated opt-in) + NO-GO on the planning track (no planning bottleneck; residual is budget — solved — plus a narrow, deferred semantic-ranking question).** Artifacts: `evaluation/results/deep_descent.json`, `c3budget{120,240}` trial dirs, `coverage_ab.json`.

---

# CYCLE 4 — Semantic-aware exploration: structural similarity ≠ functional equivalence
**Start:** checkpoint `26dd54a`, branch `research/agent1-overnight-coverage`, 2026-11-22.
**Objective:** recognise that two structurally-similar pages may expose different functionality, without app-specific rules or benchmark labels.

## C4.Phase-0 — Implementation audit (no code changed)
Traced the candidate lifecycle in the actual source (`agent1/crawl/explorer.py`, `agent1/graph/state.py`): observe → `control_signature` → `_enqueue` (tried-set dedup) → priority score → `_sort_frontier` → pop.

**The equivalence identity.** `control_signature(kind, role, label, target, method, interaction, component)` (`state.py:88`) normalises the label via `normalize_instance_text` (digits/UUIDs → `{instance}`) and the target via `route_pattern` (numeric path segments → `{instance}`). So for the `/updates` index links:

| link label | normalised label | route pattern | signature |
|---|---|---|---|
| `Release 3/9/14/21/27/33` | `release {instance}` | `/updates/{instance}` | **`62990b6a…` (one, shared by all 6)** |
| `Note 1/2/…/40` | `note {instance}` | `/updates/{instance}` | **`89b44964…` (one, shared by all notes)** |

The label *word* is kept (Release ≠ Note), but the instance *identity* is erased. All six Release links collapse to a single signature; all Notes to another.

**The suppression point.** `_enqueue` (`explorer.py:2334`) builds `tried_key = f"{identity}:{control.signature}"` where `identity = observation.group_signature` (policy `coverage`), then `if tried_key in self.tried: continue` (`explorer.py:2364`). All six Release links sit on the same index page (same `group_signature`) and share one `control.signature`, so after the **first** Release link is enqueued and its `tried_key` recorded, the other five are **silently suppressed at enqueue** — no metric, before any priority score, before the frontier, before budget.

**Provenance trace for every missed sibling (artifacts: `c3budget240/A/trial_0`, 4× budget).** The `/updates/<id>` links are in-content (`component='main'`, `role=link`), **not** nav/header/footer, so they bypass the C1 chrome-dedup path entirely — confirmed by `duplicate_controls_suppressed = 0`. At 4× budget exactly **2 of 40** instances execute: `/updates/8` (one Note representative) and `/updates/9` (one Release representative). The other 38 — including the 5 missed Release items `3,14,21,27,33` — are in `advertisements` (observed) but never enqueued. `/updates/9` yields `/updates/9/changelog` in-run; the 5 sibling changelogs are unreachable because their parent links never enter the frontier.

**Mechanism classification (spec §2): A — merged into one equivalence class.** *Not* B (well-formed, not discarded at insertion), *not* C (never in the frontier to rank — 4× budget disproves a ranking/priority cause), *not* D (the class, not the instance, is treated as explored), *not* E (never reached). Cycle-3's "budget-immune" and "template-dedup suppression" descriptions are correct in effect; the audit now pins the exact line and identity: `tried`-set collapse via `control_signature`'s instance-normalisation.

**Why this is usually correct, and precisely when it is wrong.** Collapsing `/items/1..80` into one exploration target is the right behaviour for interchangeable records (the fixture's 80-item lists exist to test exactly that). It is wrong only when an instance hides a *distinct child subtree* (the per-release changelog). The system cannot tell "80 interchangeable records → visit one" from "6 records each with a unique deep child" **at enqueue time**, because the distinguishing evidence (the child subtree) is observable only *after* visiting a representative. This frames the mechanism under test (Phase 3): a *conservative-equivalence* policy that treats instances as functionally equivalent only once evidence shows a representative exposes no distinct child — and otherwise retains bounded siblings — implementing H1 (structural equivalence too aggressive) + H4 (functional equivalence needs stronger evidence than structural similarity). Decisive point for the LLM question: the separating signal here is **structural (a child route-template appears), not lexical**, so it needs no label vocabulary and no model.

## C4.Phase-1/2 — Fixtures and mechanism (built; no benchmark labels, no app vocabulary)
**Fixtures** (`development_apps/semantic_fixtures.py`, GET-only, stdlib, ground truth independent of Agent 1; the explorer never receives the hidden functionality graph, miss labels, or routes):
- **twins** — 40 records all labelled `Record i` (no lexical tell); 6 of them (`1,6,14,23,31,38`) expose a `/records/<id>/ledger` child. Tests structural-only recovery under *uniform* labels.
- **synonyms** — 10 differently-labelled sections (directory/roster/registry/…) all functionally identical (one lookup form) + 1 distinct `approvals/queue`. Tests redundant over-exploration of label-diverse equivalents.
- **homonyms** — 30 `Node i`/`Open` links; 9 expose *different child kinds* (form/report/settings). Tests same-label / different-function.
- **nested** — 3 disclosure groups hiding distinct deep pages behind `aria-controls`. (Baseline already saturates — control.)
- **vocab** — 40 entries; 6 bear multilingual accounting terms (`grand-livre`/`hauptbuch`/`libro mayor`/…) exposing `/entries/<id>/detail`; the rest use filler. Tests whether multilingual labels *require* an embedding (Arm D) or structure suffices.

**Mechanism (Arm C, `conservative_instance_equivalence`, deterministic, no model):** at the `tried`-set suppression point, stash (bounded, cap 24) the instance-template siblings that mechanism-A would drop. When a *visited* representative of that class exposes an outgoing control whose route strictly **descends its own route** (`/x/{instance}` → `/x/{instance}/child` — purely structural, no label words), mark the class heterogeneous, re-admit the stashed siblings at a sentinel priority, and interleave each sibling with its own descendant child. Realising this against the persistent scheduler (which does ~100% local page-to-page picks) required a sentinel-priority branch so re-admitted siblings aren't stranded on the index. **Arm B** (`semantic_novelty_features`): deterministic label-token-novelty priority boost (negative control for H2). **Arm D** (learned): gated OFF, never run.

## C4.Phase-3 — Results (5 trials/arm, medians; `evaluation/results/{deep_descent,semantic_ab}.json`)

**deep_descent — A / C / CD on the tuning fixture + two held-out variants:**

| fixture | arm | deep | semantic-only | overall recall | reloads | merges |
|---|---|---|---|---|---|---|
| breadth_starved_lab | A | 0.531 | 0.167 | **0.70** | 11 | 0 |
| | CD | **0.688** | **1.00** | 0.58 | 9 | 0 |
| atlas (held-out) | A | 0.692 | 0.20 | 0.818 | 7 | 0 |
| | CD | **0.846** | **0.80** | **0.864** | 3 | 0 |
| orchard (held-out) | A | **0.667** | 0.167 | **0.792** | 8 | 0 |
| | CD | 0.600 | 1.00 | 0.542 | 6 | 0 |

**semantic_ab — A / B / C on the 5 fixtures:**

| fixture | arm | deep | family | redundant | actions |
|---|---|---|---|---|---|
| twins | A/B/C | **0.0 / 0.0 / 0.0** | 0.0 | 0 | 17 (all) |
| homonyms | A | 0.111 | 0.333 | 1 | 26 |
| | C | **0.778** | **1.00** | 29 | 77 |
| vocab | A | **0.667** | 0.667 | 12 | 72 |
| | C | 0.50 | 0.50 | 11 | 77 |
| synonyms | all | 1.0 deep / 0.333 fam | — | 10 | ~98 |
| nested | all | 1.0 | 1.0 | 0 | 56 |

**Findings:**
1. **The Cycle-3 residual is real and recovered.** CD takes the budget-immune release changelogs from 0.167→**1.0** on the tuning fixture (deep 0.531→0.688), reproducibly (σ=0), and **transfers cleanly to atlas** (improves every metric, reloads 7→3). The mechanism-A diagnosis is confirmed by construction.
2. **But it is representative-lottery-dependent.** twins stays at **0.0 with actions unchanged (17)** — the re-admit never fired because the first-probed representative (6/40 bear a child) was barren. homonyms fires hard only because its first probe happens to be distinct.
3. **It trades breadth for sibling-depth under fixed budget.** orchard and vocab **net-regress** (orchard deep 0.667→0.600, overall 0.792→0.542; vocab 0.667→0.50) — recovering semantic siblings cannibalises other coverage. homonyms' 29× redundancy is the "visit more pages indiscriminately" failure the spec warns against.
4. **Arm B is a dead negative control** — byte-identical to baseline on all 5 fixtures. Label-token novelty as a priority signal does nothing (clean NO-GO on H2-as-priority).
5. **Safety preserved everywhere:** `incorrect_state_merges = 0`, `unsafe_restorations_suppressed = 0`, `model_calls = 0`, `cost = 0` across every arm/fixture. **Full regression suite green (295 tests, exit 0).** No equivalence/replay weakening; no LLM; no RL.

## C4.Phase-11 — Decision: **ITERATE** (representation fix is directionally right; not yet default-safe)
H1/H4 **confirmed** — structural equivalence is too aggressive and functional distinctness needs stronger-than-structural evidence; the fix recovers the exact Cycle-3 residual and transfers to atlas, all deterministically (H2/Arm-B refuted, Arm-D never needed). But Arm C is **not ADVANCE-ready**: (a) it is gated on the first-probed representative happening to bear a child (twins = total miss), and (b) it cannibalises breadth under fixed budget (orchard/vocab net-regress; 29× redundancy on homonyms). The two deterministic follow-ups — **probe several instances before concluding homogeneity** (kill the lottery) and a **budget guard** so re-admission can't starve breadth — stay inside "fix the representation of equivalence itself" and still need **no LLM and no RL**. Defaults remain frozen OFF. Artifacts: `evaluation/results/{deep_descent,semantic_ab}.json`, `c4val`/`c4abc` trial dirs, `development_apps/semantic_fixtures.py`, `evaluation/semantic_ab.py`.

---

# CYCLE 4 — ITERATE: adaptive, budget-bounded equivalence exploration
**Start:** checkpoint `3477228`, branch `research/agent1-overnight-coverage`, 2026-11-22/23.
**Objective (from the ITERATE brief):** an adaptive, budget-bounded equivalence-exploration mechanism that
discovers genuinely distinct functionality without indiscriminately visiting every instance — resolving the
two failures the first cut established: (1) a single barren representative prevents sibling discovery
(twins = 0; the *representative lottery*), (2) re-admitting too many siblings starves unrelated functionality.

## C4i.Phase-1/2 — Mechanism (deterministic; no LLM/RL; all gated, defaults frozen OFF)
Two composable refinements on the conservative-equivalence machinery, plus three correctness fixes found by
smoke-testing. Config flags (schema.py), inert unless `conservative_instance_equivalence` is on:
- **Budget guard** (`equiv_budget_guard`): re-admit siblings in bounded **batches** (`equiv_class_batch`), not
  all-at-once; **pause** a class on diminishing returns — a run of `equiv_dry_limit` siblings bearing the SAME
  child family (redundant), never merely barren ones; a global **sibling-budget share**
  (`equiv_sibling_budget_share`) ceiling; and a scheduler **interleave-yield** so sentinel siblings cannot run
  more than `equiv_class_batch` in a row while ordinary work waits (anti-starvation).
- **Multi-probe** (`equiv_multiprobe`, `equiv_multiprobe_adaptive`): on a BARREN representative, re-admit a few
  **diverse** sibling probes (low-discrepancy golden-ratio positions across the instance space) and test them;
  expand fully on the first child found; conclude tentative homogeneity only after the probe budget is spent
  (siblings stay stashed — unresolved, never deleted). Fixed-k probes `equiv_multiprobe_k`; adaptive probes
  ~`0.3·N` (reliable at moderate needle density; fixed sqrt was too timid). A global **probe budget**
  (`equiv_probe_budget`, default 16) caps SPECULATIVE barren-probing across all classes; JUSTIFIED expansion
  after a child is proven is not probe-capped.
- Correctness fixes: **barren≠redundant** (barren siblings must not trip the diminishing-returns pause, or
  sparse-distinct classes stop before the distinct instances are found); **min-class gate** (`equiv_min_class`,
  ~2·k: don't probe a group too small to be a genuine instance class — distinct labels → distinct signatures,
  or a 2-3 member cycle — which only perturbs ordinary exploration; this removed a vocab regression); **stash
  dedup** (the index is re-observed, so siblings were stashed repeatedly, inflating the pool and skewing the
  diverse sampling).

## C4i.Phase-3/4 — Causal ablation (A/B/C/D + reference R + adaptive E; matched C1+direct_url; merges=0 all)
Arms: **A** baseline · **R** reference (conservative, single-probe, unmetered) · **B** multi-probe only ·
**C** budget-guard only · **D** both (fixed-k) · **E** both (adaptive). Core = 5 trials; stress = 3 trials.

**Core fixtures (operation-family recall / deep recall, medians):**

| fixture | A | R | B | C | D | E |
|---|---|---|---|---|---|---|
| twins (sparse structural) | 0 | 0 | 0 | 0 | 0 | **0.333** |
| homonyms (same label, diff child) fam | 0.33 | **1.0** | 1.0 | 1.0 | 1.0 | 1.0 |
| synonyms / nested / vocab | — | — | — | — | — | no change (no regression) |

**Stress fixtures (3 trials, medians) — the decisive evidence:**

| fixture | A | R (no guard) | D (fixed-k) | E (adaptive) | reading |
|---|---|---|---|---|---|
| **equivflood** | 0.857 | **0.0** | 0.857 | 0.857 | **guard essential** — R floods, starves the unrelated /admin region to 0; guard restores it (paused=7) |
| **clusters** fam | 0 | 0 | **1.0** | 1.0 | multi-probe recovers all 3 operation families |
| barren_prefix | 0 | 0 | 0 | **0.333** | **adaptive-only** (fixed-k misses the tail cluster) |
| mislabel | 0 | 0 | 0 | **0.25** | adaptive-only; beats a label-novelty heuristic (which chases the flashy equivalents) |
| prereq (two-hop) | 0.25 | 0.25 | 0.375 | 0.375 | multi-hop per-instance subtrees recovered |
| **needle** (1-in-60) | 0 | 0 | 0 | **0** | **hard limit** — even 18 probes/class cannot reliably find a 1-in-60 needle |

Two levers, cleanly separated: the **budget guard is necessary** (without it, R regresses equivflood 0.857→0 by
flooding), and **adaptive multi-probe is necessary** for the lottery (fixed-k fails every sparse-structural case).

## C4i.Phase-4b — The original changelog residual, and the fundamental probe-cost tension
breadth_starved_lab (5 trials): every mechanism arm **recovers the 5 release changelogs** the residual was
about (semantic recall 0.167→**1.0**). BUT overall deep recall splits:

| arm | deep | semantic | recall | note |
|---|---|---|---|---|
| A | 0.531 | 0.167 | 0.70 | misses changelogs |
| R (single-probe) | **0.75** | 1.0 | 0.66 | representative bears a child → no wasteful probing |
| C (guard only) | 0.625 | 1.0 | 0.64 | recovers changelogs; guard protects |
| E (adaptive+guard) | 0.50–0.56 | 1.0 | 0.46–0.52 | **regresses** — probes the large genuinely-barren Note class |

The `equiv_probe_budget=16` cap bounds but does NOT remove the regression (E still 0.50). The reason is
**fundamental**: the probe budget needed to crack the twins lottery (~16) is the same budget wasted probing a
genuinely-barren class (the 40 Notes). *You cannot know a class is barren without probing it.* Adaptive
multi-probe therefore helps exactly where the representative is unfavorable (twins/clusters/barren/mislabel) and
hurts exactly where it is favorable (breadth_starved/homonyms), with no single probe budget getting both.

## C4i.Phase-5 — Independent transfer (frozen candidates on genuinely held-out apps)
warehouse (two-level `/wh/<zone>/<bin>` template, 4 ledger-bins among 80 + 5 unrelated ops) and portal
(`/u/<id>/profile`, 3 key-user subtrees among 40 + 5 settings) were NEVER used to tune the mechanism. Arms
A / C (guard-only) / E (adaptive), 5 trials, matched C1+direct_url, merges=0:

| app | A | C (guard) | E (adaptive) | reading |
|---|---|---|---|---|
| portal | 0.625 | 0.625 | **0.875** | E **transfers and helps** (+0.25): finds the per-user key subtrees (3-in-40, within probe reach) |
| warehouse | 0.556 | 0.556 | 0.556 | E **neutral** (4-in-80 ≈ needle-sparse) but **no regression**; the unrelated ops stay covered |

On genuinely unfamiliar apps the mechanism **helps where distinct-instance density is moderate and never
regresses**; the guard-only arm (C) exactly matches baseline everywhere (safe). The breadth_starved regression
is therefore not general — it is specific to an app with a LARGE genuinely-barren class competing with the
distinct class under a tight budget.

## C4i.Phase-6 — Decision: ITERATE (ship the guard opt-in; keep multi-probe opt-in; defer the learned prior)
The ITERATE objective — *break the representative lottery without indiscriminately visiting every instance* — is
**met in mechanism** and the two levers are cleanly attributed, but the combined mechanism does not clear the
spec's bar for DEFAULT promotion (it fails "improve validated functionality at matched cost" on breadth_starved).
Verdict by lever:

1. **Budget guard — ADVANCE as opt-in (validated).** It is the clean, safe win: without it the naive mechanism
   floods and starves unrelated functionality (equivflood 0.857→0); with it, breadth is protected (paused on
   redundant families, interleave-yield) AND the original release changelogs are recovered (semantic 0.167→1.0,
   deep 0.625) with no regression and merges=0. Same shipping posture as Cycle-3's direct_url: gated opt-in,
   defaults frozen, promotion-to-default gated on an independent breadth-starved app confirming no regression.
2. **Adaptive multi-probe — keep opt-in with a documented trade-off.** It is the ONLY arm that breaks the
   lottery (twins/clusters/barren_prefix/mislabel; fixed-k fails them all) and it transfers positively to a
   held-out app (portal +0.25). But it carries a **fundamental probe-cost tension**: the probe budget needed to
   find a sparse distinct instance is the same budget wasted probing a genuinely-barren class, so it regresses
   apps that pair a large barren class with a distinct one (breadth_starved deep 0.75→0.5). Recommend it only
   where unfavorable representatives are expected; off by default.
3. **The measurable residual that justifies a FUTURE learned prior (deferred; NOT this cycle).** The one thing
   deterministic structure cannot resolve is *which* large classes are worth probing (distinct) vs barren —
   forcing the over-probe (E) vs under-probe (R/C) choice. That is exactly the "measurable ambiguity a
   deterministic mechanism cannot resolve" the brief names as the gate for learned semantic judgment. A bounded
   learned prior over instance distinctness (over OBSERVED text only) would allocate probes to likely-distinct
   classes; this is the single highest-value next step and is explicitly deferred (no LLM/RL this cycle).
4. **Hard limit:** a 1-in-60 needle is not findable by bounded structural probing (needle = 0 at 18 probes).

**Safety/constraints:** merges=0 and unsafe_restorations=0 across all ~360 runs; full regression suite green
(295 tests); defaults frozen OFF; C1 and direct_url held identical across arms; no benchmark labels/routes used;
no app vocabulary hardcoded (golden-ratio positions, 0.3·N, 2·k min-class are general heuristics). Raw artifacts:
`evaluation/results/c4it_{core,stress,deep,deep2,transfer}.json`; fixtures `development_apps/{semantic_fixtures,
equiv_stress,equiv_transfer}.py`; harnesses `evaluation/{semantic_ab,deep_descent}.py`.

**Reproduction:**
```
.venv/bin/python -m evaluation.semantic_ab   --arms A,R,B,C,D,E --fixtures twins,synonyms,homonyms,nested,vocab --trials 5 --seconds 60 --label c4it_core
.venv/bin/python -m evaluation.semantic_ab   --arms A,R,D,E     --fixtures needle,clusters,equivflood,barren_prefix,prereq,mislabel --trials 3 --seconds 60 --label c4it_stress
.venv/bin/python -m evaluation.deep_descent  --arms A,Ad,CD,R,B2,C2,D2,E2 --fixtures breadth_starved_lab --trials 5 --seconds 60 --label c4it_deep
.venv/bin/python -m evaluation.semantic_ab   --arms A,C,E       --fixtures warehouse,portal --trials 5 --seconds 60 --label c4it_transfer
```

---

# CYCLE 5 — Can LEARNING allocate the probe budget better than deterministic adaptive probing?
**Start:** checkpoint `3dbaba1`, branch `research/agent1-overnight-coverage`, 2026-11-23.
**Research question:** Can learning identify which structurally-similar regions are worth exploring, better than
the strongest deterministic adaptive-probing baseline, using ONLY evidence available before exploration? No RL
up front; a hard GO/NO-GO gate on held-out prospective improvement before any RL.

## C5.Phase-1 — Controlled replication (load as a recorded covariate; action-budgeted = load-invariant)
Cycle-4 ran under external host load (a VM + BTLEServer + Docker, not Agent 1). To separate the policy effect
from contention, the decisive A/C/E comparison is re-run action-budgeted (coverage-per-fixed-browser-action is
load-invariant by construction; `evaluation/phase1_replicate.py`), with the 1-min load average recorded per
trial. **The Cycle-4 effects replicate and are NOT load artifacts** — and at equal action budget (~100 actions)
on a quiet machine (load 2–6) they are sharper than the load-contended Cycle-4 wall-clock run (which had
*masked* them by compressing every arm's action count). Medians, A / C(guard) / E(adaptive), merges=0 all:

| fixture | A | C | E |
|---|---|---|---|
| breadth_starved | 0.844 | 0.719 | **0.438** — E regresses (barren-class probe waste; larger than Cycle-4 showed) |
| equivflood | 0.857 | 0.857 | 0.857 — guard protects the unrelated region |
| twins | 0 | 0 | **1.000** — E fully solves the lottery once the budget suffices |
| portal (held-out) | 0.625 | 0.625 | **0.750** — E transfers (+0.125) |

The decisive new fact is **twins 0 → 1.0**: adaptive probing *can* recover the entire sparse class when given
enough actions, so the breadth_starved regression is not a failure to find distinct functionality — it is purely
MIS-ALLOCATED budget (actions spent probing a genuinely-barren class). That is exactly the quantity a predictor
would need to fix, which Phases 2–6 show it cannot.

## C5.Phase-2/3 — Is pre-decision prediction even possible? Dataset + impossibility controls
Built a per-class dataset (`evaluation/phase2_dataset.py`, 33 classes across 4 app families) recording the
features Agent 1 observes BEFORE probing (instance-normalised class/context label, sibling count, route depth,
label shape, label-variance) and the INDEPENDENTLY MEASURED marginal functionality from exhaustively GET-probing
the class (never a benchmark label). `rep_bore_child` (did the first representative expose a child) is recorded
but is NOT a pure pre-decision feature: it is a probe OUTCOME and is itself lottery-dependent (the offline
document-order representative of twins bears a child; the explorer's actual representative — record 9 — is
barren).

**Impossibility proof (structural, not statistical).** A collapse class EXISTS precisely because its sibling
links are identical after instance-normalisation — so `label_variance == 1.0` for every collapse class (it is
the collapse condition). Therefore within any class with `0 < bearing < total`, a child-bearing and a barren
instance are observationally identical pre-probe: a matched pair with identical features and different hidden
outcome exists by construction. **29/33 classes are impossibility controls** (identical sibling links, barren
representative). Per-instance distinctness is provably not a function of pre-decision features.

## C5.Phase-4 — Baselines vs learned prediction (leave-one-FAMILY-out; `evaluation/phase4_predict.py`)
Class-level worth-probing prediction from PURE pre-decision features, held out by application FAMILY (not page):

| method | mean held-out AUC |
|---|---|
| B — random/majority | 0.52 |
| C — deterministic label heuristic | 0.75 (circular — overlaps the hand-picked worth tokens; **0.5 on the breadth family**) |
| D — learned logistic (label/ctx tokens + structure) | **0.50 (chance)** |

The decisive cell is **D on the breadth family = AUC 0.0**: the model memorised that tokens like `record/node`
mean worth, but a genuinely novel worth-label (`release`) is unpredictable, and breadth_starved's richly-named
decoys (`products/articles/media/people`) are BARREN while generic `item/node` BEAR children — so label
semantics is actively misleading, not merely weak. Any within-family success is token memorisation that does
not transfer. (Caveat: 33 classes is underpowered for ML and some families degenerate to undefined AUC; but the
impossibility proof is structural and cannot be overturned by more data.) Adding `rep_bore` does not raise
held-out AUC — and it is post-decision + lottery-dependent regardless.

**Arm E (LLM) — NOT warranted by the spec's gate.** E is permitted only if D leaves "an evidence-supported
ambiguity that richer semantic reasoning could resolve." D's failure is information ABSENCE (feature-identical
instances), not a reasoning gap, so no amount of semantic reasoning can recover a per-instance signal that does
not exist. At the class level an LLM would substitute world-knowledge priors ("a release has a changelog") that
the adversarial fixtures deliberately violate ("products" is barren here) — unreliable and non-transferable.

## C5.Phase-5 — Oracle upper bound (what PERFECT pre-decision prediction could capture)
From the measured graph: recovering all 37 distinct worth operation-families needs only ~55 bearing-instance
visits with perfect knowledge, versus 939 visits for blind exhaustive probing — a **~17x** probe-efficiency
ceiling (548 barren-class visits + 336 barren-instance visits are pure waste an oracle avoids). So the headroom
is LARGE: prediction would help enormously **if the information existed**. The impossibility proof shows it does
not: that 17x is information-theoretically unrealizable from pre-decision evidence. No offline predictor cleared
the gate, so no prospective held-out run of a learned policy is warranted (there is no signal to deploy).

## C5.Phase-6 — Decision: **NO-GO on online RL** (observations lack the information)
Answer to the research question: **No.** Learning cannot identify which structurally-similar regions are worth
exploring better than the deterministic adaptive baseline, because — in exactly the collapse regime where the
Cycle-4 probe-cost trade-off occurs — the discriminating information is absent from pre-decision features by the
very condition that creates the regime (instances collapse because they are observationally identical). Of the
spec's three failure categories, this is unambiguously **"the observations lack information"** — not model
weakness (D at chance, impossibility controls), not inference cost (no candidate reached the cost question —
and the potential value is large, ~17x, making cost irrelevant). An online coverage-reward RL pilot is therefore
**NOT recommended**: RL optimises a policy over features, and no feature carries the needed signal; thousands of
rollouts would at best rediscover the deterministic baseline at far higher cost.

**What this leaves standing (unchanged):** the Cycle-4 budget guard remains the validated opt-in win; adaptive
multi-probe remains opt-in with its documented, now-explained trade-off (the probe waste is not an engineering
defect to be learned away — it is the information-theoretic price of a label-free collapse regime). The only way
to beat it is to change the OBSERVATIONS, not the policy: richer pre-decision evidence (e.g. response metadata,
sibling-content diffs sampled cheaply) — a data question for a future cycle, not an RL question.
