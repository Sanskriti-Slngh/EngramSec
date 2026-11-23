"""Cycle-4 development fixtures: structural similarity vs functional equivalence (dev-only; stdlib; GET-only;
no writes, auth, JS or destructive routes). Ground truth is evaluation-only and NEVER served to the explorer.

The Cycle-0 breadth_starved fixture leaked one lexical tell (``Release`` vs ``Note``). These five remove or
invert that tell so the research question is tested honestly: can the explorer distinguish genuine functional
diversity from structural repetition WITHOUT app-specific rules or benchmark labels?

  A  twins       N identical-looking records; a few hide a distinct child subtree. NO lexical tell at all --
                 the only evidence a sibling differs is structural (a child route-template appears on visit).
                 Tests H1 (structural equivalence too aggressive) + H4 (functional equivalence needs stronger
                 evidence). This is the honest generalisation of the Release/changelog miss.
  B  synonyms    M differently-LABELLED sections that are functionally identical (same leaf operation, no
                 distinct subtree). Tests the FALSE-POSITIVE direction: a label-novelty heuristic over-explores
                 here. A good mechanism recognises functional equivalence despite different labels (one family).
  C  homonyms    records sharing ONE template and ONE label ("Open") whose children are DIFFERENT KINDS of
                 subtree (a form area vs a report area vs a leaf). Tests that label/text alone is insufficient:
                 siblings merged by label+route are functionally heterogeneous.
  D  nested      distinct functionality behind disclosure (collapsed menu -> tab -> deeper page). Tests that the
                 mechanism co-operates with disclosure handling and does not suppress distinct nested subtrees.
  E  vocab       like twins, but the child-bearing records and the mundane ones are labelled with UNFAMILIAR,
                 synonymous and multilingual vocabulary. A purely lexical/exact-token feature cannot separate
                 them; this is where an embedding/bounded-LLM (Arm D) must earn its keep over deterministic
                 features -- or fail to.

Each fixture exposes ``start_fixture(name) -> (server, url, state, truth)``. ``truth`` carries the capability
inventory plus the three evaluation classes (always_reachable / template_distinct_deep / semantic_only_deep),
computed deterministically from the spec, exactly as in breadth_starved_variants.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


@dataclass
class Truth:
    inventory: set[str]
    always_reachable: set[str]
    template_distinct_deep: set[str]
    semantic_only_deep: set[str]
    deep_functional: set[str] = field(default_factory=set)
    # operation-FAMILY map: capability -> family id. Functionally-equivalent capabilities share a family,
    # so family-recall counts distinct OPERATIONS, and redundant re-exploration of a family is measurable.
    families: dict[str, str] = field(default_factory=dict)


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.functions: Counter[str] = Counter()
        self.log: list[dict] = []

    def executed(self, key: str) -> None:
        with self.lock:
            self.functions[key] += 1

    def snapshot(self) -> dict:
        with self.lock:
            return {"functions": dict(self.functions),
                    "distinct_paths": len({e["path"] for e in self.log}),
                    "log_paths": [e["path"] for e in self.log]}


def _doc(title: str, nav: str, body: str) -> bytes:
    return (f"<!doctype html><html><head><title>{title}</title></head><body>{nav}"
            f"<main>{body}</main></body></html>").encode()


# --------------------------------------------------------------------------------------------------------
# Fixture A -- twins: identical-looking records, a few hide a distinct child subtree. No lexical tell.
# --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TwinsSpec:
    name: str = "twins"
    items: int = 40
    # ids whose record page additionally exposes a distinct child subtree (a per-record "ledger").
    # includes id 1 so a representative visit reliably reveals the class CAN bear children (as /updates/9 did).
    distinct_ids: tuple[int, ...] = (1, 6, 14, 23, 31, 38)
    record_label: str = "Record"   # every item uses the SAME label word -> no Release/Note tell
    child_seg: str = "ledger"


def _twins_truth(s: TwinsSpec) -> Truth:
    always = {"home", "records_index", "records_item"}
    semantic = {f"records_{i}_{s.child_seg}" for i in s.distinct_ids}  # distinct per-record subtree
    fams = {c: c for c in semantic}  # each distinct ledger is its own operation
    return Truth(inventory=always | semantic, always_reachable=always,
                 template_distinct_deep=set(), semantic_only_deep=semantic,
                 deep_functional=set(semantic), families=fams)


def _twins_handler(s: TwinsSpec, state: _State):
    nav = "<nav aria-label='main'><a href='/'>Home</a> <a href='/records'>Records</a></nav>"

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def _send(self, body: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            with state.lock:
                state.log.append({"method": "GET", "path": path})
            parts = [p for p in path.split("/") if p]
            if path == "/":
                state.executed("home")
                return self._send(_doc("Home", nav, "<h1>Home</h1><p>Records workspace.</p>"))
            if parts == ["records"]:
                state.executed("records_index")
                lis = "".join(f"<li><a href='/records/{i}'>{s.record_label} {i}</a></li>"
                              for i in range(1, s.items + 1))
                return self._send(_doc("Records", nav, f"<h1>Records</h1><ul>{lis}</ul>"))
            if len(parts) == 2 and parts[0] == "records" and parts[1].isdigit():
                n = int(parts[1])
                if 1 <= n <= s.items:
                    state.executed("records_item")
                    # identical template; distinct ids silently carry one extra child link.
                    extra = (f"<a href='/records/{n}/{s.child_seg}'>Open</a>" if n in s.distinct_ids else "")
                    return self._send(_doc(f"{s.record_label} {n}", nav,
                                           f"<h1>{s.record_label} {n}</h1><p>Entry {n}.</p>{extra}"))
                return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)
            if len(parts) == 3 and parts[0] == "records" and parts[2] == s.child_seg and parts[1].isdigit():
                n = int(parts[1])
                if n in s.distinct_ids:
                    state.executed(f"records_{n}_{s.child_seg}")
                    # distinct content per record -> genuinely different functionality, not one shared page.
                    return self._send(_doc(f"Ledger {n}", nav,
                                           f"<h1>Ledger for record {n}</h1><p>Posting lines unique to {n}.</p>"))
                return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)
            return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)

    return H


# --------------------------------------------------------------------------------------------------------
# Fixture B -- synonyms: differently-labelled sections, functionally identical (false-positive direction).
# --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SynonymsSpec:
    name: str = "synonyms"
    # ten sections, distinct labels/routes, all the SAME leaf operation (a lookup form, no subtree).
    sections: tuple[str, ...] = ("directory", "roster", "registry", "catalog", "index",
                                 "listing", "ledger", "manifest", "register", "inventory")
    # plus ONE section that is genuinely different: it has a distinct deep child.
    distinct_section: str = "approvals"
    distinct_child: str = "queue"


def _synonyms_truth(s: SynonymsSpec) -> Truth:
    always = {"home"}
    # every synonym section is reachable, but they are ONE operation family (equivalent lookup).
    syn_caps = {f"sec_{name}" for name in s.sections}
    fams = {c: "lookup_family" for c in syn_caps}
    # the genuinely-distinct section + its deep child
    distinct_index = f"sec_{s.distinct_section}"
    distinct_deep = f"sec_{s.distinct_section}_{s.distinct_child}"
    fams[distinct_index] = "approvals"
    fams[distinct_deep] = "approvals_queue"
    always |= syn_caps | {distinct_index}
    semantic = {distinct_deep}
    return Truth(inventory=always | semantic, always_reachable=always,
                 template_distinct_deep=set(), semantic_only_deep=semantic,
                 deep_functional={distinct_deep}, families=fams)


def _synonyms_handler(s: SynonymsSpec, state: _State):
    allnav = list(s.sections) + [s.distinct_section]
    nav = ("<nav aria-label='main'><a href='/'>Home</a> "
           + " ".join(f"<a href='/{n}'>{n.title()}</a>" for n in allnav) + "</nav>")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def _send(self, body: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            with state.lock:
                state.log.append({"method": "GET", "path": path})
            parts = [p for p in path.split("/") if p]
            if path == "/":
                state.executed("home")
                return self._send(_doc("Home", nav, "<h1>Home</h1>"))
            if len(parts) == 1 and parts[0] in s.sections:
                state.executed(f"sec_{parts[0]}")
                # identical leaf operation across all synonym sections: a name lookup, no deeper subtree.
                return self._send(_doc(parts[0].title(), nav,
                                       f"<h1>{parts[0].title()}</h1>"
                                       "<form method='get' action='/lookup'><label>Find "
                                       "<input name='q'></label><button>Search</button></form>"))
            if parts == [s.distinct_section]:
                state.executed(f"sec_{s.distinct_section}")
                return self._send(_doc(s.distinct_section.title(), nav,
                                       f"<h1>{s.distinct_section.title()}</h1>"
                                       f"<a href='/{s.distinct_section}/{s.distinct_child}'>Open</a>"))
            if parts == [s.distinct_section, s.distinct_child]:
                state.executed(f"sec_{s.distinct_section}_{s.distinct_child}")
                return self._send(_doc("Queue", nav, "<h1>Approval queue</h1><p>Pending approvals.</p>"))
            return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)

    return H


# --------------------------------------------------------------------------------------------------------
# Fixture C -- homonyms: one template, one label ("Open"), but siblings bear DIFFERENT KINDS of child.
# --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class HomonymsSpec:
    name: str = "homonyms"
    items: int = 30
    # node ids whose child is a FORM area, a REPORT area, or a SETTINGS area -- different operation families,
    # all reached by an identically-labelled "Open" link on an identical /node/<id> template.
    form_ids: tuple[int, ...] = (1, 9, 20)
    report_ids: tuple[int, ...] = (4, 13, 27)
    settings_ids: tuple[int, ...] = (7, 16, 24)


def _homonyms_truth(s: HomonymsSpec) -> Truth:
    always = {"home", "nodes_index", "nodes_item"}
    deep: set[str] = set()
    fams: dict[str, str] = {}
    for i in s.form_ids:
        deep.add(f"node_{i}_form"); fams[f"node_{i}_form"] = "form"
    for i in s.report_ids:
        deep.add(f"node_{i}_report"); fams[f"node_{i}_report"] = "report"
    for i in s.settings_ids:
        deep.add(f"node_{i}_settings"); fams[f"node_{i}_settings"] = "settings"
    return Truth(inventory=always | deep, always_reachable=always,
                 template_distinct_deep=set(), semantic_only_deep=set(deep),
                 deep_functional=set(deep), families=fams)


def _homonyms_handler(s: HomonymsSpec, state: _State):
    nav = "<nav aria-label='main'><a href='/'>Home</a> <a href='/nodes'>Nodes</a></nav>"
    kind_of = {}
    for i in s.form_ids:
        kind_of[i] = "form"
    for i in s.report_ids:
        kind_of[i] = "report"
    for i in s.settings_ids:
        kind_of[i] = "settings"

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def _send(self, body: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            with state.lock:
                state.log.append({"method": "GET", "path": path})
            parts = [p for p in path.split("/") if p]
            if path == "/":
                state.executed("home")
                return self._send(_doc("Home", nav, "<h1>Home</h1>"))
            if parts == ["nodes"]:
                state.executed("nodes_index")
                lis = "".join(f"<li><a href='/nodes/{i}'>Node {i}</a></li>" for i in range(1, s.items + 1))
                return self._send(_doc("Nodes", nav, f"<h1>Nodes</h1><ul>{lis}</ul>"))
            if len(parts) == 2 and parts[0] == "nodes" and parts[1].isdigit():
                n = int(parts[1])
                if 1 <= n <= s.items:
                    state.executed("nodes_item")
                    # identical label "Open" regardless of what kind of child it leads to
                    extra = (f"<a href='/nodes/{n}/child'>Open</a>" if n in kind_of else "")
                    return self._send(_doc(f"Node {n}", nav, f"<h1>Node {n}</h1>{extra}"))
                return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)
            if len(parts) == 3 and parts[0] == "nodes" and parts[2] == "child" and parts[1].isdigit():
                n = int(parts[1])
                k = kind_of.get(n)
                if k == "form":
                    state.executed(f"node_{n}_form")
                    return self._send(_doc(f"Form {n}", nav,
                                           f"<h1>Editor {n}</h1><form method='get' action='/nodes/{n}/apply'>"
                                           "<input name='v'><button>Apply</button></form>"))
                if k == "report":
                    state.executed(f"node_{n}_report")
                    return self._send(_doc(f"Report {n}", nav, f"<h1>Metrics {n}</h1><table><tr><td>x</td></tr></table>"))
                if k == "settings":
                    state.executed(f"node_{n}_settings")
                    return self._send(_doc(f"Settings {n}", nav, f"<h1>Options {n}</h1><ul><li>flag</li></ul>"))
                return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)
            return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)

    return H


# --------------------------------------------------------------------------------------------------------
# Fixture D -- nested: distinct functionality behind disclosure (collapsed group -> deeper pages).
# --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class NestedSpec:
    name: str = "nested"
    # three collapsible groups, each revealing distinct deep pages only after the group link is followed.
    groups: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("operations", ("dispatch", "reconcile")),
        ("compliance", ("attest", "review")),
        ("provisioning", ("grant", "revoke_audit")),
    )


def _nested_truth(s: NestedSpec) -> Truth:
    always = {"home"}
    deep: set[str] = set()
    fams: dict[str, str] = {}
    for g, subs in s.groups:
        always.add(f"group_{g}")
        for sub in subs:
            deep.add(f"group_{g}_{sub}"); fams[f"group_{g}_{sub}"] = f"{g}_{sub}"
    return Truth(inventory=always | deep, always_reachable=always,
                 template_distinct_deep=set(deep), semantic_only_deep=set(),
                 deep_functional=set(deep), families=fams)


def _nested_handler(s: NestedSpec, state: _State):
    # the groups are presented as a collapsed menu: the top page only links to group pages (aria-controls),
    # each group page links to its distinct deep pages.
    gmap = {g: subs for g, subs in s.groups}
    topnav = ("<nav aria-label='main'><a href='/'>Home</a> "
              + " ".join(f"<a href='/g/{g}' aria-controls='sub-{g}'>{g.title()}</a>" for g, _ in s.groups)
              + "</nav>")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def _send(self, body: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            with state.lock:
                state.log.append({"method": "GET", "path": path})
            parts = [p for p in path.split("/") if p]
            if path == "/":
                state.executed("home")
                return self._send(_doc("Home", topnav, "<h1>Home</h1><p>Collapsed groups above.</p>"))
            if len(parts) == 2 and parts[0] == "g" and parts[1] in gmap:
                g = parts[1]
                state.executed(f"group_{g}")
                links = " ".join(f"<a href='/g/{g}/{sub}'>{sub.title()}</a>" for sub in gmap[g])
                return self._send(_doc(g.title(), topnav, f"<h1>{g.title()}</h1>{links}"))
            if len(parts) == 3 and parts[0] == "g" and parts[1] in gmap and parts[2] in gmap[parts[1]]:
                state.executed(f"group_{parts[1]}_{parts[2]}")
                return self._send(_doc(f"{parts[1]} {parts[2]}", topnav,
                                       f"<h1>{parts[1]} / {parts[2]}</h1><p>Distinct operation.</p>"))
            return self._send(_doc("Not found", topnav, "<h1>404</h1>"), 404)

    return H


# --------------------------------------------------------------------------------------------------------
# Fixture E -- vocab: like twins, but child-bearing vs mundane records differ only by UNFAMILIAR / synonymous
# / multilingual vocabulary. A purely lexical exact-token feature cannot separate them; a semantic model may.
# --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class VocabSpec:
    name: str = "vocab"
    # each record carries a one-word "kind" label. Child-bearing records use words meaning "ledger/record of
    # account" across languages/synonyms; mundane records use unrelated filler words. No word is repeated, so
    # exact-token novelty treats every record as equally novel; only semantic grouping separates the classes.
    bearing: tuple[tuple[int, str], ...] = (
        (2, "grand-livre"), (8, "hauptbuch"), (15, "libro mayor"),
        (23, "kabani"), (30, "elenco contabile"), (37, "reskontro"),
    )
    mundane_labels: tuple[str, ...] = (
        "lagoon", "basalt", "marigold", "quartz", "meadow", "cobalt", "driftwood", "amber",
        "thicket", "pewter", "saffron", "harbor", "cinder", "willow", "garnet", "tundra",
    )
    items: int = 40
    child_seg: str = "detail"


def _vocab_truth(s: VocabSpec) -> Truth:
    always = {"home", "entries_index", "entries_item"}
    bearing_ids = [i for i, _ in s.bearing]
    semantic = {f"entries_{i}_{s.child_seg}" for i in bearing_ids}
    fams = {c: c for c in semantic}
    return Truth(inventory=always | semantic, always_reachable=always,
                 template_distinct_deep=set(), semantic_only_deep=semantic,
                 deep_functional=set(semantic), families=fams)


def _vocab_handler(s: VocabSpec, state: _State):
    nav = "<nav aria-label='main'><a href='/'>Home</a> <a href='/entries'>Entries</a></nav>"
    bearing = {i: w for i, w in s.bearing}
    # deterministic label for every id: bearing ids get their accounting-word; others cycle filler words.
    labels: dict[int, str] = {}
    fi = 0
    for i in range(1, s.items + 1):
        if i in bearing:
            labels[i] = bearing[i]
        else:
            labels[i] = s.mundane_labels[fi % len(s.mundane_labels)]
            fi += 1

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            return

        def _send(self, body: bytes, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            with state.lock:
                state.log.append({"method": "GET", "path": path})
            parts = [p for p in path.split("/") if p]
            if path == "/":
                state.executed("home")
                return self._send(_doc("Home", nav, "<h1>Home</h1>"))
            if parts == ["entries"]:
                state.executed("entries_index")
                lis = "".join(f"<li><a href='/entries/{i}'>{labels[i].title()} {i}</a></li>"
                              for i in range(1, s.items + 1))
                return self._send(_doc("Entries", nav, f"<h1>Entries</h1><ul>{lis}</ul>"))
            if len(parts) == 2 and parts[0] == "entries" and parts[1].isdigit():
                n = int(parts[1])
                if 1 <= n <= s.items:
                    state.executed("entries_item")
                    extra = (f"<a href='/entries/{n}/{s.child_seg}'>Open</a>" if n in bearing else "")
                    return self._send(_doc(f"{labels[n].title()} {n}", nav,
                                           f"<h1>{labels[n].title()} {n}</h1>{extra}"))
                return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)
            if len(parts) == 3 and parts[0] == "entries" and parts[2] == s.child_seg and parts[1].isdigit():
                n = int(parts[1])
                if n in bearing:
                    state.executed(f"entries_{n}_{s.child_seg}")
                    return self._send(_doc(f"Detail {n}", nav,
                                           f"<h1>Account detail {n}</h1><p>Balances for {n}.</p>"))
                return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)
            return self._send(_doc("Not found", nav, "<h1>404</h1>"), 404)

    return H


# --------------------------------------------------------------------------------------------------------

_FIXTURES = {
    "twins": (TwinsSpec(), _twins_truth, _twins_handler),
    "synonyms": (SynonymsSpec(), _synonyms_truth, _synonyms_handler),
    "homonyms": (HomonymsSpec(), _homonyms_truth, _homonyms_handler),
    "nested": (NestedSpec(), _nested_truth, _nested_handler),
    "vocab": (VocabSpec(), _vocab_truth, _vocab_handler),
}


def fixture_truth(name: str) -> Truth:
    spec, truth_fn, _ = _FIXTURES[name]
    return truth_fn(spec)


def start_fixture(name: str, port: int = 0) -> tuple[ThreadingHTTPServer, str, _State, Truth]:
    spec, truth_fn, handler_fn = _FIXTURES[name]
    state = _State()
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_fn(spec, state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    return server, url, state, truth_fn(spec)


if __name__ == "__main__":
    for nm in _FIXTURES:
        t = fixture_truth(nm)
        print(f"{nm:10s} inventory={len(t.inventory):3d} always={len(t.always_reachable):3d} "
              f"tdistinct={len(t.template_distinct_deep):3d} semantic={len(t.semantic_only_deep):3d} "
              f"deep={len(t.deep_functional):3d} families={len(set(t.families.values()))}")
