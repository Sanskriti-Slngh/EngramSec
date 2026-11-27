# Where the model gets stuck: state-tracking vs rule-application (no reruns)

Follows `reports/workflow_format_ab.md`. Instead of re-running whole workflows with new formatting,
this isolates the **saved stuck decision points** (the end-game loops) and tests one intervention at
a time, at a single decision. Same frozen model (`qwen3.5:9b`, temp 0, think off); each stuck point
is reconstructed by deterministically replaying the saved trace to that step, so the model sees the
exact context it originally saw.

Three versions of each stuck decision, asked for the single next action:
- **V1** — original context (replay). Should reproduce the rejected action.
- **V2** — same context **+ explicit current status** drawn from what it already observed
  (e.g. `Current status — D1: REVIEWED; D2: SIGNED; ...`). No next-action hint.
- **V3** — same context **+ status + env-computed legal actions** per document
  (e.g. `Legal actions now — D1: approve; D2: (final); ...`). The affordance set only; still no
  ordering or which-doc hint.

Harness: `evaluation/workflow_status_probe.py`; data: `evaluation/results/workflow_status_probe.json`.

## Result — it is mostly rule-application, not state-tracking

| Intervention at the stuck decision | fixes (action accepted) |
|---|---|
| V1 original (replay) | 0 / 53 (all reproduce the rejected action) |
| **V2 + explicit current status** | **16 / 53 (30%)** → state-tracking failures |
| V2 still stuck with explicit status | **37 / 53 (70%)** → rule-application failures |
| **V3 + status + legal actions** (of the 37 still-stuck) | **36 / 37 fixed** |
| V3 still wrong even when handed the legal actions | **1 / 37** |

- **A current-status reminder fixes only ~30%.** For those, the model simply didn't know the state;
  told it, it acts correctly. A plain state tracker would recover this slice.
- **The majority (70%) stay wrong even when told the exact state** — this is the loop the pilot hit.
  Told `D1: REVIEWED`, the model still issues `sign:D1` (skipping `approve`) or `read:D1`
  (backward): it cannot derive the legal next move from state + the written rules.
- **Handing it the env-computed legal actions fixes 36 of those 37.** Given `D1: approve` (or the
  legal set), the model picks a legal, progressing action. Only 1/53 stays wrong with the legal set
  in hand — a negligible deep-reasoning residual.

### Examples

State-tracking (fixed by status alone):
```
task5/A  D1:CHANGES_REQUESTED D2:OPENED D3:UNOPENED   V1=open:D2[rej] -> V2=read:D2[ok]
task5/B  D1:REVIEWED D2:REVIEWED D3:UNOPENED          V1=resolve_comment:D1[rej] -> V2=request_changes:D1[ok]
```
Rule-application (status not enough; legal-action set fixes it):
```
task1/A  D1:REVIEWED D2:APPROVED D3:APPROVED
         V1=read:D1[rej] -> V2=sign:D1 (still signs a REVIEWED doc) -> V3(+legal)=sign:D2[ok]
task1/B  D1:OPENED D2:SIGNED D3:SIGNED
         V1=approve:D1[rej] -> V2=approve:D1 (approve before read) -> V3(+legal)=read:D1[ok]
```

## Decision — what to build

Not a bare status display. The binding deficit is **deriving the legal next move from state + the
workflow rules**, which the model fails ~70% of the time even with perfect state knowledge, but
which a cheap, deterministic computation does perfectly. The high-leverage build is an **affordance
layer**: a state tracker that *also* computes and surfaces the legal next actions per document.

- State tracker alone: recovers ~30% of stuck decisions.
- State tracker **+ legal-action computation**: recovers ~98% (52/53).

The remaining 1/53 is a genuine reasoning miss that no amount of context formatting fixes — small
enough to ignore for this model/task. This also explains the earlier null result: re-formatting the
same facts (flat vs grouped) can't supply the one thing that moves the needle — the computed legal
move set — so neither format helped; computing affordances does.

**Caveats:** one weak 9B model, 53 points from 10 instances, think off. The legal-action line narrows
to roughly one option per document, so V3 does much of the model's work by design — that *is* the
finding (the model needs the legal set computed, then it can act). Reproduce offline:
`evaluation/workflow_status_probe.py` (reads the saved A/B traces).
