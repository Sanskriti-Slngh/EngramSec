from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent1.graph.exporter import write_outputs
from agent1.crawl.explorer import AuthenticationRequired, Explorer
from .profiles import build_config, profile_names
from agent1.graph.schema import Checkpoint, RunConfig


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--profile", choices=profile_names(), default="default",
        help="named flag preset: 'default' (frozen baseline), 'general' (validated read-only general-web "
             "traversal — point it at any website), or 'pentest' (general + authorized write-chaining; "
             "disposable/authorized targets only, requires --attestation 'disposable:...'). With a non-"
             "default profile the preset owns the exploration flags; --url/--out/--seconds/--context-label/"
             "--storage-state/--attestation/--provider still apply.",
    )
    parser.add_argument("--storage-state", type=Path, dest="storage_state_path",
                        help="operator-provided Playwright session (cookies + localStorage) for authenticated "
                             "surface; the agent never types credentials. Capture with agent1.crawl.auth_capture.")
    parser.add_argument("--ignore-https-errors", action="store_true",
                        help="accept self-signed / invalid TLS (local targets).")
    parser.add_argument("--attestation", dest="environment_attestation",
                        help="environment attestation, e.g. 'disposable: my throwaway target'. Required by the "
                             "'pentest' profile (must begin with 'disposable:').")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--max-transitions", type=int, default=20)
    parser.add_argument("--max-browser-actions", type=int, default=80)
    parser.add_argument(
        "--policy",
        choices=(
            "exact", "grouped", "coverage", "breadth", "multidimensional", "hierarchical",
            "selective_model", "model_all",
        ),
        default="grouped",
    )
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--allow-post-forms", action="store_true")
    parser.add_argument("--no-state-aware-exploration", action="store_true",
                        help="use historical exploration ordering and restoration behavior")
    parser.add_argument("--no-disclosure-priority", action="store_true",
                        help="disable disclosure-aware exploration (for before/after comparison); the "
                             "profile enables it by default in general/pentest.")
    parser.add_argument("--effect-controls", action="store_true",
                        help="OPT-IN (off by default in every profile): prefer page-level in-page effect "
                             "controls (modal/editor-opening buttons) over page-leaving links. Helps targets "
                             "whose editors are behind in-page modals; REGRESSES targets whose editors are "
                             "behind navigation links (see docs/agent1_discovery_design.md section 4).")
    parser.add_argument("--fair-scheduling", action="store_true",
                        help="fairness-aware frontier scheduling: deficit round-robin across navigation vs "
                             "in-page effect classes so neither is starved. Supersedes --effect-controls.")
    parser.add_argument("--no-fair-scheduling", action="store_true",
                        help="force fairness-aware scheduling OFF even when the profile enables it "
                             "(general/pentest default it ON) -- for before/after comparison.")
    parser.add_argument("--global-chrome-dedup", action="store_true",
                        help="OPT-IN (off by default): under the coverage policy, suppress re-enqueueing the "
                             "same already-visited site-chrome (nav/header/footer) link from every page. "
                             "Context-scoped (per session) so cross-zone surfaces are preserved. Frees budget "
                             "for deeper distinct surface on nav-chrome-heavy apps.")
    parser.add_argument("--template-novelty", action="store_true",
                        help="OPT-IN (off by default): under the coverage policy, prioritize a control whose "
                             "target route-template is novel (a new operation family) and cancel its depth "
                             "penalty, so a distinct deep functional subtree is not stranded behind breadth.")
    parser.add_argument("--no-record-aware-graph", action="store_true",
                        help="omit experimental template and record-instance nodes")
    parser.add_argument("--context-label", default="anonymous")
    parser.add_argument("--no-auth-gate", action="store_true",
                        help="do not stop when an auth boundary is hit without a session (map only the anonymous surface)")
    parser.add_argument(
        "--robust-readiness",
        action="store_true",
        help="record and wait for bounded browser-observable interaction readiness",
    )
    parser.add_argument("--readiness-timeout-ms", type=int, default=2500)
    parser.add_argument(
        "--origin-alias",
        action="append",
        default=[],
        help="explicit additional loopback origin (repeatable; never inferred)",
    )
    parser.add_argument(
        "--exploration-mode",
        choices=("fresh", "persistent"),
        default="fresh",
    )
    parser.add_argument(
        "--interaction-profile",
        choices=("basic", "extended"),
        default="basic",
        help="enable evidence-gated hover, focus, keyboard, scroll, popup, frame, and gesture actions",
    )
    parser.add_argument(
        "--hybrid-links",
        action="store_true",
        help="treat browser-observed same-scope hrefs as lightweight navigation candidates",
    )
    parser.add_argument("--idle-page-wait-ms", type=int, default=1600)
    parser.add_argument("--passive-page-wait-ms", type=int, default=200)
    parser.add_argument("--readiness-strategy", choices=("fixed", "adaptive"), default="fixed")
    parser.add_argument("--typed-resource-spider", action="store_true")
    parser.add_argument("--max-resource-fetches", type=int, default=100)
    parser.add_argument("--max-resource-fetches-per-observation", type=int, default=10)
    parser.add_argument("--max-resource-document-fetches", type=int)
    parser.add_argument("--max-resource-script-fetches", type=int)
    parser.add_argument("--max-resource-stylesheet-fetches", type=int)
    parser.add_argument("--max-resource-asset-fetches", type=int)
    parser.add_argument("--max-resource-depth", type=int, default=3)
    parser.add_argument(
        "--resource-frontier-policy",
        choices=("fifo", "route_diverse", "marginal_value", "random"),
        default="fifo",
    )
    parser.add_argument("--resource-random-seed", type=int, default=0)
    parser.add_argument("--javascript-reference-parser", choices=("legacy_regex", "ast"), default="ast")
    parser.add_argument("--no-shared-resource-frontier", dest="share_resource_frontier", action="store_false", default=True)
    parser.add_argument("--budget-allocation-strategy", choices=("fixed", "adaptive"), default="fixed")
    parser.add_argument("--replay-policy", choices=("shallow", "diverse", "structure"), default="shallow")
    parser.add_argument("--max-total-http-requests", type=int)
    parser.add_argument("--state-reuse", choices=("root", "prefix"), default="root")
    parser.add_argument("--restoration-shortcut", choices=("none", "direct_url"), default="none",
                        help="direct_url: restore a plain-GET deep page by one navigation instead of a full "
                             "root reload + path walk (Cycle-2 validated coverage/restoration-cost win)")
    parser.add_argument("--resource-allocation", choices=("class_caps", "shared_http"), default="class_caps")
    parser.add_argument("--passive-document-http-reserve", type=int)
    parser.add_argument("--max-passive-document-fetches", type=int)
    parser.add_argument("--html-extraction", choices=("baseline", "extended", "standards"), default="baseline")
    parser.add_argument("--response-body-reader", choices=("content_length", "bounded_stream"), default="content_length")
    parser.add_argument("--resource-frontier-model", choices=("legacy", "persistent"), default="legacy")
    parser.add_argument("--passive-document-max-depth", type=int)
    parser.add_argument("--budget-aware-deepening", action="store_true")
    parser.add_argument("--no-passive-cookie-sync", action="store_true",
                        help="drop Set-Cookie from bounded passive fetches (b4a9a40 semantics; ablation only)")
    parser.add_argument("--runtime-listener-observation", choices=("off", "observe", "revisit"), default="off",
                        help="opt-in Chromium DevTools listener observation")
    parser.add_argument("--http-verification-reserve", type=float, default=0.0)
    parser.add_argument("--max-listener-nodes", type=int, default=300)
    parser.add_argument("--max-listener-candidates", type=int, default=12)
    parser.add_argument("--hard-max-resource-depth", type=int, default=8)
    parser.add_argument("--max-speculative-fetches", type=int, default=0)
    parser.add_argument(
        "--search-probe",
        dest="search_probe_primary",
        help="ordinary primary query for paired GET-search verification",
    )
    parser.add_argument(
        "--search-contrast",
        dest="search_probe_contrast",
        help="distinct ordinary contrast query for paired GET-search verification",
    )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="EngramSec Agent 1 browser workflow mapper")
    commands = root.add_subparsers(dest="command", required=True)
    map_command = commands.add_parser("map", help="start a new mapping run")
    map_command.add_argument("--url", required=True)
    map_command.add_argument("--out", type=Path, required=True)
    _add_common(map_command)

    resume = commands.add_parser("resume", help="resume a saved checkpoint")
    resume.add_argument("--checkpoint", type=Path, required=True)
    resume.add_argument("--seconds", type=float, default=60.0)
    resume.add_argument("--max-transitions", type=int)
    resume.add_argument("--max-browser-actions", type=int)

    deepen = commands.add_parser("deepen", help="prioritize an unresolved action or feature label")
    deepen.add_argument("--checkpoint", type=Path, required=True)
    deepen.add_argument("--query", required=True)
    deepen.add_argument("--seconds", type=float, default=120.0)
    deepen.add_argument("--max-transitions", type=int)
    deepen.add_argument("--max-browser-actions", type=int)
    return root


def _config_from_checkpoint(args: argparse.Namespace) -> RunConfig:
    checkpoint = Checkpoint.model_validate_json(args.checkpoint.read_text(encoding="utf-8"))
    stored = dict(checkpoint.artifact.config)
    stored["output_dir"] = str(args.checkpoint.parent)
    stored["resume_from"] = str(args.checkpoint)
    stored["seconds"] = args.seconds
    stored["max_seconds"] = args.seconds
    if args.max_transitions is not None:
        stored["max_transitions"] = args.max_transitions
    if args.max_browser_actions is not None:
        stored["max_browser_actions"] = args.max_browser_actions
    if args.command == "deepen":
        stored["focus_query"] = args.query
    return RunConfig.model_validate(stored)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "map":
        if args.out.exists() and any(args.out.iterdir()):
            raise SystemExit(f"output directory is not empty: {args.out}")
        if args.profile != "default":
            # A named preset owns the exploration flags; layer on the run-shaping fields the caller always
            # provides. Explicit per-flag CLI args are only honored under the default profile.
            if args.profile == "pentest" and not (args.environment_attestation or "").startswith("disposable:"):
                raise SystemExit(
                    "the 'pentest' profile mutates the target; pass --attestation \"disposable: <why this "
                    "target is disposable/authorized>\" to confirm (must begin with 'disposable:')."
                )
            config = build_config(
                args.profile,
                start_url=args.url,
                output_dir=args.out,
                max_seconds=args.seconds,
                max_transitions=args.max_transitions,
                max_browser_actions=args.max_browser_actions,
                headless=not args.headed,
                context_label=args.context_label,
                storage_state_path=args.storage_state_path,
                ignore_https_errors=args.ignore_https_errors or None,
                environment_attestation=args.environment_attestation,
                origin_aliases=args.origin_alias or None,
                typed_resource_spider=args.typed_resource_spider or None,
                auth_gate=not args.no_auth_gate,
                prioritize_disclosure_controls=(False if args.no_disclosure_priority else None),
                prefer_effect_controls=(True if args.effect_controls else None),
                fair_frontier_scheduling=(False if args.no_fair_scheduling
                                          else (True if args.fair_scheduling else None)),
                global_chrome_frontier_dedup=(True if args.global_chrome_dedup else None),
                template_novelty_priority=(True if args.template_novelty else None),
                paid_calls_enabled=False,
            )
            try:
                artifact = Explorer(config, REPOSITORY_ROOT).run()
            except AuthenticationRequired as _e:
                print(json.dumps({"status": "authentication_required", "action": str(_e)}, indent=2))
                return 2
            write_outputs(artifact, config.output_dir)
            print(json.dumps({"run_id": artifact.run_id, "profile": args.profile,
                              "output_dir": str(config.output_dir.resolve())}))
            return 0
        config = RunConfig(
            start_url=args.url,
            output_dir=args.out,
            policy=args.policy,
            max_seconds=args.seconds,
            max_transitions=args.max_transitions,
            max_browser_actions=args.max_browser_actions,
            headless=not args.headed,
            allow_post_forms=args.allow_post_forms,
            state_aware_exploration=not args.no_state_aware_exploration,
            record_aware_graph=not args.no_record_aware_graph,
            context_label=args.context_label,
            robust_readiness=args.robust_readiness,
            readiness_timeout_ms=args.readiness_timeout_ms,
            origin_aliases=args.origin_alias,
            exploration_mode=args.exploration_mode,
            interaction_profile=args.interaction_profile,
            hybrid_link_discovery=args.hybrid_links,
            idle_page_wait_ms=args.idle_page_wait_ms,
            passive_page_wait_ms=args.passive_page_wait_ms,
            readiness_strategy=args.readiness_strategy,
            typed_resource_spider=args.typed_resource_spider,
            max_resource_fetches=args.max_resource_fetches,
            max_resource_fetches_per_observation=args.max_resource_fetches_per_observation,
            max_resource_document_fetches=args.max_resource_document_fetches,
            max_resource_script_fetches=args.max_resource_script_fetches,
            max_resource_stylesheet_fetches=args.max_resource_stylesheet_fetches,
            max_resource_asset_fetches=args.max_resource_asset_fetches,
            max_resource_depth=args.max_resource_depth,
            resource_frontier_policy=args.resource_frontier_policy,
            resource_random_seed=args.resource_random_seed,
            javascript_reference_parser=args.javascript_reference_parser,
            share_resource_frontier=args.share_resource_frontier,
            budget_allocation_strategy=args.budget_allocation_strategy,
            replay_policy=args.replay_policy,
            max_total_http_requests=args.max_total_http_requests,
            state_reuse=args.state_reuse,
            restoration_shortcut=args.restoration_shortcut,
            resource_allocation=args.resource_allocation,
            passive_document_http_reserve=args.passive_document_http_reserve,
            max_passive_document_fetches=args.max_passive_document_fetches,
            html_extraction=args.html_extraction,
            max_speculative_fetches=args.max_speculative_fetches,
            response_body_reader=args.response_body_reader,
            resource_frontier_model=args.resource_frontier_model,
            passive_document_max_depth=args.passive_document_max_depth,
            budget_aware_deepening=args.budget_aware_deepening,
            hard_max_resource_depth=args.hard_max_resource_depth,
            passive_cookie_sync=not args.no_passive_cookie_sync,
            http_verification_reserve_fraction=args.http_verification_reserve,
            runtime_listener_observation=args.runtime_listener_observation,
            max_listener_nodes=args.max_listener_nodes,
            max_listener_candidates=args.max_listener_candidates,
            search_probe_primary=args.search_probe_primary,
            search_probe_contrast=args.search_probe_contrast,
            auth_gate=not args.no_auth_gate,
            paid_calls_enabled=False,
        )
    else:
        config = _config_from_checkpoint(args)
    try:
        artifact = Explorer(config, REPOSITORY_ROOT).run()
    except AuthenticationRequired as _e:
        print(json.dumps({"status": "authentication_required", "action": str(_e)}, indent=2))
        return 2
    write_outputs(artifact, config.output_dir)
    print(
        json.dumps(
            {
                "run_id": artifact.run_id,
                "output_dir": str(config.output_dir.resolve()),
                "navigation_categories_replay_validated": (
                    artifact.metrics.navigation_categories_replay_validated
                ),
                "functional_workflows_verified": artifact.metrics.functional_workflows_verified,
                "functional_validation_failures": artifact.metrics.functional_validation_failures,
                "replay": {
                    "attempts": artifact.metrics.replay_attempts,
                    "navigation_successes": artifact.metrics.replay_navigation_successes,
                    "failures": artifact.metrics.replay_failures,
                    "untested_paths": artifact.metrics.replay_untested_paths,
                },
                "graph_connections_missing_evidence": (
                    artifact.metrics.graph_connections_missing_evidence
                ),
                "cost_usd": artifact.metrics.monetary_cost_usd,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
