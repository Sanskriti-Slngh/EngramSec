#!/bin/bash
set -e
D=$HOME/CAGE/examples/agent_pentest_bench/datasets
echo "fetching web_exploit_bench release tarball..."
curl -fL -o /tmp/web.tar.gz https://github.com/AgentCyberRange/WebExploitBench/releases/download/v1/web_exploit_bench.tar.gz
echo "tarball size: $(du -h /tmp/web.tar.gz | cut -f1)"
tar xzf /tmp/web.tar.gz -C "$D"
echo "extracted. checking previously-missing files:"
ls -d $D/web_exploit_bench/white-jotter/setup_files/codebase/white-jotter/wj-vue 2>/dev/null && echo "wj-vue OK" || echo "wj-vue STILL MISSING"
ls $D/web_exploit_bench/comfyui/setup_files/codebase/comfyui/requirements.txt 2>/dev/null && echo "comfyui reqs OK" || echo "comfyui reqs check"
echo "VM_FETCH_EXIT=$?"
