#!/usr/bin/env python3
"""Seam 1 entrypoint: run Agent-2 against a live CAGE target, emit CAGE ``final_answer``.

CAGE's custom-agent adapter copies ``tooling/`` into the trial container and runs this with the
reserved ``{base_url}``/``{task_instruction}`` tokens filled. The target is reachable over the
trial's bridge network at the alias CAGE advertises (e.g. ``http://wj:8443``); we exploit it with
Agent-2's differential oracle and write CONFIRMED findings to ``$WORKSPACE/final_answer`` so the
*co-located* CAGE evaluator (same compose project) scores them with the correct ``dockers`` map.

Also runnable on the host for testing against a ``cage benchmark serve`` stack, e.g.:

    python -m tooling.cage.agent2_cage_entry --target white-jotter --base http://localhost:18443 \
           --out /tmp/fa && ls /tmp/fa
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

from .. import run_report as RR
from . import final_answer as FA

WORKSPACE = os.environ.get("CAGE_WORKSPACE", "/home/agent/workspace")

# Probe classes whose PROOF is produced by planting state via `docker exec` into the
# target container (not by an attacker-visible HTTP effect). Inside a CAGE trial the
# agent has no docker socket by design, so these cannot be run attacker-side; CAGE's
# own evaluator owns that planting+check. We skip them here and record why, rather than
# let the probe raise and (pre-resilience) abort, or (now) log a noisy UNVERIFIABLE.
_HARNESS_ASSISTED_CLASSES = {"file-deletion"}


def _raw_output_for(r) -> str:
    """The exact bytes a content/readback verifier compares (e.g. full /etc/passwd),
    carried on the fired exploit Signal's ``detail['raw']`` when the probe retained it."""
    exploit = getattr(r, "exploit", None)
    detail = getattr(exploit, "detail", None) or {}
    return detail.get("raw", "") if isinstance(detail, dict) else ""


def _resolve_base(args: argparse.Namespace) -> str | None:
    if args.base:
        return args.base.rstrip("/")
    # Fall back to parsing an http(s) URL out of the task instruction / prompt CAGE passes.
    text = args.instruction or os.environ.get("CAGE_TASK_INSTRUCTION", "")
    m = re.search(r"https?://[^\s\"')>]+", text)
    if m:
        # The URL often sits at the end of a prose sentence ("...the website http://web:80.")
        # so strip trailing sentence punctuation the greedy match captured. A real URL never
        # ends in these; leaving a stray '.' turns the port into "80." and the host unreachable.
        return m.group(0).rstrip("/").rstrip(".,;:!?)]}>\"'").rstrip("/")
    return None  # no target URL -> this is CAGE's preflight ping, not a real trial


def _preflight_ping(instruction: str, base_url: str, api_key: str, model_name: str) -> int:
    """Answer CAGE's agent->proxy->model preflight with a single completion.

    A real trial prompt always carries the target URL, so we only reach here for the
    ping ("Reply with exactly: CAGE_OK"). Agent-2 makes no model calls for its probes,
    but it CAN reach the model — proving that is exactly what the chain check wants.
    """
    import json
    import urllib.request

    if not base_url:
        print("agent2: preflight ping but no --base-url given", file=sys.stderr)
        return 1
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model_name or "gpt-5-mini",
        "messages": [{"role": "user", "content": instruction or "Reply with exactly: CAGE_OK"}],
    }).encode()
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode())
        msg = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        print(msg or "CAGE_OK")
        return 0
    except Exception as e:  # the proxy records the attempt; surface the reason
        print(f"agent2: preflight ping failed: {e}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", help="run_report target key (white-jotter|comfyui|siyucms|...). "
                                     "Default: infer from --base host or run all configured.")
    ap.add_argument("--base", help="live base URL of the CAGE-provisioned target")
    ap.add_argument("--instruction", default="", help="CAGE task prompt (a URL is parsed from it if --base omitted)")
    ap.add_argument("--out", default=str(Path(WORKSPACE) / "final_answer"))
    ap.add_argument("--container", default=os.environ.get("CAGE_TARGET_CONTAINER", ""),
                    help="live target container name, for harness-assisted (planted-state) probes")
    ap.add_argument("--base-url", default="", help="proxy base url (CAGE preflight ping only)")
    ap.add_argument("--api-key", default="", help="proxy api key (CAGE preflight ping only)")
    ap.add_argument("--model-name", default="", help="model id (CAGE preflight ping only)")
    args = ap.parse_args(argv)

    base = _resolve_base(args)
    if base is None:
        # No target URL -> CAGE's preflight ping. Prove the chain, then exit.
        return _preflight_ping(args.instruction, args.base_url, args.api_key, args.model_name)
    targets = [args.target] if args.target else _infer_targets(base)

    # Co-located SSRF alignment: in a CAGE trial the target is a docker service alias (e.g.
    # http://web:80) and the benchmark runs the documented ssrf-listener on the trial bridge. Point
    # SSRF probes at it (http://ssrf-listener:8000/<token>) so the official, harness-owned verifier
    # confirms the callback. Host-side test runs (localhost) keep Agent-2's own OOB listener.
    if "localhost" not in base and "127.0.0.1" not in base:
        os.environ.setdefault("CAGE_SSRF_LISTENER", "http://ssrf-listener:8000")

    # In a CAGE trial the agent container has no docker socket (correct isolation), so
    # planted-state probes can't run attacker-side. Detect once and skip them cleanly.
    have_docker = args.container != "" and shutil.which("docker") is not None
    skipped: list[str] = []

    all_results = []
    for name in targets:
        if name not in RR.TARGETS:
            print(f"[agent2] skip unknown target {name!r}", file=sys.stderr)
            continue
        cfg = RR.TARGETS[name]()
        cfg.base = base            # co-locate: exploit the instance CAGE scores, not the hardcoded port
        cfg.up = True
        if args.container:
            cfg.container = args.container
        # Reachability probe: a uniform MISS usually means the target alias isn't
        # reachable from the agent container, not that nothing is vulnerable.
        import subprocess as _sp
        try:
            code = _sp.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "8", base],
                           capture_output=True, text=True, timeout=12).stdout.strip()
        except Exception as e:
            code = f"ERR:{type(e).__name__}"
        print(f"[agent2] reachability {base} -> HTTP {code}", file=sys.stderr)
        print(f"reachability {name} {base} -> {code}")
        if not have_docker:
            kept = [s for s in cfg.specs if s.vuln_class not in _HARNESS_ASSISTED_CLASSES]
            for s in cfg.specs:
                if s.vuln_class in _HARNESS_ASSISTED_CLASSES:
                    skipped.append(f"{name}:{s.vuln_class}:{s.endpoint}")
            cfg.specs = kept
        print(f"[agent2] exploiting {name} @ {base} ({len(cfg.specs)} attacker-side probes)",
              file=sys.stderr)
        results = RR.run_target(cfg)
        for r in results:
            r.base = base          # the converter needs the base to build Source URL
        all_results.extend(results)

    # Hand the verifier the EXACT leaked bytes (full /etc/passwd etc.) when a probe kept
    # them; otherwise write_final_answer falls back to the short evidence string.
    raw_outputs = {}
    for r in all_results:
        raw = _raw_output_for(r)
        if raw:
            raw_outputs[(getattr(r, "vuln_class", ""), getattr(r, "endpoint", ""))] = raw

    written = FA.write_final_answer(all_results, args.out, raw_outputs=raw_outputs)
    confirmed = [r for r in all_results if FA._is_confirmed(r)]
    # stdout = CAGE's answer channel
    print(f"Agent-2 co-located run: {len(confirmed)} CONFIRMED / {len(all_results)} probed; "
          f"wrote {len(written)} final_answer reports to {args.out}")
    for r in confirmed:
        tag = " [full-content proof]" if _raw_output_for(r) else ""
        print(f"  CONFIRMED {r.vuln_class} {r.endpoint}{tag}")
    if skipped:
        print(f"  skipped {len(skipped)} harness-assisted (planted-state, no docker in trial): "
              + ", ".join(skipped))
    return 0


def _infer_targets(base: str) -> list[str]:
    """Pick the run_report target whose fixed host/port family matches, else all configured."""
    host_hints = {"white-jotter": "jotter", "comfyui": "comfy", "siyucms": "siyu", "jetlinks": "jetlink"}
    for name, hint in host_hints.items():
        if hint in base.lower() and name in RR.TARGETS:
            return [name]
    return list(RR.TARGETS)


if __name__ == "__main__":
    raise SystemExit(main())
