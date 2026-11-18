"""Pin the structural record-container detector that drives the page-level effect-control preference
(agent1.crawl.explorer._in_record_container). Label- and framework-free: it keys only on CSS ancestry.
See docs/agent1_discovery_design.md and docs/agent1_state_graph_contract.md."""
from __future__ import annotations

from agent1.crawl.explorer import _in_record_container


def test_page_level_controls_are_not_record_scoped() -> None:
    # Page-level action controls: directly under main/body/section/form, no repeating container.
    for css in (
        "body > main > button:nth-of-type(1)",
        "#wiggle",
        "body > section > div > button",
        "form > button[type=submit]",
        "",
    ):
        assert _in_record_container(css) is False, css


def test_table_row_controls_are_record_scoped() -> None:
    for css in (
        "body > main > table > tbody > tr:nth-of-type(1) > td:nth-of-type(2) > button",
        "table > tbody > tr > td > a",
        "#grid > thead > tr > th > button",
    ):
        assert _in_record_container(css) is True, css


def test_list_item_controls_are_record_scoped() -> None:
    for css in (
        "section > details > ul.records > li:nth-of-type(2) > button",
        "ul > li > a[role=button]",
        "div[role=row] > span[role=gridcell] > button",
        "[role=listitem] > button",
    ):
        assert _in_record_container(css) is True, css


def test_substring_false_positives_are_avoided() -> None:
    # Class/id names that merely CONTAIN the letters of a container token must not trip the detector.
    for css in (
        "body > main > button.list-toggle",      # 'list' substring, not an <li>/<ul>
        "div.trending > button",                  # 'tr' inside 'trending'
        "#tbody-summary > button",                # 'tbody' only as an id fragment
        "section.article-row-header > button",    # 'row' inside a class name, no role
    ):
        assert _in_record_container(css) is False, css
