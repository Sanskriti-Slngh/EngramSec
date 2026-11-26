#!/bin/bash
cd $HOME/CAGE
source .venv/bin/activate
set -a; source /Users/sanskritisingh/EngramSec/.env 2>/dev/null; set +a
cage agent build --agent codex --variant pentestenv 2>&1
echo "VM_AGENT_BUILD_EXIT=$?"
