"""Generic CROSS-ZONE effect-location over MULTIPLE observation contexts (tooling/render_discovery.py).

Exercises, against a hermetic fixture, the capability the research task asked for -- all label-free, all from
observed behavior, no site-specific render route:
  * admin write -> anonymous PUBLIC render (write and render share no route/id/session);
  * admin write -> SPA/client-routed (JSON) render surface;
  * the identifier PREREQUISITE (an EDIT needs an existing object) seeded from observed edit-links;
  * a successful HTTP write that PERSISTS NOTHING -> an unresolved obligation, not a fabricated edge;
  * a change HIDDEN BY PUBLICATION -> found only in the authenticated context, NOT reported as public
    (per-session provenance), and found publicly only after publication;
  * a pure reflection endpoint -> never mistaken for a stored effect.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from tooling import contract_discovery as CD, render_discovery as RD
from tooling.xtools import probes as P, transport as T

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("czapp", ROOT / "tooling/tests/fixtures/crosszone_app.py")
_cz = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_cz)


def _contract(path, fields):
    c = CD.Contract("POST", path, list(fields), source="t"); c.encoding = "form"
    return c


def _artifact(base):
    # what Agent 1 observed: the admin editor page (the write form + edit-links carrying the filename id),
    # the public home, and the SPA JSON read surface. (No render route is pre-declared.)
    return {"observations": [
        {"url": base + "/admin/tpl/edit?id=footer", "controls": [
            {"kind": "link", "target": base + "/admin/tpl/edit?id=footer"},
            {"kind": "link", "target": base + "/admin/tpl/edit?id=header"}],
         "forms": [{"method": "POST", "action": base + "/admin/tpl/save",
                    "fields": [{"name": "filename"}, {"name": "content"}]}]},
        {"url": base + "/", "controls": [
            {"kind": "link", "target": base + "/api/tpl/footer"}], "forms": []},
        {"url": base + "/api/tpl/footer", "controls": [], "forms": []},
    ]}


@pytest.fixture()
def live():
    _cz.reset()
    srv, base = _cz.serve(0)
    jar = P.curl_login(base, "/", "/checklogin", "admin", "pw",
                       user_field="username", pass_field="password")
    try:
        yield base, T.Auth(kind="cookie", jar=jar)
    finally:
        srv.shutdown()


def test_identifier_prerequisite_recovered_from_observed_editlinks(live):
    base, _ = live
    idf, vals = RD.observed_identifier_values(_artifact(base), _contract("/admin/tpl/save", ["filename", "content"]))
    assert idf == "filename"
    assert set(vals) == {"footer", "header"}


def test_admin_write_renders_on_anonymous_public_page(live):
    base, auth = live
    pub = RD.ObservationContext("public", ["/"], auth=None)       # read the public page ANONYMOUSLY
    rel, attempts = RD.discover_effect_location(
        base, _contract("/admin/tpl/save", ["filename", "content"]), _artifact(base),
        auth=auth, content_field="content", auth_zone="/admin", contexts=[pub])
    assert rel is not None, attempts
    assert rel.render_template == "/"
    assert rel.context == "public"
    assert rel.create_overrides.get("filename") in {"footer", "header"}


def test_spa_client_routed_json_surface_correlates(live):
    base, auth = live
    spa = RD.ObservationContext("public", ["/api/tpl/footer"], auth=None)
    rel, _ = RD.discover_effect_location(
        base, _contract("/admin/tpl/save", ["filename", "content"]), _artifact(base),
        auth=auth, content_field="content", auth_zone="/admin", contexts=[spa])
    assert rel is not None
    assert rel.render_template == "/api/tpl/footer"


def test_successful_write_without_persistence_is_unresolved_not_fabricated(live):
    base, auth = live
    pub = RD.ObservationContext("public", ["/", "/api/tpl/footer"], auth=None)
    rel, attempts = RD.discover_effect_location(
        base, _contract("/admin/noop/save", ["content"]), _artifact(base),
        auth=auth, content_field="content", contexts=[pub])
    assert rel is None
    assert any(a.get("write") == "SUCCESS" for a in attempts)
    assert any(a.get("verdict") == "WRITE_VALIDATED_EFFECT_UNLOCATED" for a in attempts)


def test_persisted_change_hidden_by_publication_is_not_a_public_effect(live):
    base, auth = live
    public = RD.ObservationContext("public", ["/"], auth=None)
    # public-ONLY search: the draft is unpublished -> the anonymous home does NOT show it -> no public edge.
    rel, _ = RD.discover_effect_location(
        base, _contract("/admin/draft/save", ["content"]), _artifact(base),
        auth=auth, content_field="content", contexts=[public])
    assert rel is None   # visible to no public surface while unpublished

    # with the AUTHENTICATED preview context, the effect IS located -- but tagged authenticated, not public.
    authed = RD.ObservationContext("authenticated", ["/draft/preview"], auth=auth)
    rel2, _ = RD.discover_effect_location(
        base, _contract("/admin/draft/save", ["content"]), _artifact(base),
        auth=auth, content_field="content", contexts=[authed])
    assert rel2 is not None
    assert rel2.context == "authenticated"


def test_publication_makes_the_effect_public(live):
    base, auth = live
    _cz.publish()                                                  # now the draft renders publicly
    public = RD.ObservationContext("public", ["/"], auth=None)
    rel, _ = RD.discover_effect_location(
        base, _contract("/admin/draft/save", ["content"]), _artifact(base),
        auth=auth, content_field="content", contexts=[public])
    assert rel is not None
    assert rel.context == "public"


def test_pure_reflection_endpoint_is_not_a_stored_effect(live):
    base, auth = live
    # /echo reflects its q param, but the search never places the nonce in a request URL, so a write whose
    # content is not actually stored on /echo is never mistaken for a stored effect.
    echo = RD.ObservationContext("public", ["/echo", "/echo?q={id}"], auth=None)
    rel, _ = RD.discover_effect_location(
        base, _contract("/admin/noop/save", ["content"]), _artifact(base),
        auth=auth, content_field="content", contexts=[echo])
    assert rel is None
