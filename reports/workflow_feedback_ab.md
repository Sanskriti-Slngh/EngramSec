# Does explaining the blocker fix the low completion? (terse vs explained withhold)

Resolves the open caveat from `reports/workflow_learn_ab.md`: under hard enforcement, completion was
low (Ref 2/8 on std) because the model fixated on the withheld release-sign and burned its budget
(a livelock). That run couldn't tell whether the cause was the *dependency* or the *feedback*. This
isolates it: the dependency is held **correct and fixed** (the told rule, `at_terminal`,
hard-enforced) and the **only** thing that changes between arms is the message returned when the
release-sign is withheld.

- **T** (terse)   — `"Release unavailable."`
- **E** (explain) — `"Release is waiting on <docs not yet final> to reach its required final status."`
  (names the blocking doc(s); gives no verb, so it is not a next-action hint)

Same frozen model (`qwen3.5:9b`, temp 0, think off), budget 16, same fresh tasks (seed 73: 8 std +
4 loose), same dependency-aware legal list in both arms (the release-sign is omitted from the list
either way — the model still reaches for it). Harness `evaluation/workflow_feedback_ab.py`; data
`evaluation/results/workflow_feedback_ab.json`.

## Result — explaining helps, but most of the low completion was feedback *legibility*, not the block

| metric | T (terse) | E (explain) |
|---|---|---|
| completion — std (n=8) | 7/8 | **8/8** |
| completion — loose (n=4) | 3/4 | **4/4** |
| **completion — all (n=12)** | **10/12** | **12/12** |
| repeated blocked attempts (total) | 16 | **13** |
| livelocks (gave up on the blocked move) | 1 | **0** |

- Paired: **E-only wins {std3, loose3}; T-only wins none.** E strictly dominates — it won the two
  hardest instances and lost nothing.
- Naming the blocker cut repeated blocked attempts (16 → 13) and removed the one livelock.

### The mechanism (example std3)

```
T (terse "Release unavailable."): done=False — fixates on the cover, never signs the content
  ...approve:D2 approve:D1 approve:D3  sign:D4#  sign:D4#  note:D4~  sign:D4#   (livelock)
  final: D1,D2,D3 all APPROVED-but-unsigned, cover D4 APPROVED  -> task unfinished

E ("...waiting on D1, D2, D3..."): done=True — the named docs redirect it
  ...approve:D2 approve:D1 approve:D3  sign:D4#  sign:D1 sign:D2  sign:D4#  sign:D3  sign:D4
  final: all SIGNED
  (# = release-sign withheld)
```
Terse "unavailable" leaves the model guessing, so it keeps hammering the cover; naming D1/D2/D3
points it at what to finish first, and it does.

### But the bigger jump was just making the rejection legible (cross-run, suggestive)

The prior run's Ref arm used a vaguer withhold message — `"WITHHELD (the release sign is blocked
until its ordering precondition holds)"` — and scored **2/8** on std with **26** blocked attempts.
Everything else (dependency, model, budget, seed, legal list) was identical to this run. Swapping to
a blunt **`"REJECTED. Release unavailable."`** (arm T here) lifted std to **7/8** and cut blocked
attempts to 11. So the three messages form a ladder:

| withhold message | std completion | blocked attempts (std) |
|---|---|---|
| `WITHHELD (… ordering precondition holds)` (prior run) | 2/8 | 26 |
| `REJECTED. Release unavailable.` (T) | 7/8 | 11 |
| `REJECTED. Release is waiting on D1, D2, D3 …` (E) | 8/8 | 10 |

Most of the recovery came from making the rejection **unambiguous** (the word "REJECTED" + "the move
is unavailable"), which stopped the fixation; **naming the specific blocker** added the final
increment and removed the last livelock. (The first row is from a different harness run, so treat it
as suggestive, not a controlled arm.)

## Answer

**Yes — explaining the blocker fixes the low completion, and the prior low number was a feedback
artifact, not a dependency problem.** With the correct dependency fixed, legible rejection alone
recovers most of it (2/8 → 7/8 on std) and naming the blocking documents takes it to the ceiling
(**12/12 overall, 0 livelocks**), strictly dominating the terse message on the two hardest tasks. So
the practical recipe for a hard-enforced dependency checker is: **refuse the move clearly and name
what it is waiting on** — not block it mutely. This confirms the build recommendation and removes the
livelock caveat from `workflow_learn_ab.md`: the dependency check was sound; the terse blocking was
the problem.

**Caveats.** One weak 9B model, N=12, small absolute margin between T and E (2 instances) though
strictly in E's favour with a clear mechanism and corroborating drops in blocked attempts/livelocks.
The ladder's first rung is cross-run. The explanation names docs but no verb, so it is not a
next-action hint; a richer hint ("do X next") would likely help more but changes what is being
tested. Reproduce: `evaluation/workflow_feedback_ab.py --n-std 8 --n-loose 4 --budget 16 --seed 73`.
