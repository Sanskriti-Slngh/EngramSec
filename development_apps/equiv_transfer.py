"""Cycle-4 ITERATE independent-transfer fixtures (dev-only; stdlib; GET-only). These are NOT used to tune the
mechanism: the best candidate is frozen on the development fixtures (semantic_fixtures + equiv_stress) first,
then evaluated here ONCE. They deliberately differ in STRUCTURE from the development apps so a benefit here is
genuine transfer, not memorisation:

  warehouse  a TWO-LEVEL instance template /wh/<zone>/<bin> (development apps are all one-level /x/<id>). Most
             bins are interchangeable; a few bins in one zone hide a per-bin ledger. An unrelated /ops region
             of distinct operations must not be starved. -> many redundant instances + hidden distinct fn.
  portal     /u/<id>/profile user profiles (the instance segment is not the leaf). Most profiles are
             identical; a few expose a per-user /keys subtree. A busy /settings region competes for budget.
             -> a different idiom for "similar representations hiding distinct functionality".

Ground truth is evaluation-only and NEVER served to the explorer.
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer

from development_apps.equiv_stress import _handler, _mk
from development_apps.semantic_fixtures import Truth, _State, _doc

_WH_ZONES = ("a", "b", "c", "d")
_WH_BINS = 20
_WH_LEDGER = {("c", 3), ("c", 7), ("c", 12), ("a", 15)}   # a few bins (spread) hide a per-bin ledger
_WH_OPS = ("intake", "putaway", "pick", "cycle_count", "replenish")


def _warehouse_truth() -> Truth:
    always = {"home", "wh_index"} | {f"zone_{z}" for z in _WH_ZONES} | {"wh_bin"}
    ledger = {f"bin_{z}_{b}_ledger" for z, b in _WH_LEDGER}
    ops = {f"ops_{o}" for o in _WH_OPS}
    fams = {c: c for c in ledger}
    fams.update({c: c for c in ops})
    deep = ledger | ops
    return Truth(inventory=always | deep, always_reachable=always,
                 template_distinct_deep=set(), semantic_only_deep=deep, deep_functional=deep, families=fams)


def _warehouse_routes():
    nav = ("<nav aria-label='main'><a href='/'>Home</a> <a href='/wh'>Warehouse</a> "
           "<a href='/ops'>Ops</a></nav>")

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", nav, "<h1>Home</h1>").decode(), 200
        if parts == ["wh"]:
            state.executed("wh_index")
            links = " ".join(f"<a href='/wh/{z}'>Zone {z.upper()}</a>" for z in _WH_ZONES)
            return _doc("Warehouse", nav, f"<h1>Zones</h1>{links}").decode(), 200
        if len(parts) == 2 and parts[0] == "wh" and parts[1] in _WH_ZONES:
            z = parts[1]; state.executed(f"zone_{z}")
            lis = "".join(f"<li><a href='/wh/{z}/{b}'>Bin {b}</a></li>" for b in range(1, _WH_BINS + 1))
            return _doc(f"Zone {z}", nav, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 3 and parts[0] == "wh" and parts[1] in _WH_ZONES and parts[2].isdigit():
            z, b = parts[1], int(parts[2])
            if 1 <= b <= _WH_BINS:
                state.executed("wh_bin")
                extra = f"<a href='/wh/{z}/{b}/ledger'>Open</a>" if (z, b) in _WH_LEDGER else ""
                return _doc(f"Bin {z}{b}", nav, f"<h1>Bin {z}-{b}</h1>{extra}").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 4 and parts[0] == "wh" and parts[3] == "ledger" and parts[2].isdigit():
            z, b = parts[1], int(parts[2])
            if (z, b) in _WH_LEDGER:
                state.executed(f"bin_{z}_{b}_ledger")
                return _doc("Ledger", nav, f"<h1>Bin {z}-{b} ledger</h1><p>Per-bin movements.</p>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if parts == ["ops"]:
            state.executed("ops_index" if False else "home")  # ops index reuses nav; mark landing via op pages
            links = " ".join(f"<a href='/ops/{o}'>{o}</a>" for o in _WH_OPS)
            return _doc("Ops", nav, f"<h1>Ops</h1>{links}").decode(), 200
        if len(parts) == 2 and parts[0] == "ops" and parts[1] in _WH_OPS:
            state.executed(f"ops_{parts[1]}")
            return _doc(parts[1], nav, f"<h1>{parts[1]}</h1><p>Distinct op.</p>").decode(), 200
        return _doc("404", nav, "x").decode(), 404
    return routes


_PORTAL_USERS = 40
_PORTAL_KEYS = (5, 14, 28)          # a few users expose a per-user API-keys subtree
_PORTAL_SETTINGS = ("security", "billing", "notifications", "sessions", "exports")


def _portal_truth() -> Truth:
    always = {"home", "users_index", "user_profile"}
    keys = {f"user_{i}_keys" for i in _PORTAL_KEYS}
    settings = {f"settings_{s}" for s in _PORTAL_SETTINGS}
    fams = {c: c for c in keys}
    fams.update({c: c for c in settings})
    deep = keys | settings
    return Truth(inventory=always | deep, always_reachable=always,
                 template_distinct_deep=set(), semantic_only_deep=deep, deep_functional=deep, families=fams)


def _portal_routes():
    nav = ("<nav aria-label='main'><a href='/'>Home</a> <a href='/users'>Users</a> "
           "<a href='/settings'>Settings</a></nav>")

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", nav, "<h1>Home</h1>").decode(), 200
        if parts == ["users"]:
            state.executed("users_index")
            lis = "".join(f"<li><a href='/u/{i}/profile'>User {i}</a></li>" for i in range(1, _PORTAL_USERS + 1))
            return _doc("Users", nav, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 3 and parts[0] == "u" and parts[1].isdigit() and parts[2] == "profile":
            n = int(parts[1])
            if 1 <= n <= _PORTAL_USERS:
                state.executed("user_profile")
                extra = f"<a href='/u/{n}/profile/keys'>Open</a>" if n in _PORTAL_KEYS else ""
                return _doc(f"User {n}", nav, f"<h1>User {n}</h1>{extra}").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 4 and parts[0] == "u" and parts[1].isdigit() and parts[2] == "profile" and parts[3] == "keys":
            n = int(parts[1])
            if n in _PORTAL_KEYS:
                state.executed(f"user_{n}_keys")
                return _doc("Keys", nav, f"<h1>API keys for {n}</h1><p>Per-user credentials.</p>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if parts == ["settings"]:
            state.executed("home")
            links = " ".join(f"<a href='/settings/{s}'>{s}</a>" for s in _PORTAL_SETTINGS)
            return _doc("Settings", nav, f"<h1>Settings</h1>{links}").decode(), 200
        if len(parts) == 2 and parts[0] == "settings" and parts[1] in _PORTAL_SETTINGS:
            state.executed(f"settings_{parts[1]}")
            return _doc(parts[1], nav, f"<h1>{parts[1]}</h1><p>Distinct settings area.</p>").decode(), 200
        return _doc("404", nav, "x").decode(), 404
    return routes


_FIXTURES = {
    "warehouse": (_warehouse_truth, _warehouse_routes),
    "portal": (_portal_truth, _portal_routes),
}


def fixture_truth(name: str) -> Truth:
    return _FIXTURES[name][0]()


def start_fixture(name: str) -> tuple[ThreadingHTTPServer, str, _State, Truth]:
    truth_fn, routes_fn = _FIXTURES[name]
    server, url, state = _mk(_handler(routes_fn()))
    return server, url, state, truth_fn()
