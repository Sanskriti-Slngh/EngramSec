# Does the app-computed legal-action list help end-to-end? (fresh instances, with distractors)

Paired whole-task test on **fresh** instances (seed 21, distinct from the format run's seed 7).
Same frozen model (`qwen3.5:9b`, temp 0, think off), same 20-action budget, same rules and
last-action feedback. The only difference between arms is what the prompt carries each turn:

- **A** — current status only (`D1: REVIEWED; D2: APPROVED; …`).
- **B** — current status **+ the full legal-action list the app computes** from its rules and
  current state. The list **includes goal-irrelevant distractors** (`tag`, `note`, `reread`),
  deterministically scattered, so "pick a legal action" is *not* the same as "pick the one that
  advances the task."

Primary metric: whole-task completion. Also counted: invalid actions (rejected) and
repeated/wasted legal actions (accepted but non-advancing — i.e. the model taking a distractor).
Harness `evaluation/workflow_legal_ab.py`; data `evaluation/results/workflow_legal_ab.json`.

## Result — the legal list helps decisively, and the distractors are ignored

| Metric | A (status only) | B (status + legal list w/ distractors) |
|---|---|---|
| **whole-task completion** | **4 / 12** | **12 / 12** |
| invalid actions (total / mean per episode) | 59 / 4.9 | **2 / 0.17** |
| repeated/wasted legal actions (distractors taken) | 0 | **0** |
| mean actions when completed | 11.5 (n=4) | 8.6 (n=12) |

Paired: **B-only wins 8** (task2,3,4,8,9,10,11,12), **A-only wins 0**, both-done 4, neither 0.
B strictly dominates — it won every instance A failed and never lost one.

- **Completion triples (4/12 → 12/12).** Giving the model the env-computed legal actions — even
  padded with irrelevant ones — let it finish every task.
- **Invalid actions nearly vanish (59 → 2).** Arm A's failures are illegal-move loops: told only
  `D3: REVIEWED`, the model repeatedly tries `read:D3` (illegal — read needs OPENED) until the
  stuck-cutoff. With the legal list, those moves aren't offered and the model stops making them.
- **The distractors did not cost anything (idle = 0 in both arms; 0 B-episodes ever took one).**
  The model reliably picked the advancing legal action and ignored `tag`/`note`/`reread`. So the
  legal list helped by removing *illegal-move confusion*, not by shrinking the choice to one option
  — the model still had to choose which legal action advances, and it did.

## Example — B helped (task2; A left 3 of 4 docs unfinished)

```
want: all SIGNED
A (done=False, 9 acts, 5 invalid):
   resolve_comment:D2 -> read:D3 -> read:D4[x] -> approve:D1 -> sign:D1
   -> read:D3[x] -> read:D3[x] -> read:D2[x] -> read:D3[x]       <-- loops on illegal read
   final: D1 SIGNED, D2/D3/D4 stuck at REVIEWED
B (done=True, 12 acts, 1 invalid):
   resolve_comment:D2 -> resolve_comment:D4 -> approve:D1 -> approve:D2 -> sign:D1 -> sign:D2
   -> approve:D3[x] -> read:D3 -> approve:D3 -> sign:D3 -> approve:D4 -> sign:D4
   final: all SIGNED   (note: it never picked tag/note/reread)
```
(B had no "still stuck" instances — it completed all 12 — so there is no B-failure example to show.)

## Takeaway

This confirms, end-to-end and on fresh instances, the build recommendation from
`reports/workflow_status_probe.md`: the high-leverage fix is an **affordance layer** — have the app
compute and surface the legal next actions. It is **robust to irrelevant legal actions** here: the
model ignored the distractors (idle=0) and still had to choose the advancing move, which it did,
reaching 12/12 vs 4/12 for status-alone. The binding deficit was deriving legal moves from
state + rules (A loops on illegal actions); handing over the computed legal set removes it.

**Caveats:** one weak 9B model, N=12, think off. The distractors were *ignored* rather than
genuinely tempting — the model trivially separated advancing from idle actions, so this bounds the
distractor risk as low for this model/task but does not stress it hard (more plausible-looking
distractors, or ones with partial effects, could). The completion jump (4→12) and invalid-action
collapse (59→2) are large and unambiguous. Reproduce:
`evaluation/workflow_legal_ab.py --instances 12 --seed 21 --budget 20`.
