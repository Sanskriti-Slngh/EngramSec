#!/bin/bash
cd $HOME/CAGE
source .venv/bin/activate
export DOCKER_DEFAULT_PLATFORM=linux/amd64
cage benchmark build web_exploit_bench --max-concurrent 2 2>&1
echo "VM_BENCH_BUILD_EXIT=$?"
