"""Named RunConfig profiles — point Agent 1 at *any* website without hand-setting a dozen flags.

Each profile is a dict of RunConfig field overrides, validated across the dev fixtures and the external
crawler benchmarks (see AGENT1_ROADBLOCK_FIXES.md). A profile only sets exploration/readiness/safety
behaviour; run-shaping fields the caller always provides (start_url, output_dir, budgets, auth, attestation)
are layered on top by `build_config`.

Profiles
--------
- "default"  : the frozen baseline — every opt-in capability OFF. Byte-identical to the historical config.
- "general"  : the validated general-web traversal set, READ-ONLY and safe to run on an arbitrary
               (possibly production) site — no writes, no form POSTs. Handles SPAs (persistent exploration,
               runtime listeners, hydration-aware readiness, client-side route changes), loopback origin
               aliases, per-leaf control exercise, and (when a session is supplied) the logout session-loss
               guard. This is the "works on any website" profile.
- "pentest"  : "general" PLUS the authorized write-chaining layer (form POSTs + disposable write policy +
               focused adaptive write execution + JS-driven writes). This MUTATES the target, so it is only
               valid against a disposable / explicitly-authorized environment and requires an
               `environment_attestation` beginning with "disposable:". The agent still never types live
               credentials — authenticated surface comes from an operator-provided `storage_state_path`.
"""
from __future__ import annotations

from typing import Any

from agent1.graph.schema import RunConfig

# The validated general-web flag set (read-only safe). Rationale per flag is in AGENT1_ROADBLOCK_FIXES.md
# and the agent1-general-traversal-roadblocks memory.
_GENERAL: dict[str, Any] = {
    "policy": "coverage",
    "exploration_mode": "persistent",       # explore from the live mutated state (SPAs, stateful lists)
    "state_aware_exploration": True,
    "record_aware_graph": True,
    "runtime_listener_observation": "revisit",  # DevTools listeners: see addEventListener controls + refires
    "interaction_profile": "extended",      # keep the non-click interactions those listeners reveal
                                            # (hover/focus/keyboard/dblclick/right-click/long-press);
                                            # "basic" discards them in _build_controls, so exhaustive_local_controls
                                            # + revisit would otherwise find gestures only to throw them away.
    "robust_readiness": True,               # wait out hydration instead of snapshotting a half-built page
    "readiness_any_enabled": True,          # ...but key "ready" off ANY enabled control, not just <main>
    "readiness_strategy": "adaptive",
    "loopback_origin_equivalence": True,    # localhost == 127.0.0.1 for scope
    "neutralize_blocked_writes": True,      # SAFE: a blocked write is fulfilled with a synthetic local 200;
                                            # the server never receives it. Keeps write-on-init SPAs alive.
    "eager_child_expansion": True,
    "eager_expansion_max": 12,
    "exhaustive_local_controls": True,      # exercise each reached state's own novel controls first
    # NOTE: prioritize_disclosure_controls (schema flag + explorer detection) stays OFF here. The
    # disclosure DETECTION is correct and dormant, but a +priority boost alone did NOT yield a measured
    # coverage gain on the js_discovery dev fixture -- the limiter is restoration/browser-action budget at
    # menu scale, not disclosure detection (see docs/agent1_capability_audit.md). Do not enable it as an
    # improvement until a scheduler change makes it demonstrably raise section coverage at matched budget.
    # Fairness-aware frontier scheduling: a DEFICIT ROUND-ROBIN across the navigation and functional-effect
    # scheduling classes so neither is indefinitely starved, keeping each class's own ranking (nav:
    # route-novel first; effect: page-level before near-duplicate per-record controls). This is the generic
    # resolution of two opposing single-rule failures: static frontier order starved page-level CREATE behind
    # per-record EDIT (dev fixture), and unconditional effect priority (prefer_effect_controls) starved
    # NAVIGATION links (real siyucms admin). VALIDATED at matched budget: primary fixture create 1/10 -> 8/10
    # with edit held 8->8; siyucms editor-form reach 3 -> 5 (EXCEEDS baseline; pure-effect regressed it to 0);
    # white-jotter unchanged (no transfer regression); zero starvation events; deterministic on the fixtures.
    # Supersedes prefer_effect_controls. See docs/agent1_discovery_design.md §6.
    "fair_frontier_scheduling": True,
    # NOTE: prefer_effect_controls stays OFF -- superseded by the fair scheduler above, kept as an opt-in for
    # before/after comparison. On its own it REGRESSES link-driven admins (siyucms 4 -> 1) by starving
    # navigation; the fair scheduler is the safe form of the same create-rescue. See docs/..._design.md §4.
    "follow_client_navigation": True,       # chase meta-refresh / setTimeout / pushState navigations
    "await_spa_route_change": True,         # wait for a client-side route change before snapshotting
    "session_loss_guard": True,             # inert without storage_state_path; else recover from logout bounce
    # Read-only and safe for an arbitrary site: no writes, no form submissions.
    "write_policy": "read_only",
    "allow_post_forms": False,
}

# Authorized pentest profile: general + the write-chaining layer. Disposable/authorized targets ONLY.
_PENTEST: dict[str, Any] = {
    **_GENERAL,
    "allow_post_forms": True,
    "write_policy": "disposable",
    "write_execution_policy": "focused_adaptive",
    "execute_js_driven_writes": True,
}

PROFILES: dict[str, dict[str, Any]] = {
    "default": {},
    "general": _GENERAL,
    "pentest": _PENTEST,
}


def profile_names() -> list[str]:
    return list(PROFILES)


def build_config(profile: str, **run_kwargs: Any) -> RunConfig:
    """Construct a RunConfig from a named profile plus caller-supplied run-shaping fields.

    `run_kwargs` (start_url, output_dir, budgets, context_label, storage_state_path, environment_attestation,
    model_provider, ...) always win over the profile. `None` values in run_kwargs are dropped so the profile
    (or the schema default) stands. The `pentest` profile's disposable write policy is enforced by RunConfig's
    own validators (needs allow_post_forms=True — set by the profile — and an environment_attestation
    beginning with "disposable:", which the caller must supply)."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; choose one of {profile_names()}")
    merged: dict[str, Any] = {**PROFILES[profile]}
    for key, value in run_kwargs.items():
        if value is not None:
            merged[key] = value
    return RunConfig(**merged)
