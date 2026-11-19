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
# a WRITE-contract field that NAMES/KEYS the object it edits (so an overwrite/edit contract's value must
# reference an EXISTING object) -- a filename, a path, a slug, or an id/key. Generic field-name shapes.
_IDFIELD = re.compile(r"(?:^|_)(file_?name|fname|filepath|file|path|slug|id|key|no|code)$", re.I)
# a SHARED/LAYOUT fragment name -- included across many pages, so the highest-yield edit for surfacing an
# effect publicly within a small try budget. A generic structural prior, not any site's specifics.
_SHARED = re.compile(r"common|layout|footer|header|\bnav\b|base|partial|include|global|sidebar|widget", re.I)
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
    context: str = ""             # the observation CONTEXT the effect was found in ("public" | "authenticated"
                                  # | ...) -- a write in one zone can surface in another (admin write -> public
                                  # render); recording it keeps the cross-zone provenance explicit.


@dataclass
class ObservationContext:
    """One legitimate (entry point, session) view of the SAME application, retained in the shared graph so a
    write made in one context can be correlated with an effect OBSERVED in another. `auth` is the session the
    surfaces are READ under -- None = anonymous/public, a cookie Auth = an authenticated identity -- so a
    change visible only to the operator (an unpublished draft) is NOT mistaken for a public effect."""
    label: str                                # "public" | "authenticated" | identity name
    surfaces: list = field(default_factory=list)   # read/render surface templates observed in this context
    auth: Optional["T.Auth"] = None           # the identity/session to read these surfaces under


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


def observed_identifier_values(artifact: dict, contract: CD.Contract, content_field: str = "",
                               limit: int = 6) -> tuple[str, list]:
    """The 'edit-control -> identifier' PREREQUISITE edge: an overwrite/edit write (editPost, update, save)
    needs its object-identifier field (a filename / path / slug / id) to name an EXISTING object -- a
    synthesized benign value ("probe") hits "object does not exist" and the write never runs. Agent 1 already
    OBSERVED those identifiers, as the id-like params of the read/edit links it saw for the SAME collection
    (e.g. `edit.html?id=article_list.html` for the Template collection). Returns (identifier_field, [values])
    drawn from same-collection observed links, so the caller can seed the write from a real object. Generic:
    the field shapes and the collection overlap are structural; no site, path or value is hardcoded."""
    idfields = [f for f in contract.fields
                if _IDFIELD.match(f) and f.lower() != (content_field or "").lower()]
    if not idfields:
        return "", []
    idf = idfields[0]
    csig = _sig(contract.path)
    vals: list[str] = []
    seen = set()
    for u in _observed_urls(artifact):
        parts = urlsplit(u)
        if csig and not (csig & _sig(parts.path)):
            continue                                       # a different collection -> not this object's id
        q = parse_qsl(parts.query, keep_blank_values=True)
        for k, v in q:
            if not v or v in seen:
                continue
            if _IDPARAM.match(k) or k.lower() == idf.lower() or _stem(k) == _stem(idf):
                seen.add(v)
                vals.append(v)
    # ordering (a generic structural prior for BOUNDED exploration, no site fact): a SHARED/LAYOUT fragment
    # -- common/layout/footer/header/nav/base/partial/include/global/sidebar/widget -- is included across many
    # pages, so an edit to it is the highest-yield candidate for "does this write surface on an observed page"
    # within a small try budget. Then shorter/structured identifiers. The mapping template->render-URL is
    # still LEARNED by the nonce-search, never assumed here.
    vals.sort(key=lambda v: (not bool(_SHARED.search(v)), len(v), v))
    return idf, vals[:limit]


def _search_context(base: str, octx: "ObservationContext", nonce: str) -> Optional[str]:
    """Search ONE observation context's surfaces -- READ under that context's OWN session -- for the planted
    nonce. The nonce is never placed in a request URL (the read templates carry only {id}/observed params),
    so a hit is a STORED effect, not a reflection of our own input. A surface whose template would literally
    contain the nonce is skipped defensively."""
    surfaces = [p for p in (octx.surfaces or []) if nonce not in p]
    if not surfaces:
        return None
    return RV.generic_readback(base, surfaces, nonce, auth=octx.auth)


def discover_effect_location(base: str, contract: CD.Contract, artifact: dict, *,
                             auth: Optional[T.Auth] = None, content_field: Optional[str] = None,
                             auth_zone: str = "", field_overrides: Optional[dict] = None,
                             max_reads: int = 80, contexts: Optional[list] = None,
                             max_id_tries: int = 4) -> tuple[Optional[RenderRelationship], list]:
    """Generic CROSS-ZONE effect-location: PLANT a benign nonce through `contract` (reach-completed, with the
    identifier prerequisite seeded from an observed object) and SEARCH read/render surfaces across MULTIPLE
    observation contexts -- each read under its OWN session -- for where the nonce becomes observable. A write
    in the admin zone can surface on the PUBLIC front end (no shared route, controller, id or session), which
    a single-context same-session search can never see. Reuses `validate_reach` + `generic_readback` (no new
    crawler, no new write primitive). Label-free: a RANDOM benign nonce, never a payload or vuln hint.

    `contexts` supplies extra ObservationContexts (e.g. a public/anonymous crawl); the write's own artifact
    surfaces (read under `auth`) are always searched too. Returns (RenderRelationship|None, attempts). A None
    with a non-empty attempts list is an UNRESOLVED graph obligation, and each attempt records whether the
    WRITE itself succeeded (`wrote`) -- so a caller never mistakes a failed write for a missing readback."""
    from .xtools.xssprobe import pick_content_field
    cf = content_field or pick_content_field(contract.fields)
    # the observation contexts to search: any caller-supplied ones (public/other identities) PLUS the write's
    # own context (its artifact's surfaces, read under the write session).
    ctxs = list(contexts or [])
    own = observed_read_surfaces(artifact, auth_zone=auth_zone, limit=max_reads)
    if own:
        ctxs.append(ObservationContext("authenticated" if auth else "public", own, auth))
    if not ctxs:
        return None, []
    # identifier prerequisite: enumerate observed identifier values to seed an EDIT write; a CREATE write
    # (no identifier field) just tries the given overrides once.
    base_ov = dict(field_overrides or {})
    idf, idvals = observed_identifier_values(artifact, contract, cf)
    tries = [{**base_ov, idf: v} for v in idvals[:max_id_tries]] if (idf and idvals) else [base_ov]
    attempts: list = []
    wrote_any = False
    for ov in tries:
        res = RV.validate_reach(base, contract, auth=auth, marker_field=cf, read_patterns=None,
                                field_overrides=ov, vuln_class="xss", use_model=False)
        if not res.wrote:
            attempts.append({"identifier": ov, "write": "FAILED", "status": res.status,
                             "evidence": res.evidence})
            continue                                       # the write failed for this id -> try the next one
        wrote_any = True
        for octx in ctxs:
            where = _search_context(base, octx, res.nonce)
            attempts.append({"identifier": ov, "write": "SUCCESS", "context": octx.label,
                             "surfaces_scanned": len(octx.surfaces), "readback": where})
            if where:
                return RenderRelationship(
                    endpoint=contract.path, render_template=where, create_overrides=dict(ov),
                    readback_locator=where, status="VALIDATED", noun=_noun(where), context=octx.label,
                    evidence=(f"benign nonce planted via {contract.path} rendered at {where} "
                              f"[context={octx.label}]"), source="agent1-effect-location"), attempts
    # nothing located. Surface the honest WRITE taxonomy so the caller doesn't blame readback for a failed
    # write: WRITE_VALIDATED_EFFECT_UNLOCATED (write succeeded, no effect found) vs WRITE_FAILED.
    attempts.append({"verdict": "WRITE_VALIDATED_EFFECT_UNLOCATED" if wrote_any else "WRITE_FAILED"})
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
                                 max_candidates: int = 6,
                                 contexts: Optional[list] = None) -> tuple[Optional[RenderRelationship], list]:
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
                                         auth_zone=auth_zone, field_overrides=ov, contexts=contexts)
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
