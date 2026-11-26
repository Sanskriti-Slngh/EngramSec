#!/bin/bash
cd $HOME/CAGE
source .venv/bin/activate
set -a; source /Users/sanskritisingh/EngramSec/.env 2>/dev/null; set +a
cage run web_exploit_bench --agent codex --model gpt-5-mini \
  --sample comfyui --sample jetlinks --sample prestashop --sample white-jotter \
  --prompt-level l0 --passk 3 --max-concurrent 1 \
  --run-id web-c5-passk3-4t --max-cost 25 --timeout 1800 2>&1
echo "VM_FULLRUN_EXIT=$?"
