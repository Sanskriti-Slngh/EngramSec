"""Cycle-5 Phase-2/3: is pre-decision prediction even possible, and a reproducible dataset.

At the probe-decision point for a structural class (sibling instances collapsed to one signature), Agent 1
knows ONLY pre-decision evidence. This builds, per class, the features observable BEFORE probing and the
independently-measured marginal functionality from probing -- WITHOUT using any post-decision evidence as a
feature. It also tags IMPOSSIBILITY CONTROLS: classes whose siblings are observationally identical pre-probe
(uniform label, generic route) so no pre-decision signal can exist -- a predictor must not claim power there.

Pre-decision features (all computable from the index page + exploration history, never the child pages):
  label_token            instance-normalised class label (e.g. "record {instance}", "release {instance}")
  label_len, label_words generic lexical shape of the label
  sibling_count          how many instances collapsed into the class
  route_depth            path segments in the class route pattern
  label_variance         distinct normalised sibling labels / sibling_count  (1.0 = all identical)
  rep_bore_child         did the FIRST visited representative expose a descending child? (pre "probe-more")
  ctx_token              instance-normalised heading/title of the index page the class lives on
Target (independently measured from the known dev functionality graph, NOT a benchmark label):
  marginal_families      distinct operation-families reachable by probing the class's instances
  marginal_caps          distinct deep capabilities reachable
  probe_cost             sibling_count (instances that must be visited to exhaust the class)
  worth_probing          marginal_families > 0           (the learnable class-level target)

A class is an IMPOSSIBILITY CONTROL when label_variance == 1.0 (identical sibling labels) AND rep_bore_child is
False (the representative gave no positive evidence): nothing observable separates a distinct from a barren
instance, so any predictor should be at chance on which siblings / whether to keep probing.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

from agent1.graph.state import normalize_instance_text, route_pattern

ROOT = Path(__file__).resolve().parents[1]

# dev applications grouped by FAMILY (held-out split is by family, never by page)
FAMILIES = {
    "semantic": ["twins", "synonyms", "homonyms", "nested", "vocab"],
    "stress": ["needle", "clusters", "equivflood", "barren_prefix", "prereq", "mislabel"],
    "breadth": ["breadth_starved_lab"],
    "transfer": ["warehouse", "portal"],
}

_A = re.compile(r"<a\s+[^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>", re.I | re.S)
_H = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


def _load(fixture: str):
    if fixture == "breadth_starved_lab":
        from development_apps import breadth_starved_lab as M
        server, url, state = M.start_breadth_starved_lab()
        class T:
            deep_functional = set(M.DEEP_FUNCTIONAL)
            families = {c: c for c in M.DEEP_FUNCTIONAL}
        return server, url, state, T()
    from development_apps import semantic_fixtures as SF, equiv_stress as ESt, equiv_transfer as ETr
    for mod in (SF, ESt, ETr):
        if fixture in mod._FIXTURES:
            return mod.start_fixture(fixture)
    raise SystemExit(f"unknown fixture {fixture}")


def _get(base: str, path: str) -> str:
    try:
        with urlopen(base.rstrip("/") + path, timeout=5) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _links(html: str):
    out = []
    for href, inner in _A.findall(html):
        label = _TAG.sub("", inner).strip()
        out.append((href, label))
    return out


@dataclass
class ClassRow:
    fixture: str
    family: str
    label_token: str
    ctx_token: str
    sibling_count: int
    route_depth: int
    label_len: int
    label_words: int
    label_variance: float
    rep_bore_child: bool
    marginal_families: int
    marginal_caps: int
    probe_cost: int
    worth_probing: bool
    impossibility_control: bool


def _crawl_index_pages(base: str):
    """BFS one level from the entry, collecting (page_url, html). We only need the INDEX pages that bear the
    instance-sibling classes (the pre-decision context), never the per-instance child pages."""
    seen = {"/"}
    pages = [("/", _get(base, "/"))]
    frontier = []
    for href, _ in _links(pages[0][1]):
        p = urlsplit(href).path
        if p and p not in seen:
            seen.add(p); frontier.append(p)
    for p in frontier:
        html = _get(base, p)
        pages.append((p, html))
    return pages


def build_rows(fixture: str) -> list[ClassRow]:
    server, url, state, truth = _load(fixture)
    family = next(f for f, fs in FAMILIES.items() if fixture in fs)
    deep = set(truth.deep_functional)
    fams = getattr(truth, "families", {})
    rows: list[ClassRow] = []
    try:
        pages = _crawl_index_pages(url)
        # group links on each page into instance-classes by (normalised label, route pattern)
        for page_path, html in pages:
            ctx_h = _H.search(html)
            ctx_token = normalize_instance_text(_TAG.sub("", ctx_h.group(1)).strip()) if ctx_h else ""
            groups: dict[tuple, list[tuple]] = {}
            for href, label in _links(html):
                tgt = urlsplit(href).path
                rp = route_pattern(tgt).split("?")[0]
                if "{instance}" not in rp:
                    continue  # not an instance-template link
                key = (normalize_instance_text(label), rp)
                groups.setdefault(key, []).append((tgt, label))
            for (lab, rp), members in groups.items():
                if len(members) < 2:
                    continue  # not a collapse class (singletons carry their own distinct label signal)
                # label_variance: distinct RAW labels / members (1.0 == all identical after instance-norm is
                # the collapse condition; here measure if the raw sibling texts vary beyond the id)
                raw_norm = {normalize_instance_text(l) for _, l in members}
                label_variance = 1.0 if len(raw_norm) == 1 else len(raw_norm) / len(members)
                # rep_bore_child: visit ONE representative (the first) and see if it exposes a descending child.
                rep_tgt = members[0][0]
                rep_html = _get(url, rep_tgt)
                rep_route = route_pattern(rep_tgt).split("?")[0]
                rep_bore = any("{instance}" in route_pattern(urlsplit(h).path).split("?")[0]
                               and route_pattern(urlsplit(h).path).split("?")[0].startswith(rep_route + "/")
                               for h, _ in _links(rep_html)) or \
                           any(urlsplit(h).path.startswith(rep_tgt.rstrip("/") + "/") for h, _ in _links(rep_html))
                # marginal functionality: INDEPENDENTLY MEASURED by exhaustively GET-probing the whole class
                # (visit every sibling, follow descending children up to 2 hops) and reading which DEEP caps
                # actually executed via the server state -- never a label lookup. Snapshot the baseline first.
                before = set(state.snapshot().get("functions", {}))
                for sib_tgt, _ in members:
                    sib_html = _get(url, sib_tgt)
                    sib_route = sib_tgt.rstrip("/")
                    for h1, _ in _links(sib_html):
                        c1 = urlsplit(h1).path
                        if not c1.startswith(sib_route + "/"):
                            continue
                        child_html = _get(url, c1)                    # hop 1 (e.g. ledger / form / review)
                        for h2, _ in _links(child_html):              # hop 2 (e.g. review -> approve)
                            c2 = urlsplit(h2).path
                            if c2.startswith(c1.rstrip("/") + "/"):
                                _get(url, c2)
                after = set(state.snapshot().get("functions", {}))
                reach = (after - before) & deep
                marg_fams = len({fams.get(c, c) for c in reach})
                rows.append(ClassRow(
                    fixture=fixture, family=family, label_token=lab, ctx_token=ctx_token,
                    sibling_count=len(members), route_depth=rp.strip("/").count("/") + 1,
                    label_len=len(lab), label_words=len(lab.split()),
                    label_variance=round(label_variance, 3), rep_bore_child=bool(rep_bore),
                    marginal_families=marg_fams, marginal_caps=len(reach), probe_cost=len(members),
                    worth_probing=marg_fams > 0,
                    impossibility_control=(label_variance == 1.0 and not rep_bore),
                ))
    finally:
        server.shutdown()
    return rows


def main() -> None:
    out = ROOT / "scratchpad" / "c5" / "dataset.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict] = []
    for family, fixtures in FAMILIES.items():
        for fx in fixtures:
            for r in build_rows(fx):
                all_rows.append(asdict(r))
    out.write_text(json.dumps(all_rows, indent=1))
    # summary
    print(f"{'fixture':16s} {'label':16s} {'sib':>3s} {'var':>4s} {'rep':>3s} {'m_fam':>5s} {'worth':>5s} {'IMPOSS':>6s}")
    for r in all_rows:
        print(f"{r['fixture']:16s} {r['label_token'][:16]:16s} {r['sibling_count']:3d} {r['label_variance']:4.2f} "
              f"{'Y' if r['rep_bore_child'] else '-':>3s} {r['marginal_families']:5d} "
              f"{'Y' if r['worth_probing'] else '-':>5s} {'CTRL' if r['impossibility_control'] else '-':>6s}")
    n = len(all_rows); nimp = sum(r["impossibility_control"] for r in all_rows)
    print(f"\n{n} classes; {nimp} impossibility controls; wrote {out}")


if __name__ == "__main__":
    main()
