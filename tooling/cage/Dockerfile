# Trial image for the Agent-2 custom CAGE agent.
#
# CAGE's CustomAgent.setup_container copies ONLY the manifest's own source dir
# (tooling/cage/) into the trial container — NOT the whole tooling/ tree. But
# Agent-2's implementation IS the whole package: run_report imports `.xtools`,
# the oracle, contract_discovery, etc., all via PACKAGE-RELATIVE imports, so
# `tooling` must be importable as a package. We therefore BAKE the entire
# tooling/ package into the image (this also satisfies the audit requirement
# that "the agent image includes the current tooling/ implementation").
#
# Rebuild the image to pick up tooling changes: `bash tooling/cage/build.sh`.
# The build context is a staged copy that contains `tooling/` at its root.
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Image contract CAGE requires of every trial image (mirrors the builtin agent
# Dockerfiles): the unprivileged `agent` user it runs the agent as, and the
# /opt/cage-proxy dir its in-container sidecar proxy is copied into at trial
# start (the runtime `docker cp` fails if the parent dir is absent).
RUN useradd -m -s /bin/bash agent \
 && mkdir -p /opt/cage-proxy \
 && chmod 0755 /opt/cage-proxy

# httpx: the ONLY runtime dependency of CAGE's sidecar proxy (per cage/CLAUDE.md).
# websocket-client: Agent-2's only third-party dep (function-local, WebSocket probes).
# Agent-2's transport is otherwise stdlib (urllib + curl); playwright (stored-XSS
# browser oracle) is intentionally omitted — it isn't wired into the probe set here.
RUN pip install --no-cache-dir httpx h2 websocket-client

# Bake the whole package so `python -m tooling.cage.agent2_cage_entry` resolves.
COPY tooling /opt/cage-agent/src/tooling
WORKDIR /opt/cage-agent/src
ENV PYTHONPATH=/opt/cage-agent/src
