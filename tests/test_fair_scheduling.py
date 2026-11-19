"""Fairness properties of the deficit-round-robin local-sweep scheduler
(agent1.crawl.explorer.Explorer._fair_local_pick). Hermetic: no browser, no network -- we populate a
frontier of synthetic items and drive the pure selection. See docs/agent1_discovery_design.md."""
from __future__ import annotations

from pathlib import Path

from agent1.crawl.explorer import Explorer
from agent1.graph.schema import ActionDescriptor, FrontierItem, RunConfig

ROOT = Path(__file__).resolve().parents[1]


def _item(label, target, css):
    ad = ActionDescriptor(control_id=label, kind=("link" if target else "button"),
                          label=label, role="", css_path=css, target=target, signature=label)
    return FrontierItem(source_observation_id="o", expected_source_signature="s",
                        expected_source_group="g", path=[], action=ad)


def _explorer():
    cfg = RunConfig(start_url="http://x", output_dir=ROOT/"agent1/outputs/_unit",
                    fair_frontier_scheduling=True)
    return Explorer(cfg, ROOT)


def test_neither_class_is_starved_over_repeated_picks():
    ex = _explorer()
    # One page-level effect (create) + one nav link, both always present (ubiquitous page).
    ex.frontier = [_item("create", "", "body>main>button"),
                   _item("nav", "http://x/next", "body>nav>a")]
    picks = []
    for _ in range(10):
        idx = ex._fair_local_pick([0, 1], seen=set())
        picks.append(ex.frontier[idx].action.label)
    # Both classes must be served; deficit RR alternates so neither is starved.
    assert "create" in picks and "nav" in picks
    assert 4 <= picks.count("create") <= 6, picks   # ~balanced
    assert 4 <= picks.count("nav") <= 6, picks
    assert ex._sched_starvation_events == 0


def test_effect_prefers_page_level_over_per_record():
    ex = _explorer()
    # Within the effect class: a per-record (table row) edit control and a page-level create control.
    ex.frontier = [_item("row-edit", "", "body>main>table>tbody>tr:nth-of-type(1)>td>button"),
                   _item("create", "", "body>main>button")]
    idx = ex._fair_local_pick([0, 1], seen=set())
    assert ex.frontier[idx].action.label == "create"


def test_nav_prefers_route_novel_target():
    ex = _explorer()
    ex.frontier = [_item("seen-link", "http://x/old", "a#1"),
                   _item("novel-link", "http://x/new", "a#2")]
    idx = ex._fair_local_pick([0, 1], seen={"/old"})
    assert ex.frontier[idx].action.label == "novel-link"


def test_single_class_is_fully_served_without_phantom_starvation():
    ex = _explorer()
    ex.frontier = [_item("a", "http://x/a", "a#1"), _item("b", "http://x/b", "a#2")]
    for _ in range(6):
        ex._fair_local_pick([0, 1], seen=set())
    # Only one eligible class (nav) -> no starvation events ever recorded.
    assert ex._sched_starvation_events == 0
