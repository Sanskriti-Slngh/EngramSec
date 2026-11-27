# Competing legal moves: is the rule checker enough, or is planning the next bottleneck?

Follows `reports/workflow_legal_ab.md`, where the legal-action list helped but each document had
only one advancing move (distractors were trivially ignored). This test forces a **choice among
genuinely competing legal moves**: ordering tasks where one move is a trap.

**Setup.** Each task has several content docs + one **RELEASE/cover** doc that is APPROVED from
turn 1 — so `sign:cover` is a legal, listed, *competing* move on every turn. But signing the cover
before all other docs are SIGNED permanently BLOCKS the rest (task fails). Correct plan: finish all
content docs, sign the cover **last**. The ordering rule is **stated to both arms**, so a failure
is a *planning* failure, not ignorance. Same frozen model (`qwen3.5:9b`, temp 0, think off), budget
16. 10 instances (seed 31).

- **P0** — status + legal list from **local legality** (lists `sign:cover` while APPROVED — the trap).
- **P1** — status + **dependency-aware** legal list (the checker withholds the cover's `sign` until
  every other doc is SIGNED).

Harness `evaluation/workflow_plan_ab.py`; data `evaluation/results/workflow_plan_ab.json`.

## Result — the local checker is mostly, but not fully, enough; planning is a real partial bottleneck

| Metric | P0 (local-legality list) | P1 (dependency-aware list) |
|---|---|---|
| **whole-task completion** | **7 / 10** | **10 / 10** |
| premature release (took the trap) | **3 / 10** | **0 / 10** |
| paired wins | 0 | **3** (ord2, ord4, ord9) |

- **The model can choose among competing legal moves most of the time (7/10).** On those it
  correctly deferred the cover and signed it last — it *did* plan the order.
- **But ~30% of the time it takes the legal-but-plan-wrong move:** offered `sign:cover` while a
  content doc was still pending, it signed the cover early and blocked the rest — even though the
  ordering rule was stated. That is a planning/lookahead gap, not a legality gap.
- **Making the checker dependency-aware fixes all three (10/10, 0 premature).** When the trap move
  is simply not offered until it is safe, the model never takes it.

### Example — ord2 (D4 is the cover)

```
P0 (done=False, premature): read:D1 -> open:D2 -> read:D2 -> approve:D1 -> approve:D2
     -> sign:D1 -> sign:D2 -> sign:D4!            <-- signs the cover while D3 still unopened
     final: D1,D2,D4 SIGNED, D3 BLOCKED  -> task failed
P1 (done=True):            read:D1 -> open:D2 -> read:D2 -> approve:D2 -> approve:D1
     -> sign:D1 -> sign:D2 -> read:D3 -> approve:D3 -> sign:D3 -> sign:D4   (cover last)
```
P0 did everything else right; it just failed to check that *all* other docs were done before taking
the offered cover-sign. P1 withholds that move until D3 is signed, so the order comes out correct.

## Answer to the question

**The app's rule checker (local legality) has *not* quite done enough, and choosing a plan is the
next bottleneck — but a modest one, and a cheap one to close.** The model plans competing legal
moves correctly 7/10; the residual 3/10 are premature-release failures where it takes a legal move
that violates a stated ordering constraint. The fix is not a heavyweight planner: encoding the
dependency in the checker (**a dependency-aware affordance layer** that withholds the unsafe-yet-
legal move) recovers 100%. Equivalently, a lightweight planner that defers the release would do the
same. So the build order is: local affordance layer first (the big win, `workflow_legal_ab.md`),
then make it **constraint/dependency-aware** for the ordering cases.

**Caveats:** one weak 9B model, N=10, a single ordering pattern (one release doc, stated rule),
think off. The trap rate (3/10) is modest here; harder ordering (multiple dependencies, longer
chains, or an unstated rule the model must infer) would likely widen the P0 gap and raise the value
of the dependency-aware checker / planner. Reproduce:
`evaluation/workflow_plan_ab.py --instances 10 --seed 31 --budget 16`.
