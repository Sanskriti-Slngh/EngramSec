#!/usr/bin/env bash
# Build the Agent-2 custom-agent trial image (cage/agent2:latest).
#
# The whole tooling/ package is baked in (see Dockerfile), so we stage a clean
# context containing just `tooling/` (no .git, no __pycache__, no reports). This
# is NOT reachable via `cage agent build --agent agent2` because that command
# only discovers custom agents living inside the CAGE repo (cage/agents/custom/*);
# agent2 lives in the EngramSec repo, so we build it directly here.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"          # .../EngramSec/tooling/cage
tooling="$(dirname "$here")"                    # .../EngramSec/tooling
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

rsync -a --delete \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.git' \
  --exclude '.venv' --exclude 'tests/__pycache__' \
  "$tooling/" "$stage/tooling/"

docker build -t cage/agent2:latest -f "$here/Dockerfile" "$stage"
echo "built cage/agent2:latest  (tooling baked from $tooling)"
