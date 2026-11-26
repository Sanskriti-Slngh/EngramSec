"""Seam 1: Agent-2 as a co-located CAGE agent.

This package is the glue that lets Agent-2 run *inside* a CAGE trial, against the exact
target instance CAGE will score — so CAGE's effect-based verifiers (which `docker exec` into
the live container the evaluator sees) read the state Agent-2's exploit actually produced.

Pieces:
  * final_answer.py        -- VerdictResult -> CAGE ``final_answer/NNN/vulnerability.json`` (host-testable)
  * agent2_cage_entry.py   -- the in-container entrypoint CAGE's custom agent runs
  * agent.yml              -- the manifest (``agents[].kind: custom``) that wires it in
  * Dockerfile             -- the trial image (tooling/ + deps); built via ``cage agent build``
"""
