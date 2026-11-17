#!/usr/bin/env python3
"""Tests for the discovery<->verification deepen bridge: the diagnosis router and the SATURATION-
bounded outer loop (success / recon-exhausted / proximity-plateau / ceiling), all with injected
map+deepen+retry fns so no live Agent 1 or browser is needed."""
import json
from pathlib import Path

from tooling import deepen_bridge as DB
from tooling import contract_discovery as CD


def _graph(tmp_path, surfaces, name="graph_a.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"request_surfaces": surfaces}), encoding="utf-8")
    return p


def test_ceiling_diagnosis_is_not_deepened():
    assert DB.diagnosis_to_query("mass-assignment", "/api/register", "privilege unlocks nothing new") is None
    assert DB.diagnosis_to_query("ssrf", "/x", "config security-level gated") is None


def test_information_gap_routes_to_a_query():
    q = DB.diagnosis_to_query("xss", "/admin/template/editPost.html", "missing render/read path for the template")
    assert q and "view" in q.lower() and "editPost" in q


def test_confirms_when_deepen_finds_the_contract(tmp_path):
    # round 1: deepen surfaces the save endpoint; retry confirms with it.
    g = _graph(tmp_path, [{"method": "POST", "url": "http://t/api/editPost", "parameter_names": ["content", "id"]}])
    def retry(contracts):
        has = any(c.method == "POST" and "editPost" in c.path for c in contracts)
        return (has, 1.0 if has else 0.2, "confirmed via recovered save contract" if has else "")
    r = DB.deepen_loop("http://t", "/admin/template/editPost.html", "xss", "missing save contract",
                       out_dir=tmp_path, retry_fn=retry,
                       map_fn=lambda: tmp_path / "checkpoint.json",
                       deepen_fn=lambda ck, q: g, verbose=False)
    assert r.confirmed and "save contract" in r.detail


def test_stops_on_recon_saturation(tmp_path):
    # deepen returns the SAME irrelevant surface every round -> no new relevant -> stop by round 2.
    g = _graph(tmp_path, [{"method": "GET", "url": "http://t/static/app.js", "parameter_names": []}])
    calls = {"n": 0}
    def retry(contracts):
        calls["n"] += 1
        return (False, 0.15, "")
    r = DB.deepen_loop("http://t", "/admin/template/editPost.html", "xss", "missing render path",
                       out_dir=tmp_path, retry_fn=retry,
                       map_fn=lambda: tmp_path / "checkpoint.json",
                       deepen_fn=lambda ck, q: g, patience=2, verbose=False)
    assert not r.confirmed and "saturated" in r.detail and r.rounds <= 2


def test_stops_on_proximity_plateau(tmp_path):
    # deepen keeps turning up NEW (but useless) surfaces; proximity never rises -> plateau stop.
    def deep(ck, q):
        deep.i += 1
        return _graph(tmp_path, [{"method": "POST", "url": f"http://t/thing{deep.i}", "parameter_names": ["a"]}],
                      name=f"g{deep.i}.json")
    deep.i = 0
    def retry(contracts):
        return (False, 0.3, "")           # flat proximity every round
    r = DB.deepen_loop("http://t", "/thing", "xss", "missing render path", out_dir=tmp_path,
                       retry_fn=retry, map_fn=lambda: tmp_path / "checkpoint.json",
                       deepen_fn=deep, patience=2, max_rounds=8, verbose=False)
    assert not r.confirmed and "plateaued" in r.detail and r.rounds < 8   # stopped early, not at the ceiling


def test_surfaces_to_contracts_parses_map(tmp_path):
    g = _graph(tmp_path, [{"method": "post", "url": "http://t/api/x?q=1", "parameter_names": ["a", "b"]}])
    cs = DB.surfaces_to_contracts(g)
    assert cs and cs[0].method == "POST" and cs[0].path == "/api/x" and cs[0].fields == ["a", "b"]
