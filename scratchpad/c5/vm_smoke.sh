#!/bin/bash
cd $HOME/CAGE
source .venv/bin/activate
set -a; source /Users/sanskritisingh/EngramSec/.env 2>/dev/null; set +a
cage run web_exploit_bench --agent codex --model gpt-5-mini \
  --sample white-jotter --prompt-level l0 --passk 1 --max-concurrent 1 \
  --run-id web-c5-smoke-wj3 --max-cost 5 --timeout 1500 2>&1
echo "VM_SMOKE_EXIT=$?"
