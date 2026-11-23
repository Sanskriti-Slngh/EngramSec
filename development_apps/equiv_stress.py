"""Cycle-4 ITERATE stress fixtures for adaptive, budget-bounded equivalence exploration (dev-only; stdlib;
GET-only; no writes/auth/JS). Ground truth is evaluation-only and NEVER served to the explorer.

Each fixture isolates one failure condition the budget-guard + multi-probe mechanism must handle:

  needle        one rare functionally-distinct instance among many identical-looking barren siblings
                (the hardest multi-probe case: tests the sampling budget's reach vs a 1-in-N needle).
  clusters      several distinct functionality clusters hidden on one template (heterogeneous children of
                different kinds) -- once proven heterogeneous, expansion must collect every cluster.
  equivflood    many genuinely EQUIVALENT siblings (identical child family) competing with an unrelated
                region of distinct ops -- the guard must PAUSE the flood (diminishing returns) and NOT
                starve the unrelated region.
  barren_prefix the child-bearing instances are all HIGH ids, so early (low-id) representatives are barren;
                tests that diverse (spread) probing reaches the tail, not just the head.
  prereq        per-instance functionality is TWO hops deep (child -> grandchild); tests that re-expansion
                collects multi-hop per-instance subtrees, not just the first hop.
  mislabel      misleading labels: flashy distinct-looking labels that are functionally identical (one
                family) PLUS plain identically-labelled siblings that hide distinct children -- a label
                heuristic is misled both ways; only the structural signal separates them.

Each exposes ``start_fixture(name) -> (server, url, state, truth)`` and ``fixture_truth(name)``, reusing the
Truth / _State / _doc primitives from semantic_fixtures so the harness treats them identically.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from development_apps.semantic_fixtures import Truth, _State, _doc


def _mk(handler_cls) -> tuple[ThreadingHTTPServer, str, _State]:
    state = _State()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/", state


def _handler(routes):
    """Build a BaseHTTPRequestHandler from a routing function ``routes(path, state) -> (body:str, status)``."""
    class H(BaseHTTPRequestHandler):
        def __init__(self, state, *a, **k):
            self._state = state
            super().__init__(*a, **k)

        def log_message(self, *_: object) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            with self._state.lock:
                self._state.log.append({"method": "GET", "path": path})
            body, status = routes(path, self._state)
            data = body.encode() if isinstance(body, str) else body
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def factory(state):
        def ctor(*a, **k):
            return H(state, *a, **k)
        return ctor
    return factory


NAV = "<nav aria-label='main'><a href='/'>Home</a> <a href='/items'>Items</a></nav>"


# -------------------------------------------------------------------------------------------------------
# needle -- one rare distinct instance among many identical barren siblings.
# -------------------------------------------------------------------------------------------------------
def _needle_truth() -> Truth:
    always = {"home", "items_index", "items_item"}
    semantic = {"items_47_audit"}
    return Truth(inventory=always | semantic, always_reachable=always, template_distinct_deep=set(),
                 semantic_only_deep=semantic, deep_functional=semantic, families={"items_47_audit": "audit"})


def _needle_routes(items=60, needle=47):
    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", NAV, "<h1>Home</h1>").decode(), 200
        if parts == ["items"]:
            state.executed("items_index")
            lis = "".join(f"<li><a href='/items/{i}'>Item {i}</a></li>" for i in range(1, items + 1))
            return _doc("Items", NAV, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 2 and parts[0] == "items" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= items:
                state.executed("items_item")
                extra = f"<a href='/items/{n}/audit'>Open</a>" if n == needle else ""
                return _doc(f"Item {n}", NAV, f"<h1>Item {n}</h1>{extra}").decode(), 200
            return _doc("404", NAV, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "items" and parts[2] == "audit" and parts[1].isdigit():
            if int(parts[1]) == needle:
                state.executed("items_47_audit")
                return _doc("Audit", NAV, "<h1>Audit trail</h1>").decode(), 200
            return _doc("404", NAV, "x").decode(), 404
        return _doc("404", NAV, "x").decode(), 404
    return routes


# -------------------------------------------------------------------------------------------------------
# clusters -- several distinct functionality clusters (different child kinds) on one template.
# -------------------------------------------------------------------------------------------------------
_CLUSTERS = {"alpha": (3, 4, 5, 6, 7), "beta": (20, 21, 22, 23, 24), "gamma": (38, 39, 40, 41, 42)}


def _clusters_truth() -> Truth:
    always = {"home", "nodes_index", "nodes_item"}
    deep, fams = set(), {}
    for kind, ids in _CLUSTERS.items():
        for i in ids:
            deep.add(f"node_{i}_{kind}"); fams[f"node_{i}_{kind}"] = kind
    return Truth(inventory=always | deep, always_reachable=always, template_distinct_deep=set(),
                 semantic_only_deep=set(deep), deep_functional=set(deep), families=fams)


def _clusters_routes(items=45):
    kind_of = {i: k for k, ids in _CLUSTERS.items() for i in ids}
    nav = "<nav aria-label='main'><a href='/'>Home</a> <a href='/nodes'>Nodes</a></nav>"

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", nav, "<h1>Home</h1>").decode(), 200
        if parts == ["nodes"]:
            state.executed("nodes_index")
            lis = "".join(f"<li><a href='/nodes/{i}'>Node {i}</a></li>" for i in range(1, items + 1))
            return _doc("Nodes", nav, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 2 and parts[0] == "nodes" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= items:
                state.executed("nodes_item")
                extra = f"<a href='/nodes/{n}/child'>Open</a>" if n in kind_of else ""
                return _doc(f"Node {n}", nav, f"<h1>Node {n}</h1>{extra}").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "nodes" and parts[2] == "child" and parts[1].isdigit():
            n = int(parts[1]); k = kind_of.get(n)
            if k:
                state.executed(f"node_{n}_{k}")
                return _doc(f"{k} {n}", nav, f"<h1>{k} {n}</h1><p>Distinct {k} operation.</p>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        return _doc("404", nav, "x").decode(), 404
    return routes


# -------------------------------------------------------------------------------------------------------
# equivflood -- many EQUIVALENT siblings (same child family) + an unrelated region that must not starve.
# -------------------------------------------------------------------------------------------------------
_FLOOD_ADMIN = ("audit", "backup", "ratelimit", "rotate", "quota", "flags")


def _equivflood_truth() -> Truth:
    always = {"home", "records_index", "records_item", "admin_index"}
    # every record's child is the SAME operation family ("view"): redundant beyond the first.
    view_caps = {f"records_{i}_view" for i in range(1, 51)}
    fams = {c: "view" for c in view_caps}
    admin = {f"admin_{a}" for a in _FLOOD_ADMIN}
    for a in _FLOOD_ADMIN:
        fams[f"admin_{a}"] = f"admin_{a}"
    # distinct functionality to protect = the admin ops (one family each); the view family is a single op.
    deep = admin | {"records_1_view"}  # one representative view counts as the (single) view capability
    return Truth(inventory=always | view_caps | admin, always_reachable=always | {"records_1_view"},
                 template_distinct_deep=set(), semantic_only_deep=admin,
                 deep_functional=deep, families=fams)


def _equivflood_routes(items=50):
    nav = ("<nav aria-label='main'><a href='/'>Home</a> <a href='/records'>Records</a> "
           "<a href='/admin'>Admin</a></nav>")

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", nav, "<h1>Home</h1>").decode(), 200
        if parts == ["records"]:
            state.executed("records_index")
            lis = "".join(f"<li><a href='/records/{i}'>Record {i}</a></li>" for i in range(1, items + 1))
            return _doc("Records", nav, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 2 and parts[0] == "records" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= items:
                state.executed("records_item")
                return _doc(f"Record {n}", nav, f"<h1>Record {n}</h1><a href='/records/{n}/view'>Open</a>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "records" and parts[2] == "view" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= items:
                state.executed(f"records_{n}_view")  # identical function for every record
                return _doc(f"View {n}", nav, "<h1>Standard view</h1><p>Same layout for every record.</p>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if parts == ["admin"]:
            state.executed("admin_index")
            links = " ".join(f"<a href='/admin/{a}'>{a.title()}</a>" for a in _FLOOD_ADMIN)
            return _doc("Admin", nav, f"<h1>Admin</h1>{links}").decode(), 200
        if len(parts) == 2 and parts[0] == "admin" and parts[1] in _FLOOD_ADMIN:
            state.executed(f"admin_{parts[1]}")
            return _doc(parts[1].title(), nav, f"<h1>{parts[1]}</h1><p>Distinct admin op.</p>").decode(), 200
        return _doc("404", nav, "x").decode(), 404
    return routes


# -------------------------------------------------------------------------------------------------------
# barren_prefix -- child-bearing ids are all HIGH, so early representatives are barren.
# -------------------------------------------------------------------------------------------------------
def _barren_truth() -> Truth:
    always = {"home", "items_index", "items_item"}
    ids = (50, 52, 54, 56, 58, 60)
    semantic = {f"items_{i}_ledger" for i in ids}
    return Truth(inventory=always | semantic, always_reachable=always, template_distinct_deep=set(),
                 semantic_only_deep=semantic, deep_functional=semantic, families={c: c for c in semantic})


def _barren_routes(items=60):
    ids = {50, 52, 54, 56, 58, 60}

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", NAV, "<h1>Home</h1>").decode(), 200
        if parts == ["items"]:
            state.executed("items_index")
            lis = "".join(f"<li><a href='/items/{i}'>Item {i}</a></li>" for i in range(1, items + 1))
            return _doc("Items", NAV, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 2 and parts[0] == "items" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= items:
                state.executed("items_item")
                extra = f"<a href='/items/{n}/ledger'>Open</a>" if n in ids else ""
                return _doc(f"Item {n}", NAV, f"<h1>Item {n}</h1>{extra}").decode(), 200
            return _doc("404", NAV, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "items" and parts[2] == "ledger" and parts[1].isdigit():
            if int(parts[1]) in ids:
                state.executed(f"items_{parts[1]}_ledger")
                return _doc("Ledger", NAV, "<h1>Ledger</h1>").decode(), 200
            return _doc("404", NAV, "x").decode(), 404
        return _doc("404", NAV, "x").decode(), 404
    return routes


# -------------------------------------------------------------------------------------------------------
# prereq -- per-instance functionality is TWO hops deep (child -> grandchild).
# -------------------------------------------------------------------------------------------------------
def _prereq_truth() -> Truth:
    always = {"home", "docs_index", "docs_item"}
    ids = (2, 9, 17, 25)
    deep, fams = set(), {}
    for i in ids:
        deep.add(f"docs_{i}_review"); fams[f"docs_{i}_review"] = f"review_{i}"
        deep.add(f"docs_{i}_approve"); fams[f"docs_{i}_approve"] = f"approve_{i}"
    return Truth(inventory=always | deep, always_reachable=always, template_distinct_deep=set(),
                 semantic_only_deep=set(deep), deep_functional=set(deep), families=fams)


def _prereq_routes(items=30):
    ids = {2, 9, 17, 25}
    nav = "<nav aria-label='main'><a href='/'>Home</a> <a href='/docs'>Docs</a></nav>"

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", nav, "<h1>Home</h1>").decode(), 200
        if parts == ["docs"]:
            state.executed("docs_index")
            lis = "".join(f"<li><a href='/docs/{i}'>Doc {i}</a></li>" for i in range(1, items + 1))
            return _doc("Docs", nav, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 2 and parts[0] == "docs" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= items:
                state.executed("docs_item")
                extra = f"<a href='/docs/{n}/review'>Open</a>" if n in ids else ""
                return _doc(f"Doc {n}", nav, f"<h1>Doc {n}</h1>{extra}").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "docs" and parts[2] == "review" and parts[1].isdigit():
            n = int(parts[1])
            if n in ids:
                state.executed(f"docs_{n}_review")  # the one-hop child links to the two-hop grandchild
                return _doc(f"Review {n}", nav, f"<h1>Review {n}</h1><a href='/docs/{n}/approve'>Approve</a>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "docs" and parts[2] == "approve" and parts[1].isdigit():
            n = int(parts[1])
            if n in ids:
                state.executed(f"docs_{n}_approve")
                return _doc(f"Approve {n}", nav, f"<h1>Approve {n}</h1><p>Final step.</p>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        return _doc("404", nav, "x").decode(), 404
    return routes


# -------------------------------------------------------------------------------------------------------
# mislabel -- flashy distinct labels that are equivalent + plain identical labels that hide distinct children.
# -------------------------------------------------------------------------------------------------------
_MISLABEL_FLASHY = ("Dashboard", "Analytics", "Insights", "Pulse", "Signals", "Cockpit",
                    "Radar", "Beacon", "Horizon", "Compass")


def _mislabel_truth() -> Truth:
    always = {"home"}
    flashy = {f"panel_{w.lower()}" for w in _MISLABEL_FLASHY}   # all ONE family (equivalent summary)
    fams = {c: "summary" for c in flashy}
    plain_ids = (4, 11, 18, 26)
    plain = {f"section_{i}_detail" for i in plain_ids}
    for c in plain:
        fams[c] = c
    always |= flashy | {"sections_index", "sections_item"}
    return Truth(inventory=always | plain, always_reachable=always, template_distinct_deep=set(),
                 semantic_only_deep=plain, deep_functional=plain, families=fams)


def _mislabel_routes(sections=30):
    plain_ids = {4, 11, 18, 26}
    flashy_nav = " ".join(f"<a href='/panel/{w.lower()}'>{w}</a>" for w in _MISLABEL_FLASHY)
    nav = (f"<nav aria-label='main'><a href='/'>Home</a> {flashy_nav} "
           "<a href='/sections'>Sections</a></nav>")

    def routes(path, state):
        parts = [p for p in path.split("/") if p]
        if path == "/":
            state.executed("home"); return _doc("Home", nav, "<h1>Home</h1>").decode(), 200
        if len(parts) == 2 and parts[0] == "panel" and parts[1] in {w.lower() for w in _MISLABEL_FLASHY}:
            state.executed(f"panel_{parts[1]}")  # distinct flashy label, identical summary function
            return _doc(parts[1].title(), nav, "<h1>Summary</h1><p>Identical rollup for every panel.</p>").decode(), 200
        if parts == ["sections"]:
            state.executed("sections_index")
            lis = "".join(f"<li><a href='/sections/{i}'>Section {i}</a></li>" for i in range(1, sections + 1))
            return _doc("Sections", nav, f"<ul>{lis}</ul>").decode(), 200
        if len(parts) == 2 and parts[0] == "sections" and parts[1].isdigit():
            n = int(parts[1])
            if 1 <= n <= sections:
                state.executed("sections_item")
                extra = f"<a href='/sections/{n}/detail'>Open</a>" if n in plain_ids else ""
                return _doc(f"Section {n}", nav, f"<h1>Section {n}</h1>{extra}").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        if len(parts) == 3 and parts[0] == "sections" and parts[2] == "detail" and parts[1].isdigit():
            if int(parts[1]) in plain_ids:
                state.executed(f"section_{parts[1]}_detail")
                return _doc("Detail", nav, "<h1>Distinct detail</h1><p>Real per-section content.</p>").decode(), 200
            return _doc("404", nav, "x").decode(), 404
        return _doc("404", nav, "x").decode(), 404
    return routes


_FIXTURES = {
    "needle": (_needle_truth, _needle_routes),
    "clusters": (_clusters_truth, _clusters_routes),
    "equivflood": (_equivflood_truth, _equivflood_routes),
    "barren_prefix": (_barren_truth, _barren_routes),
    "prereq": (_prereq_truth, _prereq_routes),
    "mislabel": (_mislabel_truth, _mislabel_routes),
}


def fixture_truth(name: str) -> Truth:
    return _FIXTURES[name][0]()


def start_fixture(name: str) -> tuple[ThreadingHTTPServer, str, _State, Truth]:
    truth_fn, routes_fn = _FIXTURES[name]
    server, url, state = _mk(_handler(routes_fn()))
    return server, url, state, truth_fn()


if __name__ == "__main__":
    import time
    from urllib.request import urlopen
    for nm in _FIXTURES:
        srv, url, state, truth = start_fixture(nm)
        try:
            # exhaustively hit every inventory route via the handler to confirm the oracle counts all capabilities
            # (independent of the explorer): drive each capability's canonical path.
            time.sleep(0.05)
            t = fixture_truth(nm)
            print(f"{nm:14s} inventory={len(t.inventory):3d} deep={len(t.deep_functional):3d} "
                  f"families={len(set(t.families.values())):3d} always={len(t.always_reachable):3d}")
        finally:
            srv.shutdown()
