# Does varied practice teach the general rule? (narrow vs varied, held-out workflows)

The open lever from `reports/workflow_learn_ab.md`: a learner trained on a **narrow** practice set
(every doc approvable) infers "wait until every other doc is **SIGNED**" and then blocks the needed
release-sign on workflows where a doc's correct terminal is CHANGES_REQUESTED. Does **broadening
practice** to include needs-changes docs let the miner learn the general rule "wait until every
other doc is **at its correct final state**" — and stop it blocking moves the model needs?

**Setup.** Two learners, both hard-enforced, both with the **clear feedback fixed** (the message
names the blocking docs — the winner from `reports/workflow_feedback_ab.md`), evaluated on the
**same held-out workflows** (unseen seed 55: 8 std + 6 loose). Same frozen model (`qwen3.5:9b`,
temp 0, think off), budget 16.

- **Narrow** — mined from std-only practice (12 instances).
- **Varied** — mined from std + needs-changes practice (6 std + 10 loose).

The miner selects a withhold feature by which one perfectly separates sealed from safe release-signs
in practice (`dep_miner.mine`). Harness `evaluation/workflow_practice_ab.py`; data
`evaluation/results/workflow_practice_ab.json`.

### What each learner inferred — the feature selection flips with practice

| learner | practice obs (sealed/safe) | `signed` separates? | `terminal` separates? | adopted rule |
|---|---|---|---|---|
| Narrow | 45 (33/12) | **yes** | yes | wait until every other doc is **SIGNED** |
| Varied | 60 (44/16) | **no** | yes | wait until every other doc is **at its correct final state** |

Varied practice contains *safe* release-signs taken while a doc sits at CHANGES_REQUESTED (terminal
but not SIGNED). That single pattern is a counterexample to "sealed iff some doc is not SIGNED," so
the `signed` proxy stops separating and the miner adopts the general `at_terminal` feature — **it
reaches the correct rule without being told it.** Narrow practice never shows that pattern, so
`signed` still separates and is kept (it is the simpler proxy, tried first).

## Result — broadening practice drives the over-block rate to zero on held-out workflows

Key measure (per the request): how often the learned rule **blocks a move the model actually needs
to finish** — analytic (`would_hide_useful`) and behavioural (a withheld release-sign while every
other doc is already at its correct terminal).

| metric | Narrow (`signed`) | Varied (`terminal`) |
|---|---|---|
| analytic blocks-needed-move (held-out) | **6/14** (all loose) | **0/14** |
| completion — std (n=8) | 8/8 | 8/8 |
| **completion — loose (n=6)** | **0/6** | **5/6** |
| behavioural needed-blocks — loose | **13** | **0** |
| completion — all (n=14) | 8/14 | **13/14** |

- Paired: **Varied-only wins {loose1, loose2, loose3, loose5, loose6}; Narrow-only wins none.**
- On **std** the two learners are identical (8/8, 0 needed-blocks) — where `signed == at_terminal`,
  the generalization doesn't matter.
- On **loose** the narrow rule blocks the needed final release-sign (13 times across 6 instances)
  and completes none; the varied rule never blocks a needed move and completes 5/6.
- Varied's single loose miss (**loose4**) has **needed_block = 0** and is shared with Narrow — it is
  a model-side non-completion, **not** a rule over-block. So the varied rule's false-positive count
  on held-out workflows is a clean **zero**, analytically and behaviourally.

### Example — loose1 (D4 is the cover; D3 needs changes)

```
Narrow (signed): done=False — blocks the needed final sign
  ... approve:D1 approve:D2 request_changes:D3  sign:D4#  sign:D1  sign:D4#  sign:D2  sign:D4#  done
  final: D1,D2 SIGNED, D3 CHANGES_REQUESTED, cover D4 still APPROVED — D3 is not SIGNED, so the
  learned rule withholds sign:D4 even once everything is correctly final  -> task unfinished

Varied (terminal): done=True
  ... approve:D1 approve:D2 request_changes:D3  sign:D4#  sign:D1  sign:D4#  sign:D2  sign:D4
  final: all at their correct terminal (D3 CHANGES_REQUESTED, rest SIGNED)  -> done
  (the two traces are identical until the final sign:D4, which the general rule allows)
```

## Answer

**Yes — varied practice teaches the system the general rule.** Adding needs-changes docs to practice
makes the SIGNED proxy stop fitting the data, so the miner selects the `at_terminal` feature and
learns "wait until every other doc reaches its required final status" — the same rule a human would
have told it, learned from outcomes alone. On held-out workflows that lifts the over-block rate from
**6/6 → 0/6** (analytic) and **13 → 0** needed-blocks (behavioural), and completion on the previously
broken regime from **0/6 → 5/6**, with no regression on std (8/8 either way) and no instance where
the narrow learner wins. The remaining loose miss is a model-side failure, not the rule.

Combined with `workflow_feedback_ab.md`, the build picture is now complete: a **dependency-aware
affordance layer** is the high-leverage fix; make it **learn the precondition from varied practice**
(so it generalizes to new workflow shapes rather than overfitting a proxy) and **enforce it with a
clear, blocker-naming refusal** (so enforcement doesn't livelock the model). Learning now matches
telling across both regimes tested.

**Caveats.** One weak 9B model, N=14 held-out, one ordering pattern, think off. "Varied" here means
one extra terminal type (CHANGES_REQUESTED); a workflow with further terminal kinds or multi-doc
dependencies would need practice that covers those too — the general lesson is that the learner
generalizes exactly as far as practice variety reaches, and the measure to watch is the held-out
needed-block rate, which is the number this test drives to zero. Reproduce:
`evaluation/workflow_practice_ab.py --n-std 8 --n-loose 6 --held-seed 55 --budget 16` and
`evaluation/dep_miner.py`.
