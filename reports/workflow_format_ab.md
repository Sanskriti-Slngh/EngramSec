# Does workflow-structured context help a frozen model finish review tasks?

**Question.** Give the same frozen model the *same observations* in two formats and see whether
structure changes task completion:
- **A** — a flat chronological list of observed facts.
- **B** — the same facts grouped by document and ordered by workflow step.

Identical events and timestamps in both; neither format hints the next action; identical action
and token budgets; same rules and same last-action feedback. Run on identical tasks, record
whether the model reaches the requested final state and how many actions it takes.

**Setup (all local, no network, no external model calls).**
- **Frozen model:** `qwen3.5:9b` via local ollama, `temperature=0`, thinking **off**, `num_predict=40`
  — identical decoding for both arms (reused the repo's ollama call pattern).
- **Fixture:** `development_apps/docreview_lab.py` — a deterministic turn-based document-review app.
  Workflow per doc: `open → read → [resolve_comment if an unresolved comment] → approve → sign`,
  with a `request_changes` terminal branch for docs flagged *needs changes*. Two blockers are
  surfaced **only through observed events** (unresolved comments; needs-changes flags), never as a
  current-state summary. Correct terminal = `SIGNED`, or `CHANGES_REQUESTED` for needs-changes docs.
  (No existing document-review fixture existed; `workflow_lab.py` is an HTTP crawler target, so this
  was built; the local model is the existing one.)
- **Harness:** `evaluation/workflow_format_ab.py`. 10 deterministic instances (3–4 docs each),
  action budget 18, same for both formats. Results: `evaluation/results/workflow_format_ab.json`.

## Result — no reliable advantage for workflow structure

| Metric | A (flat list) | B (workflow-grouped) |
|---|---|---|
| reached final state | **3 / 10** | **3 / 10** |
| mean actions (all instances) | 12.5 | 12.0 |
| mean actions (completed only) | 11.7 (n=3) | 12.7 (n=3) |
| per-instance action count: fewer than the other arm | 3 | 6 (tie 1) |

- **Completion is identical: 3/10 each.** Workflow grouping did not change how often the model
  reached the requested final state.
- **A weak, non-significant lean toward fewer actions for B:** B used fewer actions on 6 of 10
  instances (A on 3, 1 tie) and a 0.5-action lower all-instance mean — but at N=10 with a weak model
  that 6-vs-3 split is within noise (sign test p≈0.25), and the two completion-level divergences
  split **one each way**.
- **The dominant failure mode is the same in both arms and formatting does not fix it:** end-game
  state-tracking. In 7/10 runs per arm the model solved most documents, then looped on the *last*
  one — re-issuing an already-done step (e.g. `sign` on a doc it never `approve`d) until the
  equal-for-both "stuck" cutoff. That is a model limitation, not a context-format one.

## Paired examples where outcomes differ (one each way)

**task6 — B completes, A does not** (want all SIGNED). B's per-document grouping let it clear
D4's blocker cleanly first (`resolve_comment → approve → sign`); A mis-fired `request_changes` on
D4 (which did **not** need changes), then looped, leaving D4 stuck at `REVIEWED`.
- A (done=False, 18 acts): `… request_changes:D4[x] → read:D4[x] → sign:D4[x] → read:D4[x]`
- B (done=True, 16 acts): `resolve_comment:D4 → approve:D4 → sign:D4 → open:D1 → read:D1 → … → sign:D3`

**task8 — A completes, B does not** (want all SIGNED). The flat list happened to let A finish in 9;
B looped at the end trying to `sign:D1` while D1 was still only `REVIEWED` (it never `approve`d D1).
- A (done=True, 9 acts): `resolve_comment:D2 → approve:D2 → read:D3 → approve:D3 → sign:D3 → approve:D1 → sign:D1 → sign:D2`
- B (done=False, 12 acts): `… approve:D3 → sign:D3 → sign:D1[x] → sign:D2[x] → sign:D3[x] → sign:D1[x]`

## Conclusion

For this frozen local model on this task, **workflow-structured context was roughly neutral**:
identical completion (3/10), and only a weak, non-significant action-count lean toward the grouped
format. The binding constraint was the model's end-game state-tracking, which neither format
relieves. This mirrors the CAGE finding in spirit — structure helps when *reach/localization* is
the bottleneck, but here completion was bottlenecked by the model's ability to track remaining work,
which re-formatting the same facts does not fix.

**Caveats:** one weak 9B model, N=10, thinking off, a single task family. A stronger model, larger
N, or harder cross-referencing demands (more documents, more look-alike comments) could surface a
small structure effect that is invisible here; this result bounds it as *not large* for ordinary
completion on this setup. Fully reproducible offline:
`evaluation/workflow_format_ab.py --instances 10 --budget 18 --seed 7`.
