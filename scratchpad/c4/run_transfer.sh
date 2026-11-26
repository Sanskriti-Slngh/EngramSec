#!/bin/bash
# Cycle-4 ITERATE Phase-5 independent transfer. Runs ONLY after the candidate (E = multiprobe-adaptive +
# budget-guard) is frozen on development data. warehouse/portal were never used to tune the mechanism and
# differ structurally (two-level instance template; instance-not-leaf). A vs E, matched C1+direct_url.
set -u
cd /Users/sanskritisingh/EngramSec
LOG=scratchpad/c4/transfer.log
: > "$LOG"
echo "[$(date +%H:%M:%S)] START transfer" | tee -a "$LOG"
.venv/bin/python -u -m evaluation.semantic_ab --arms A,C,E \
    --fixtures warehouse,portal \
    --trials 5 --seconds 60 --label c4it_transfer 2>&1 | tee -a "$LOG"
echo "[$(date +%H:%M:%S)] transfer COMPLETE" | tee -a "$LOG"
