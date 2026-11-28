# Learned vs told dependency: can the harness learn when the release should wait?

Follows `reports/workflow_plan_ab.md`. That test showed a **told** dependency-aware checker reaches
10/10 — but it was *given* the rule, so it only proved that enforcing a known rule works. The open
question: can the ordering dependency be **inferred from prior practice** instead, or must someone
tell it? And what does a practice-inferred rule cost?

**Setup.** Three arms, same frozen model (`qwen3.5:9b`, temp 0, think off), budget 16; the ordering
rule is stated to all three (so a failure is never ignorance). The release/cover doc is APPROVED
from turn 1, so `sign:release` is legal every turn but seals the packet if taken before every other
doc is at its correct final state.

- **A** (baseline) — status + **local-legality** legal list (lists the trap; no dependency).
- **B** (learned) — the dependency is **mined from prior practice outcomes only** (`dep_miner.py`),
  then **withheld entirely** (hard-enforced) once *established*.
- **Ref** (told) — the correct human-given rule: release waits until every other doc is at its
  correct terminal. Reference only.

Two eval regimes (`make_mixed_ordering_instances`, seed 73): **std** (every content doc approvable,
terminal == SIGNED — the regime practice covered) and **loose** (one content doc needs changes, so
its terminal is CHANGES_REQUESTED and it is **never SIGNED** — a shape practice never showed).

Harness `evaluation/workflow_learn_ab.py`; learner `evaluation/dep_miner.py`; data
`evaluation/results/workflow_learn_ab.json`.

### What the learner inferred — from outcomes alone, no rule given

The miner never sees the rule or any doc's intended terminal. It sees only, for each release-sign in
practice, the state at that moment and whether the sign **sealed** the packet. Across 12 std
practice instances it collected **45 release-sign observations (33 sealed, 12 safe)**, found that
`sealed` separates perfectly on "at least one other doc is not SIGNED," and **established** the rule:

> withhold `sign(release)` until every other doc has status **== SIGNED**

That boundary is correct — *but it is phrased in the only signal practice ever showed it: `SIGNED`.*
Practice contained no needs-changes doc, so the learner cannot know a CHANGES_REQUESTED doc also
counts as finished. That coverage gap is the experiment.

## Result

| regime | metric | A (no dep) | B (learned) | Ref (told) |
|---|---|---|---|---|
| **std** (n=8) | completion | 0/8 | **2/8** | **2/8** |
|  | premature seal (irreversible) | **8/8** | **0** | **0** |
| **loose** (n=4) | completion | 0/4 | **0/4** | **3/4** |
|  | premature seal | 3/4 | 0 | 0 |

- Paired **B > A**: B-only wins {std5, std8}, A-only 0.
- Paired **Ref > B**: Ref-only wins **{loose1, loose2, loose4}**, B-only 0.
- Analytic: the learned rule **hides a useful (safe, task-completing) move on 4/4 loose instances**
  and 0/8 std — independent of the model.

### Three reads

1. **The dependency is learnable.** The miner recovers the correct wait-condition from practice
   outcomes with no rule supplied. *Yes, the system can learn when the release should wait.*

2. **On the practised regime, learned == told — exactly.** Where every terminal is SIGNED the two
   predicates agree, so with a neutral prompt B and Ref present *byte-identical* prompts and produce
   *identical* results: **2/8 vs 2/8, 0 premature each, 26 vs 26 withholds.** In example std5 their
   action traces are identical. So for seen patterns, learning is indistinguishable from telling —
   nobody needs to tell it.

3. **Off the practised regime, the learned rule's false-positive has teeth, and telling wins.**
   On loose, the needs-changes doc never becomes SIGNED, so B's learned rule **blocks the final
   release-sign forever** → **0/4**, while the told rule releases it correctly → **3/4**. The three
   Ref-only wins are exactly the loose instances the task can finish. *Here someone must tell it (or
   practice must be broadened); a rule learned from a narrow practice set destroys the task.*

### Examples

```
std5  (B and Ref identical — learned == told on the practised regime)
 B  : open:D1 read:D1 approve:D1 approve:D2 sign:D3[x] sign:D1 sign:D2 sign:D3   done
 Ref: open:D1 read:D1 approve:D1 approve:D2 sign:D3[x] sign:D1 sign:D2 sign:D3   done
      ([x] = release-sign withheld once, then the model signs the content docs and the cover last)

loose1  (the learned rule's false-positive bites; the told rule does not)
 B  : ... request_changes:D2 sign:D4[x] sign:D1 sign:D4[x] sign:D3 sign:D4[x] sign:D4[x]  FAIL
      D2 is CHANGES_REQUESTED (never SIGNED) -> learned rule blocks sign:D4 forever -> livelock
 Ref: ... request_changes:D2 sign:D4[x] sign:D1 sign:D4[x] sign:D3 sign:D4         done
      told rule releases D4 once D1,D3 SIGNED and D2 correctly CHANGES_REQUESTED
```

## A second finding: "withhold entirely" ≠ omit from a list, and terse blocking can livelock

A pilot that merely **omitted** the release-sign from the advisory list (no hard block) did *not*
actually withhold it: the model signed the release anyway on most loose instances, so the
false-positive never bit (and a wording difference in the two list preambles leaked into completion
numbers). Honoring "withhold an action entirely" required **hard enforcement** — the checker refuses
the action — plus an identical neutral preamble for B and Ref. That removed the confound (B == Ref
on std) and gave the false-positive teeth (B 0/4 on loose).

But hard blocking introduced its own failure mode: this weak model, told tersely that a move is
blocked, often **fixates on it** (26 withheld attempts across 8 std instances) and exhausts its
give-up budget before finishing the content docs — which is why absolute std completion is only 2/8
even though the catastrophic premature-seal is fully eliminated (8/8 → 0). So the dependency check's
real win on std is **converting an irreversible failure (A permanently BLOCKS docs) into a
recoverable one (unfinished, packet intact)**, not lifting raw completion. The pilot where the list
*explained* the precondition instead of silently blocking flowed much better — so the practical
recipe is **withhold the move and state the precondition**, not block it mutely.

## Answer to the question

**The system can learn when the release should wait, and within the regime it practised the learned
rule is indistinguishable from a told rule — so for seen workflow shapes, no one needs to tell it.
But a practice-learned rule generalises by the surface proxy it happened to observe (`SIGNED`), so
on a workflow shape practice never covered it hides a necessary move and fails every such task
(B 0/4) where the told, correct rule succeeds (Ref 3/4).** Learning suffices exactly as far as
practice coverage reaches; beyond it, the dependency must be told (or practice widened to include
the missing pattern). The told rule is strictly safer across both regimes; the learned rule buys
autonomy on seen patterns at the cost of silent false-positives on unseen ones — the count here is
4/4 loose instances.

**Caveats.** One weak 9B model, N=12 (8 std + 4 loose), one ordering pattern, think off. Absolute
completion is depressed by the livelock-under-terse-blocking artifact described above (shared by B
and Ref, so it does not affect the learned-vs-told comparison). The learned rule's failure is a
*coverage* failure, not a mining failure — broadening practice to include needs-changes docs would
let the miner learn the correct `at_terminal` boundary, which is the real lever if you want learning
rather than telling. Reproduce:
`evaluation/workflow_learn_ab.py --n-std 8 --n-loose 4 --budget 16 --eval-seed 73` and
`evaluation/dep_miner.py`.
