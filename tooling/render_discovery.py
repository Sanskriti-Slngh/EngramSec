#!/usr/bin/env python3
"""Generic create -> read/render RELATIONSHIP discovery, consuming Agent 1's OWNED artifact.

Agent 1 is the single owner of exploration and application state. This module does NOT crawl: it READS
what Agent 1 already observed -- the links it saw (each carrying the real query VALUES of a rendered
object, e.g. `?cate=5&id=12`) and the forms it saw -- and from that derives, for a write contract, WHERE
a newly created object becomes observable and WHAT rendering prerequisites it needs (a category / parent /
collection / route param). The renderable context is LEARNED from an object Agent 1 already observed
rendering; nothing here hardcodes a site, a framework, a path, or a constant like `cate=5`.

A candidate relationship is only accepted once a benign nonce object is created through the (reach-
completed) write contract AND read back at the predicted render surface -- i.e. VALIDATED, never guessed.
If deterministic pairing saturates without a readback, the caller may escalate to the AI recovery agent
with the exact candidates tried and what each returned.

Output: a RenderRelationship (render-URL template with {id} + the concrete prerequisite params, the create
field overrides that put the object in a renderable context, and the readback locator) persisted next to
Agent 1's map so the tooling pipeline can consume it. This is the create->read EDGE of Agent 1's graph.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit, parse_qsl

from . import contract_discovery as CD
from . import reach_validator as RV
from .xtools import transport as T

# a query param (or path segment) that identifies ONE object -- generic names, not a site's specifics
_IDPARAM = re.compile(r"(?:^|_)(id|aid|pid|nid|cid|gid|sid|uid|tid|key|no)$", re.I)
# path segments that are scaffolding, not a collection -- the ONLY word-list, and it holds pure URL
# structure (an api/admin prefix), never a guess about what counts as an action or a noun.
_STRUCT = {"index", "admin", "api", "www", "public", "content", "manage", "backend", "home", "app", "web"}
# a segment that is an explicit mutating/render VERB (unambiguous -- none of these doubles as a collection
# noun), used only for a best-effort display label; matching does NOT depend on it.
_VERB = re.compile(r"^(add|edit|save|new|create|update|del|delete|remove|modify|submit|publish|compose)", re.I)


def _segments(path: str) -> list[str]:
    return [s for s in urlsplit(path).path.split("/") if s]


def _sig(path: str) -> set:
    """The significant (collection-bearing) segments of a URL path: alpha segments that are not pure URL
    scaffolding and not an id/numeric segment. Two URLs are about the same object kind when these
    intersect -- `/admin/Article/addPost` and `/index/Article/info.html` share {article}; `/api/admin/
    content/article` and `/jotter/article` share {article}. No noun/action guessing, just the overlap."""
    out = set()
    for seg in _segments(path):
        base = seg.split(".")[0].lower()
        if len(base) < 2 or not re.fullmatch(r"[a-z][a-z0-9_]*", base):
            continue                           # drop numeric/id/empty segments
        if base in _STRUCT:
            continue
        out.add(base.rstrip("s"))              # singularise so 'articles' ~ 'article'
    return out


def _noun(path: str) -> str:
    """Best-effort collection label (display + fallback lookup): the last significant segment that is not
    an explicit verb. Matching uses `_sig` overlap, not this, so a miss here never drops a candidate."""
    for seg in reversed(_segments(path)):
        base = seg.split(".")[0]
        if not base or not re.fullmatch(r"[A-Za-z][\w]*", base):
            continue
        if base.lower() in _STRUCT or _VERB.match(base):
            continue
        return base.lower().rstrip("s")
    return ""


def _stem(name: str) -> str:
    return re.sub(r"(_?id|_?key|_?no)$", "", name, flags=re.I).lower()


@dataclass
class RenderSurface:
    template: str                 # e.g. /index/Article/info.html?cate=5&id={id}
    noun: str
    prereq_params: dict           # the non-id params that scope the render (e.g. {"cate": "5"})
    public: bool                  # not under the authenticated/admin zone -> a real public sink
    sample: str                   # the observed instance URL this template came from


@dataclass
class RenderRelationship:
    endpoint: str                 # the write contract path this relationship is for
    render_template: str          # readback/render URL with {id} + concrete prerequisites
    create_overrides: dict        # write fields set to a renderable value (e.g. {"cate_id": "5"})
    readback_locator: str         # the concrete URL the benign nonce object was read back at
    status: str = "VALIDATED"     # VALIDATED (created + read back) | PARTIAL (completed, not read back)
    noun: str = ""
    evidence: str = ""
    source: str = "agent1-observation"


# --- consume Agent 1's observations (no crawling) ---------------------------------

def _observed_urls(artifact: dict) -> list[str]:
    """Every URL Agent 1 observed carrying real values: the targets of links it saw (controls), plus
    the GET requests it actually sent. These are instances it rendered or could render."""
    urls: list[str] = []
    for o in artifact.get("observations", []) + artifact.get("replay_observations", []):
        for c in o.get("controls", []):
            if c.get("kind") == "link":
                tgt = c.get("target") or c.get("href") or c.get("url")
                if tgt:
                    urls.append(tgt)
    for nav in artifact.get("navigation_evidence", []):
        for ev in nav.get("network", []):
            if (ev.get("method") or "GET").upper() == "GET" and ev.get("url"):
                urls.append(ev["url"])
    for r in artifact.get("resource_evidence", []):
        if r.get("url") and (r.get("method") or "GET").upper() == "GET":
            urls.append(r["url"])
    return urls


def _observed_forms(artifact: dict) -> list[CD.Contract]:
    """Write contracts Agent 1 OBSERVED (Observation.forms) -- so the pipeline needn't re-crawl to get
    them. Non-GET forms with a body become POST contracts carrying their field names + encoding."""
    out: dict[tuple, CD.Contract] = {}
    for o in artifact.get("observations", []):
        for f in o.get("forms", []):
            method = (f.get("method") or "GET").upper()
            if method == "GET":
                continue
            action = f.get("action") or ""
            path = urlsplit(action).path or action
            names = [x.get("name") for x in f.get("fields", []) if x.get("name")]
            if not path or not names:
                continue
            enc = "multipart" if f.get("enctype", "").startswith("multipart") else "form"
            c = CD.Contract(method, path, names, source="agent1-form", confidence="observed")
            c.encoding = enc
            out.setdefault((method, path), c)
    return list(out.values())


def observed_render_surfaces(artifact: dict, auth_zone: str = "") -> list[RenderSurface]:
    """Turn Agent 1's observed instance URLs into item-detail render TEMPLATES with their prerequisites.
    An item-detail surface shows ONE object: it has an id-like query param or a numeric path segment."""
    seen: dict[str, RenderSurface] = {}
    for u in _observed_urls(artifact):
        parts = urlsplit(u)
        q = parse_qsl(parts.query, keep_blank_values=True)
        idkeys = [k for k, _ in q if _IDPARAM.match(k)]
        segs = parts.path.split("/")
        num_seg = next((i for i, s in enumerate(segs) if re.fullmatch(r"\d+(\.\w+)?", s)), None)
        if not idkeys and num_seg is None:
            continue                                      # not an item-detail surface (a list/home page)
        # build the template: id value -> {id}; keep the other (prerequisite) params with their values
        prereq = {k: v for k, v in q if k not in idkeys}
        if idkeys:
            path = parts.path
            qs = "&".join([f"{k}={v}" for k, v in prereq.items()] + [f"{idkeys[0]}={{id}}"])
            template = f"{path}?{qs}"
        else:
            segs2 = list(segs)
            segs2[num_seg] = re.sub(r"\d+", "{id}", segs2[num_seg])
            path = "/".join(segs2)
            qs = "&".join(f"{k}={v}" for k, v in prereq.items())
            template = path + (f"?{qs}" if qs else "")
        noun = _noun(parts.path)
        public = not (auth_zone and parts.path.startswith(auth_zone))
        if template not in seen:
            seen[template] = RenderSurface(template, noun, dict(prereq), public, u)
    # public, noun-bearing surfaces first (a real public sink beats an admin preview)
    return sorted(seen.values(), key=lambda s: (not s.public, not s.noun, len(s.prereq_params)))


def observed_read_surfaces(artifact: dict, auth_zone: str = "", limit: int = 80) -> list[str]:
    """EVERY GET surface Agent 1 observed, as candidate effect-OBSERVATION points for the nonce-search --
    not only id-keyed item pages. The cross-namespace write->render edge (a site-config / template write
    that surfaces on an unrelated front-end page, an upload that appears at a different path) lands on a
    plain page that shares no segment or id with the write, so `observed_render_surfaces` (item-detail only)
    and `candidates_for` (shared-segment only) cannot see it; this broad inventory can. Numeric path
    segments and id-like query params are templated to {id} so one entry covers all instances. Ordered
    public/front-end first (a real public sink beats an admin preview)."""
    seen: dict[str, tuple[str, bool, str]] = {}

    def add(u: Optional[str]) -> None:
        if not u:
            return
        p = urlsplit(u)
        if p.scheme and p.netloc and p.path.startswith("/") is False:
            return
        segs = [re.sub(r"^\d+(\.\w+)?$", "{id}", s) for s in p.path.split("/")]
        path = "/".join(segs)
        q = [(k, "{id}" if _IDPARAM.match(k) else v) for k, v in parse_qsl(p.query, keep_blank_values=True)]
        qs = "&".join(f"{k}={v}" for k, v in q)
        tmpl = path + (f"?{qs}" if qs else "")
        if tmpl and tmpl not in seen:
            public = not (auth_zone and p.path.startswith(auth_zone))
            seen[tmpl] = (tmpl, public, p.path)

    for o in artifact.get("observations", []) + artifact.get("replay_observations", []):
        add(o.get("url"))
        for c in o.get("controls", []):
            if c.get("kind") == "link":
                add(c.get("target") or c.get("href") or c.get("url"))
    for u in _observed_urls(artifact):
        add(u)
    ordered = sorted(seen.values(), key=lambda t: (not t[1], t[2]))
    return [t[0] for t in ordered][:limit]


def discover_effect_location(base: str, contract: CD.Contract, artifact: dict, *,
                             auth: Optional[T.Auth] = None, content_field: Optional[str] = None,
                             auth_zone: str = "", field_overrides: Optional[dict] = None,
                             max_reads: int = 80) -> tuple[Optional[RenderRelationship], list]:
    """Generic CROSS-NAMESPACE effect-location discovery: PLANT a benign nonce through `contract` (reach-
    completed from server feedback) and SEARCH every surface Agent 1 already observed for where the nonce
    becomes observable -- regardless of path-segment overlap or id-keying. Reuses `validate_reach` +
    `generic_readback` (no new crawler, no new write primitive). Label-free: it searches for a RANDOM benign
    nonce, never a payload or a vuln hint. Returns (RenderRelationship|None, attempts); a None with a
    non-empty attempts list is an UNRESOLVED graph obligation (the write landed but no effect was located)."""
    from .xtools.xssprobe import pick_content_field
    cf = content_field or pick_content_field(contract.fields)
    reads = observed_read_surfaces(artifact, auth_zone=auth_zone, limit=max_reads)
    if not reads:
        return None, []
    res = RV.validate_reach(base, contract, auth=auth, marker_field=cf, read_patterns=reads,
                            field_overrides=field_overrides, vuln_class="xss", use_model=False)
    where = getattr(res.contract, "readback", None)
    attempts = [{"template": "nonce-search", "surfaces_scanned": len(reads),
                 "status": res.status, "readback": where, "evidence": res.evidence}]
    if res.status == "VALIDATED" and where:
        rel = RenderRelationship(
            endpoint=contract.path, render_template=where, create_overrides=dict(field_overrides or {}),
            readback_locator=where, status="VALIDATED", noun=_noun(where),
            evidence=res.evidence, source="agent1-effect-location")
        return rel, attempts
    return None, attempts


# --- pair a write contract with its render surface + prerequisites ----------------

@dataclass
class _Candidate:
    surface: RenderSurface
    overrides: dict               # write field -> observed renderable value (from the prereq params)


def candidates_for(contract: CD.Contract, surfaces: list[RenderSurface]) -> list[_Candidate]:
    """Match a write contract to render surfaces by SHARED significant path segment (the collection word
    present in both), and map each surface's prerequisite params onto the contract's own fields by stem
    (e.g. render `cate` <- write field `cate_id`), so the create lands in the SAME renderable context
    Agent 1 observed."""
    csig = _sig(contract.path)
    cands: list[_Candidate] = []
    for s in surfaces:
        overlap = csig & _sig(s.template)
        if not overlap:
            continue
        overrides = {}
        for pk, pv in s.prereq_params.items():
            for fld in contract.fields:
                if _stem(fld) == _stem(pk) and fld.lower() != "id":
                    overrides[fld] = pv                   # put the object in Agent 1's observed context
        cands.append(_Candidate(s, overrides))
    # prefer a prerequisite that binds to a write field (a true create->render link), a public sink, and
    # a stronger path overlap.
    return sorted(cands, key=lambda c: (not c.overrides, not c.surface.public, -len(csig & _sig(c.surface.template))))


# --- discover + validate the relationship -----------------------------------------

def discover_render_relationship(base: str, contract: CD.Contract, artifact: dict, *,
                                 auth: Optional[T.Auth] = None, content_field: Optional[str] = None,
                                 auth_zone: str = "", use_model: bool = True,
                                 max_candidates: int = 6) -> tuple[Optional[RenderRelationship], list]:
    """For `contract`, derive candidate render surfaces from Agent 1's observations, then VALIDATE each by
    creating a benign nonce object (reach-completed, in the observed renderable context) and reading it
    back at the predicted surface. Returns (relationship|None, attempts) -- attempts feeds AI escalation."""
    from .xtools.xssprobe import pick_content_field
    cf = content_field or pick_content_field(contract.fields)
    surfaces = observed_render_surfaces(artifact, auth_zone=auth_zone)
    cands = candidates_for(contract, surfaces)[:max_candidates]
    attempts = []
    for c in cands:
        res = RV.validate_reach(base, contract, auth=auth, marker_field=cf,
                                read_patterns=[c.surface.template], field_overrides=c.overrides,
                                vuln_class="xss", use_model=use_model)
        attempts.append({"template": c.surface.template, "overrides": c.overrides,
                         "status": res.status, "evidence": res.evidence})
        if res.status == "VALIDATED":
            rel = RenderRelationship(
                endpoint=contract.path, render_template=c.surface.template,
                create_overrides=dict(res.contract.values or {}) and c.overrides,
                readback_locator=res.contract.readback, status="VALIDATED", noun=c.surface.noun,
                evidence=res.evidence, source="agent1-observation")
            return rel, attempts
    # Path-segment pairing found no validated render surface (or there were no same-collection candidates at
    # all -- a cross-namespace write like a site-config/template edit). Fall back to the generic nonce-search
    # effect-location pass over EVERY observed read surface. The overrides from the best path candidate (if
    # any) still help the write land in a renderable context.
    ov = cands[0].overrides if cands else {}
    rel, more = discover_effect_location(base, contract, artifact, auth=auth, content_field=cf,
                                         auth_zone=auth_zone, field_overrides=ov)
    attempts += more
    return rel, attempts


# --- persistence (next to Agent 1's map = part of its output) ---------------------

def save_relationships(map_dir, rels: list[RenderRelationship]) -> Path:
    p = Path(map_dir) / "render_relationships.json"
    p.write_text(json.dumps([asdict(r) for r in rels], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def load_relationships(map_dir) -> list[RenderRelationship]:
    p = Path(map_dir) / "render_relationships.json"
    if not p.exists():
        return []
    try:
        return [RenderRelationship(**d) for d in json.loads(p.read_text(encoding="utf-8"))]
    except Exception:
        return []


def load_artifact(map_dir) -> Optional[dict]:
    p = Path(map_dir) / "run.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
