#!/bin/bash
cd $HOME/CAGE/examples/agent_pentest_bench/datasets/web_exploit_bench
docker build --platform linux/arm64 -t pentestbench-evaluator:latest _common/evaluator 2>&1
echo "EVAL_ARCH=$(docker image inspect pentestbench-evaluator:latest --format '{{.Architecture}}')"
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock --entrypoint sh pentestbench-evaluator:latest -c "docker ps -q >/dev/null 2>&1 && echo DOCKER_CLI_OK || echo DOCKER_CLI_FAIL" 2>&1 | tail -1
echo "EVAL_BUILD_DONE"
