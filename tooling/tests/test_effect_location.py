"""Generic operation-dependency / effect-location discovery (tooling/render_discovery.py).

Validates that the create->render EDGE is discovered from observed behavior for BOTH:
  * the same-collection id-keyed case (path-segment pairing, already supported), and
  * the CROSS-NAMESPACE server-rendered case (a site-config write that surfaces on an unrelated front-end
    page -- found only by planting a benign nonce and observing where it appears), and that a write whose
    effect was never observed is retained as an UNRESOLVED obligation (None + a nonce-search attempt), not
    a fabricated edge. Label-free: the nonce is random; no payload or vuln hint is used. Hermetic fixture.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from tooling import contract_discovery as CD, render_discovery as RD
from tooling.xtools import probes as P, transport as T

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "elapp", ROOT / "tooling/tests/fixtures/effect_location_app.py")
_el = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_el)


def _artifact(base, include_home=True):
    obs = []
    if include_home:
        obs.append({"url": base + "/home", "controls": [], "forms": []})
    obs += [
        {"url": base + "/posts/list", "controls": [
            {"kind": "link", "target": base + "/posts/view?id=1"}], "forms": []},
        {"url": base + "/posts/view?id=1", "controls": [], "forms": []},
        {"url": base + "/admin/config/edit", "controls": [], "forms": [
            {"method": "POST", "action": base + "/admin/config/save", "fields": [{"name": "banner"}]}]},
        {"url": base + "/admin/posts/new", "controls": [], "forms": [
            {"method": "POST", "action": base + "/admin/posts/save", "fields": [{"name": "title"}]}]},
    ]
    return {"observations": obs}


@pytest.fixture()
def live():
    srv, base = _el.serve(0)
    jar = P.curl_login(base, "/login", "/checklogin", "admin", "pw",
                       user_field="username", pass_field="password")
    try:
        yield base, T.Auth(kind="cookie", jar=jar)
    finally:
        srv.shutdown()


def _contract(path, field):
    c = CD.Contract("POST", path, [field], source="t"); c.encoding = "form"
    return c


def test_cross_namespace_write_render_discovered_by_nonce_search(live):
    base, auth = live
    rel, attempts = RD.discover_render_relationship(
        base, _contract("/admin/config/save", "banner"), _artifact(base),
        auth=auth, content_field="banner", use_model=False)
    assert rel is not None, attempts
    assert rel.render_template == "/home"
    assert rel.source == "agent1-effect-location"
    assert rel.status == "VALIDATED"


def test_same_collection_render_still_found_by_path_pairing(live):
    base, auth = live
    rel, _ = RD.discover_render_relationship(
        base, _contract("/admin/posts/save", "title"), _artifact(base),
        auth=auth, content_field="title", use_model=False)
    assert rel is not None
    assert rel.render_template.startswith("/posts/view")
    assert rel.source == "agent1-observation"   # path-pairing, no regression


def test_unobserved_effect_is_an_unresolved_obligation(live):
    base, auth = live
    # The render surface (/home) was NOT observed, so the banner effect cannot be located -> None, but the
    # nonce-search WAS attempted (an explicit unresolved graph obligation, not a fabricated edge).
    rel, attempts = RD.discover_render_relationship(
        base, _contract("/admin/config/save", "banner"), _artifact(base, include_home=False),
        auth=auth, content_field="banner", use_model=False)
    assert rel is None
    # the write was ATTEMPTED (and here succeeded) but no render surface held the nonce -> an explicit
    # unresolved obligation tagged WRITE_VALIDATED_EFFECT_UNLOCATED, never a fabricated edge.
    assert any(a.get("write") == "SUCCESS" for a in attempts), attempts
    assert any(a.get("verdict") == "WRITE_VALIDATED_EFFECT_UNLOCATED" for a in attempts), attempts
