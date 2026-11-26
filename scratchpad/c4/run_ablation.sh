#!/bin/bash
# Cycle-4 ITERATE full development ablation (Phases 3-4). Transfer (Phase 5) runs separately AFTER the
# candidate is frozen, so it is never tuned on. All arms share C1 + direct_url; the mechanism flags are the
# only difference. Deterministic in-proc fixtures with per-trial reset.
set -u
cd /Users/sanskritisingh/EngramSec
PY=.venv/bin/python
LOG=scratchpad/c4/ablation.log
: > "$LOG"
echo "[$(date +%H:%M:%S)] START dev ablation" | tee -a "$LOG"

# 1) Core development fixtures -- full A/B/C/D + reference (R) + adaptive (E), 5 trials.
$PY -m evaluation.semantic_ab --arms A,R,B,C,D,E \
    --fixtures twins,synonyms,homonyms,nested,vocab \
    --trials 5 --seconds 60 --label c4it_core 2>&1 | tee -a "$LOG"
echo "[$(date +%H:%M:%S)] core done" | tee -a "$LOG"

# 2) Stress fixtures -- baseline, reference, the two candidates (D fixed-k, E adaptive), 3 trials.
$PY -m evaluation.semantic_ab --arms A,R,D,E \
    --fixtures needle,clusters,equivflood,barren_prefix,prereq,mislabel \
    --trials 3 --seconds 60 --label c4it_stress 2>&1 | tee -a "$LOG"
echo "[$(date +%H:%M:%S)] stress done" | tee -a "$LOG"

# 3) Original changelog residual on breadth_starved -- confirm the Cycle-3/4 win is preserved and
#    the new metered arms do not regress it (matched C1+direct_url baseline Ad, reference R, new B2/C2/D2/E2).
$PY -m evaluation.deep_descent --arms A,Ad,CD,R,B2,C2,D2,E2 \
    --fixtures breadth_starved_lab --trials 5 --seconds 60 --label c4it_deep 2>&1 | tee -a "$LOG"
echo "[$(date +%H:%M:%S)] deep done; ALL COMPLETE" | tee -a "$LOG"
