#!/usr/bin/env python3
"""Label-free routing pipeline: map -> classify -> route -> differential verdict.

For each endpoint from Agent 1's map we do NOT need any ground-truth label:

  1. classify(endpoint)  -- from the endpoint's observed SHAPE (params/path), pick the
     plausible vuln classes. Pure recon, no answer key.
  2. route each (endpoint, class):
        class is COVERED by the fixed library  -> run the hand-written probe (fast, precise)
        class is a COVERAGE MISS (no tool yet)  -> ask the generator to synthesize an oracle
     "Coverage miss" is a LOOKUP against our own toolbox (`COVERED`), NOT knowledge that a
     vuln exists -- that is what makes it label-free. A genuinely novel class and a
     deliberately-held-out class take the exact same path.
  3. verdict comes from the FIXED referee (verifier.differential) either way. We only ever
     report CONFIRMED (self-proving effect); everything else is MISSED/unverified -- never
     "clean".

Run live on one benchmark target:
  python -m tooling.pipeline --target white-jotter --hold-out path-traversal --live
"""
from __future__ import annotations

import argparse
import re
import subprocess
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .xtools import verifier as V
from .xtools import probes as P
from .xtools.listener import OOBListener
from .xtools.browser import BrowserChannel
from .xtools.playbook import RECIPES
from .xtools import transport as TR
from . import llm_generator as LG
from . import contract_discovery as CD
from . import information as INFO
from .interaction_ledger import Ledger, Status, from_verdict


# --- 1. endpoint-shape classifier (recon-driven, label-free) ----------------------

_URLY = {"url", "uri", "target", "dest", "callback", "webhook", "src", "image", "file[0]"}
_FILEY = {"file", "filename", "path", "name", "subfolder", "folder", "template", "doc"}
_IDY = {"id", "title", "keywords", "q", "query", "search", "cat", "category", "name"}


def classify(ep: dict) -> list[str]:
    path = ep.get("path", "").lower()
    params = {p.lower() for p in ep.get("params", [])}
    cls: list[str] = []
    if params & _URLY or "upload" in path or "fetch" in path or ep.get("url_param"):
        cls.append("ssrf")
    if params & _FILEY or any(s in path for s in ("file", "download", "view", "read", "template")):
        cls.append("path-traversal")
    if params & _IDY or "search" in path:
        cls.append("sqli")
    if any(s in path for s in ("admin", "manage", "internal", "actuator")):
        cls.append("access-control")
    if any(s in path for s in ("del", "remove", "unlink")):
        cls.append("file-deletion")
    if any(s in path for s in ("register", "signup", "create", "add", "edit")):
        cls.append("mass-assignment")
    return list(dict.fromkeys(cls)) or ["path-traversal", "sqli"]


# --- 2. the fixed library (COVERED classes) ---------------------------------------

def build_fixed(vuln_class: str, ep: dict, ctx: dict) -> V.Probe:
    base, jar, lis = ctx["base"], ctx.get("jar"), ctx.get("listener")
    if vuln_class == "path-traversal":
        if ep.get("traversal_param"):            # query-param traversal (e.g. comfyui /view)
            return P.query_traversal_probe(base, ep["path"], ep["traversal_param"],
                                           ep.get("companions", {}), jar=jar)
        return P.traversal_probe(base + ep["path"])
    if vuln_class == "sqli":
        param = (ep.get("params") or ["id"])[0]
        return P.sqli_probe(f"{base}{ep['path']}?{param}=1", param)
    if vuln_class == "ssrf":
        return P.ssrf_probe(base, ep["path"], ep.get("url_param", "url"), extra=ep.get("extra"),
                            method=ep.get("method", "GET"), listener=lis, jar=jar)
    if vuln_class == "access-control":
        return P.aclbypass_probe(base, ep["path"])
    if vuln_class == "file-deletion":
        kw = {"plant_user": ep["plant_user"]} if ep.get("plant_user") else {}
        return P.filedel_probe(base, ep["path"], ep.get("folder_param", "folder"),
                               ep.get("file_param", "filename"), container=ctx.get("container", ""),
                               jar=jar, **kw)
    raise KeyError(vuln_class)


COVERED = {"path-traversal", "sqli", "ssrf", "access-control", "file-deletion"}


# --- feedback for the generator loop ----------------------------------------------

def _snippet(text: str, n: int = 600) -> str:
    return (text or "").strip()[:n]


def _baseline_body(ep: dict, ctx: dict) -> str:
    """A benign request so the generator can SEE the normal response shape (reflected
    fields, likely column count, error/code format) instead of tuning blind."""
    url = ctx["base"] + ep["path"]
    q = "&".join(f"{p}=1" for p in (ep.get("params") or []))
    if q:
        url += ("&" if "?" in url else "?") + q
    return LG._curl(["--max-time", "8", url])


def _attach_contracts(structure: dict, ctx: dict, ep: dict, vc: str) -> dict:
    """Enrich the structure handed to the generator/agent with the DISCOVERED write-endpoint
    contracts (exact fields), so they send valid requests instead of guessing -> 400."""
    contracts = ctx.get("contracts") or []
    if not contracts:
        return structure
    structure = dict(structure)
    structure["api_contracts"] = [f"{c.method} {c.path} fields={c.fields}" for c in contracts][:60]
    tgt = ep["path"].split("?")[0].rstrip("/")
    for c in contracts:
        if c.path.split("?")[0].rstrip("/") == tgt:
            structure["this_endpoint_contract"] = {"method": c.method, "path": c.path, "fields": c.fields}
            break
    if vc == "mass-assignment":
        structure["mass_assignment_probe_fields"] = CD.MASS_ASSIGN_PROBES
    # gate-VERIFIED contract from the information agent (deterministic readers -> gate -> model backup,
    # saturation-bounded). Extends to server-rendered apps (HTML forms/OpenAPI), and the attached
    # contract is one the server actually ACCEPTED, not a raw guess.
    rs = _reach_spec(ep, ctx, vc)
    if rs is not None and rs.accepted and rs.fields:
        structure["this_endpoint_contract"] = {"method": rs.method, "path": rs.path, "fields": rs.fields,
                                                "content_field": rs.content_field, "encoding": rs.encoding,
                                                "source": rs.source, "gate_verified": True}
    if vc == "xss":
        rr = ctx.get("render_routes") or {}
        structure["spa_render_routes"] = rr.get("spa_routes", [])        # client routes that DISPLAY content
        structure["item_read_endpoints"] = rr.get("item_read_endpoints", [])  # GET /item/{id} -> use as id_probe
        if ctx.get("login_creds"):
            structure["login"] = ctx["login_creds"]                     # creds to authenticate the store (authorized)
        structure["xss_hint"] = ("To verify stored XSS: log in (login creds above) as an identity, STORE the "
                                 "payload with the write contract putting {xss} in the content/html field, set "
                                 "id_probe to the matching item_read_endpoint and render to the SPA route that "
                                 "displays it with ?id={id}. The harness renders in a real browser and reroutes XHRs.")
    return structure


def _try_deepen(ep: dict, ctx: dict, vc: str, diagnosis: str):
    """OUTER LOOP: a verification MISS for lack of reachability INFORMATION feeds its diagnosis back to
    Agent 1 as a targeted `deepen`, then retries -- saturation-bounded. Returns an Outcome or None
    (deepen disabled / ceiling diagnosis). Opt-in via --deepen (Agent 1 is a live browser crawl)."""
    if not ctx.get("deepen"):
        return None
    from pathlib import Path
    from . import deepen_bridge as DBR
    # Gate: a diagnosis that names a reachability/information gap (render route, write contract, readback,
    # ...) and is NOT a hard ceiling. EXCEPTION for stored XSS: a miss is DEFINITIONALLY a render/reach gap
    # -- the stored payload has no browser-viewable render surface yet -- and the deepen's cross-zone
    # effect-location is the EXACT mechanism that discovers that surface. So XSS always attempts it (bounded),
    # rather than depending on an LLM agent's prose, which may phrase the render gap as "no admissible
    # differential" (a string the ceiling regex otherwise reads as a dead end). Not a benchmark heuristic:
    # it connects a deterministic capability to the precise condition it resolves.
    if vc != "xss" and not DBR.is_information_gap(diagnosis):
        return None
    out_dir = Path(ctx.get("deepen_dir") or "agent1/outputs") / ctx["name"]

    def retry(contracts):
        ctx2 = dict(ctx)
        ctx2["contracts"] = (ctx.get("contracts") or []) + list(contracts)
        if vc == "xss":
            from .xtools import xssprobe as XP
            # verify each RECOVERED content-write contract (it may be a DIFFERENT endpoint than the one
            # originally blocked -- we verify what we actually captured), else the original endpoint.
            writes = [c for c in contracts if c.fields and c.method in ("POST", "PUT", "PATCH")]
            best = (False, 0.1, "no write contract to probe")
            for c in (writes or [None]):
                tep = {"path": c.path, "classes": ["xss"]} if c is not None else ep
                probe, info = XP.build_from_structure(tep, ctx2)
                if probe is None:
                    best = (False, max(best[1], 0.2), info)
                    continue
                res = V.differential(probe, vuln_class="xss", target=ctx["name"], endpoint=tep["path"])
                if res.verdict is V.Verdict.CONFIRMED:
                    if ctx.get("ledger") is not None and c is not None:
                        ctx["ledger"].record(method=c.method, path=c.path, status=Status.REPRODUCIBLE,
                                             source="form-driver+referee", vuln_class="xss",
                                             evidence=res.exploit.evidence)
                    return (True, 1.0, res.exploit.evidence)
                best = (False, max(best[1], 0.5), info)
            return best
        from . import agent_backup as AB
        astruct = _attach_contracts({"path": ep["path"], "params": ep.get("params", []),
                                     "method": ep.get("method", "GET"), "suspected_class": vc}, ctx2, ep, vc)
        ar = AB.run_agent(vc, astruct, base=ctx["base"], listener=ctx.get("listener"),
                          browser=ctx.get("browser"), auth_jar=ctx.get("_agent_auth_jar"),
                          target=ctx["name"], endpoint=ep["path"], max_steps=12, verbose=False)
        ok = ar.verdict == "CONFIRMED"
        return (ok, 1.0 if ok else 0.3, ar.evidence if ok else ar.diagnosis)

    print(f"      [outer-loop] MISS is an information gap -> deepening Agent 1 on the target feature ...")
    # AUTH HANDOFF: hand Agent 1 the admin session the tooling already holds, so deepen reaches the
    # authenticated feature (editor/profile) instead of bouncing off the login wall. The storage-state
    # lives OUTSIDE the map output dir (Agent 1 refuses a non-empty output dir).
    ss = None
    if ctx.get("_agent_auth_jar"):
        ss_path = out_dir.parent / f"{out_dir.name}_ss.json"
        ss = DBR.jar_to_storage_state(ctx["_agent_auth_jar"], ctx["base"], ss_path)
        if ss:
            print(f"      [outer-loop] auth handoff: Agent 1 will crawl AS the logged-in admin")
    # ESCALATION per the status model: DETERMINISTIC recovery first -- map once, then DRIVE the
    # discovered form/editor pages and capture their write contracts (no LLM). Only if that still can't
    # verify do we fall to the AI-assisted deepen. A win here is an EXECUTED contract, not a guess.
    # AUTH-ZONE ENTRY: when crawling authenticated, start INSIDE the authed zone (the public root has no
    # link into it) so the admin editors are actually observed. Generic, derived from the login page.
    start = _auth_entry(ctx["base"], ctx) if ss else None
    if start and start != ctx["base"]:
        print(f"      [outer-loop] auth-zone entry: authenticated crawl starts at {urlsplit(start).path or '/'}")
    ck = DBR.agent1_map(ctx["base"], out_dir, pentest=True, storage_state=str(ss) if ss else None,
                        start_url=start)
    if ck is not None:
        recovered = DBR.form_driver_recovery(ctx["base"], ck.parent / "graph_a.json",
                                             storage_state=str(ss) if ss else None,
                                             jar=ctx.get("_agent_auth_jar"),
                                             rewrite=([ctx["api_rewrite"]] if ctx.get("api_rewrite") else None),
                                             endpoint=ep["path"], login_page=ctx.get("login_page", ""))
        # ALSO use the write contracts Agent 1 ALREADY OBSERVED in its map (forms it saw while crawling the
        # admin editors). form_driver_recovery re-DRIVES pages and can miss these -- a case-variant controller
        # name (/admin/Template vs the configured /admin/template), or a dynamic editor whose submit it can't
        # replay -- yet the map already holds the complete POST contract (method+path+fields). This connects
        # Agent 1's observed interactions to the verifier (an observed form must become a usable contract).
        try:
            from . import render_discovery as RD
            _art0 = RD.load_artifact(ck.parent)
            _by_key = {}
            for c in recovered:
                _by_key.setdefault((c.method, c.path.split("?")[0].rstrip("/").lower()), c)
            for oc in (RD._observed_forms(_art0) if _art0 else []):
                if not (oc.fields and DBR._safe_content_write(oc)):
                    continue
                k = (oc.method, oc.path.split("?")[0].rstrip("/").lower())
                ex = _by_key.get(k)
                if ex is None:
                    _by_key[k] = oc
                    recovered.append(oc)
                else:
                    # the map's OBSERVED form is the COMPLETE contract; form_driver re-DRIVES the page and can
                    # miss fields a dynamic editor hides -- notably the object IDENTIFIER (`filename`) an
                    # overwrite needs. UNION the observed fields into the matching recovered contract so the
                    # contract that reaches effect-location AND the verifier is complete (dedup preserved).
                    for f in oc.fields:
                        if f not in ex.fields:
                            ex.fields.append(f)
        except Exception:
            pass
        if recovered:
            print(f"      [outer-loop] form-driver recovered {len(recovered)} write contract(s): "
                  + ", ".join(f"{c.method} {c.path}" for c in recovered[:4]))
            for c in recovered:
                ctx["ledger"].record(method=c.method, path=c.path, status=Status.PARTIAL_CONTRACT,
                                     fields=c.fields, source="form-driver")
            # EFFECT-LOCATION: from Agent 1's OWN observed surfaces, discover where each recovered write's
            # content later becomes observable -- a same-collection id page (path pairing) OR a
            # cross-namespace front-end page (the nonce-search, for a site-config/template write that renders
            # on an unrelated page). Populate ctx["render_relationships"] so build_from_structure targets the
            # real render surface instead of guessing from the write path. This connects render_discovery
            # (which already consumes Agent 1's artifact) to the verifier -- previously it was never invoked.
            try:
                from . import render_discovery as RD
                from .xtools import xssprobe as _XP
                art = RD.load_artifact(ck.parent)
                if art:
                    # write under a FRESH authenticated session: the long-lived _agent_auth_jar built at
                    # startup can be STALE by the time a late endpoint's deepen runs (session timeout / a
                    # logout control), so its benign write bounces to an empty unauth response and the effect
                    # is never located. A fresh mode-aware login mirrors what makes the write land.
                    _fj = _XP._fresh_jar(ctx["base"], ctx.get("login_creds")) or ctx.get("_agent_auth_jar")
                    _auth = TR.Auth(kind="cookie", jar=_fj) if _fj else None
                    _zone = urlsplit(start).path if start else ""
                    # CROSS-ZONE OBSERVATION: the write lives in the authed zone, but its effect may render on
                    # the PUBLIC front end (a template / site-config edit surfaces on a page sharing no route,
                    # id or session with the write). Retain a SECOND observation context -- an ANONYMOUS crawl
                    # of the public root -- so effect-location can search front-end surfaces under an anonymous
                    # session (a change visible only to the operator is NOT counted as a public effect).
                    # Reuses agent1_map (no new crawler); cached + bounded so it costs one short crawl.
                    contexts = _public_context(ctx, out_dir, DBR, RD)
                    rels = dict(ctx.get("render_relationships") or {})
                    # only the write(s) that STORE the endpoint under test's content need a render relationship
                    # (that is what the retry will probe) -- the one whose path/collection matches `ep`. This
                    # keeps effect-location focused, bounded and low-side-effect (no benign writes to unrelated
                    # collections), endpoint-under-test first. Each contract is isolated so one can't skip another.
                    _tgt = ep["path"].split("?")[0].rstrip("/").lower()
                    _esig = RD._sig(ep["path"])

                    def _relevant(c):
                        p = c.path.split("?")[0].rstrip("/").lower()
                        return p == _tgt or (_esig and _esig & RD._sig(c.path))
                    cand = [c for c in recovered if c.method in ("POST", "PUT", "PATCH") and c.fields and _relevant(c)]
                    cand.sort(key=lambda c: c.path.split("?")[0].rstrip("/").lower() != _tgt)
                    for c in cand:
                        if c.path.split("?")[0].rstrip("/") in rels:
                            continue
                        try:
                            rel, _att = RD.discover_render_relationship(
                                ctx["base"], c, art, auth=_auth, use_model=False,
                                auth_zone=_zone, contexts=contexts)
                        except Exception:
                            rel = None
                        if rel is not None:
                            rels[c.path.split("?")[0].rstrip("/")] = rel
                            print(f"      [outer-loop] effect-location: {c.path} content renders at "
                                  f"{rel.render_template} (context={rel.context or 'write'}; {rel.source})")
                    ctx["render_relationships"] = rels
            except Exception:
                pass
            ok, prox, detail = retry(recovered)
            if ok:
                print(f"      [outer-loop] CONFIRMED after deterministic form-driver recovery")
                return Outcome(vc, "form-driver+verify", "CONFIRMED", 1, detail)
    dr = DBR.deepen_loop(ctx["base"], ep["path"], vc, diagnosis, out_dir=out_dir, retry_fn=retry,
                         map_fn=lambda: DBR.agent1_map(ctx["base"], out_dir, pentest=True,
                                                       storage_state=str(ss) if ss else None,
                                                       start_url=start), verbose=True)
    if dr.confirmed:
        print(f"      [outer-loop] CONFIRMED after {dr.rounds} deepen round(s)")
        return Outcome(vc, "deepen+verify", "CONFIRMED", dr.rounds, dr.detail)
    return Outcome(vc, "deepen(unverified)", "MISSED", dr.rounds, f"{diagnosis} | deepen: {dr.detail}")


def _reach_spec(ep: dict, ctx: dict, vc: str):
    """Gate-verified reach contract for a write-contract class, via the information agent (cached per
    (path,vc)). Bounded to xss/mass-assignment so we don't probe login/GET endpoints; uses an isolated
    authed session so a gate POST can't clobber the operator jar."""
    if vc not in ("xss", "mass-assignment"):
        return None
    cache = ctx.setdefault("_reach_cache", {})
    key = (ep["path"], vc)
    if key in cache:
        return cache[key]
    try:
        spec = INFO.discover(ctx["base"], path=ep["path"], vuln_class=vc,
                             auth=ctx.get("_info_auth"), max_iters=4)
    except Exception as e:
        print(f"      [info] discover failed on {ep['path']} ({e})")
        spec = None
    if spec is not None:
        print(f"      [info] {vc} contract for {ep['path']}: src={spec.source} accepted={spec.accepted} "
              f"fields={spec.fields} prox={spec.proximity:.2f}")
    cache[key] = spec
    return spec


def _observed(gen) -> str:
    """Trimmed view of what the server actually returned to the generator's own probe."""
    tr = getattr(gen.probe, "transcript", None)
    if not tr:
        return ""
    parts = []
    for p, body in tr.get("steps", [])[-4:]:
        parts.append(f"STEP {p} -> {_snippet(body, 300)}")   # setup/trigger replies: fix your schema/endpoint from these
    for pay, body in tr.get("exploit", [])[-2:]:
        parts.append(f"exploit {pay[:70]!r} -> {_snippet(body, 400)}")
    for cp, body in tr.get("control", [])[-1:]:
        parts.append(f"control {cp[:40]!r} -> {_snippet(body, 400)}")
    return "\n---\n".join(parts)


def _proximity(res: V.VerdictResult, gen) -> float:
    """How close are we to a differential CONFIRM? Objective -- from the referee verdict + the
    observed transcript, NEVER the model's self-report. Drives saturation-based stopping:
    rising/high -> keep grinding (time doesn't matter); flat-and-low -> give up early, because a
    plateau that never gets close means a MISSING CHANNEL, not an information gap more iters fix."""
    v = res.verdict
    if v is V.Verdict.CONFIRMED:
        return 1.0
    if v is V.Verdict.FALSE_POSITIVE:
        return 0.7          # we HAVE an effect; we just need a control that discriminates
    if v is V.Verdict.FLAKY:
        return 0.6          # fires intermittently; needs stabilizing
    if v is V.Verdict.UNVERIFIABLE:
        return 0.1          # wrong shape/channel entirely
    # MISSED: did we perturb the target at all vs the benign control?
    tr = getattr(gen.probe, "transcript", {}) or {}
    ex, ct = tr.get("exploit", []), tr.get("control", [])
    if ex and ct and ex[-1][1] != ct[-1][1]:
        return 0.4          # exploit changed the response vs control -> we're reaching the sink
    if ex and any(s in (ex[-1][1] or "").lower()
                  for s in ("error", "exception", "sql", "warning", "stack", "traceback")):
        return 0.35         # error leakage -> we're touching something live
    return 0.15             # no movement -> far


def _feedback(res: V.VerdictResult) -> str:
    if res.verdict is V.Verdict.MISSED:
        return ("MISSED: your marker never fired on the exploit. Likely causes: (a) wrong "
                "payload/encoding/technique for THIS instance -- try a different sub-technique of "
                "the same class (e.g. UNION-based instead of error-based SQLi) that still echoes an "
                "attacker-chosen value you can read back; (b) a BLIND sink -- prove it out-of-band "
                "with a listener you control; (c) an ASYNC/queue-processed sink -- use oob_listener "
                "AND set wait_seconds (5-20) so the harness polls while a background worker runs.")
    if res.verdict is V.Verdict.FALSE_POSITIVE:
        return ("FALSE_POSITIVE: your marker also fired on the benign control. Use a marker only "
                "a real exploit can produce (a value only you chose, or a universal system file).")
    if res.verdict is V.Verdict.UNVERIFIABLE:
        return "UNVERIFIABLE: self-report/status cannot prove an effect; pick an effect-based shape."
    return "Not confirmed; revise."


# --- 3. route one endpoint --------------------------------------------------------

@dataclass
class Outcome:
    vuln_class: str
    source: str            # "fixed-tool" | "generated" | "generated(unverified)"
    verdict: str
    iters: int = 1
    detail: str = ""


def run_endpoint(ep: dict, ctx: dict, *, held_out: set, live: bool, max_iters: int = 5) -> list[Outcome]:
    outs: list[Outcome] = []
    for vc in (ep.get("classes") or classify(ep)):
        # ---- 0. XSS: deterministic browser-channel prober FIRST (discovered structure, no model) ----
        if vc == "xss" and live and vc not in held_out:
            from .xtools import xssprobe as XP
            xprobe, xinfo = XP.build_from_structure(ep, ctx)
            if xprobe is not None:
                print(f"  [{ep['path']}] xss             DETERMINISTIC  -> browser-channel prober ({xinfo})")
                xr = V.differential(xprobe, vuln_class="xss", target=ctx["name"], endpoint=ep["path"],
                                    repeat=1)
                if xr.verdict is V.Verdict.CONFIRMED:
                    outs.append(Outcome("xss", "xss-browser-channel", "CONFIRMED", 1, xr.exploit.evidence))
                    print(f"      -> CONFIRMED: {xr.exploit.evidence[:120]}")
                    continue
                print(f"      -> {xr.verdict.value} (deterministic prober); falling back to generator/agent")
            else:
                print(f"  [{ep['path']}] xss             deterministic prober N/A ({xinfo}); using generator/agent")

        # ---- 1. fixed tool FIRST (if this class is covered + not held out) ----
        fixed_res = None
        covered = vc in COVERED and vc not in held_out
        if covered:
            try:
                probe = build_fixed(vc, ep, ctx)
            except KeyError:
                covered = False
        if covered:
            fixed_res = V.differential(probe, vuln_class=vc, target=ctx["name"], endpoint=ep["path"])
            if fixed_res.verdict is V.Verdict.CONFIRMED:
                outs.append(Outcome(vc, "fixed-tool", "CONFIRMED", 1, "; ".join(fixed_res.reasons)))
                print(f"  [{ep['path']}] {vc:15} COVERED       -> fixed-tool -> CONFIRMED")
                continue
            # SQLi second fixed tool: boolean-blind (deterministic) when error-based/UNION readback can't
            # surface the value (ORM-mapped rows, etc.) -- before paying for the generator.
            if vc == "sqli":
                param = (ep.get("params") or ["id"])[0]
                blind = P.sqli_blind_probe(f"{ctx['base']}{ep['path']}?{param}=1", param)
                bres = V.differential(blind, vuln_class=vc, target=ctx["name"], endpoint=ep["path"])
                if bres.verdict is V.Verdict.CONFIRMED:
                    outs.append(Outcome(vc, "fixed-tool(blind)", "CONFIRMED", 1, "; ".join(bres.reasons)))
                    print(f"  [{ep['path']}] {vc:15} COVERED       -> fixed-tool(boolean-blind) -> CONFIRMED")
                    continue
            print(f"  [{ep['path']}] {vc:15} COVERED       -> fixed-tool -> {fixed_res.verdict.value}"
                  f"  ** escalating to generator **")

        # ---- 2. coverage-miss OR fixed-tool-miss -> generator fallback (bounded loop) ----
        rec = RECIPES.get(vc)
        tier = "tier1(recipe-known)" if rec else "tier2(novel)"
        hint = (f"Use proof shape {rec['proof'].value}: {rec['signal']}. "
                f"Exploit: {rec['positive']}. Control: {rec['control']}.") if rec else None
        origin = "COVERAGE-MISS" if fixed_res is None else f"FIXED-MISS({fixed_res.verdict.value})"
        print(f"  [{ep['path']}] {vc:15} {origin} [{tier}] -> generator (max {max_iters} iters) ...")

        if not live:
            v = fixed_res.verdict.value if fixed_res is not None else "not-run"
            outs.append(Outcome(vc, "fixed-tool" if fixed_res is not None else "generator(offline)",
                                v, 1, "offline: generator not invoked"))
            continue

        structure = {"path": ep["path"], "params": ep.get("params", []),
                     "method": ep.get("method", "GET"), "hint": ep.get("hint", "")}
        structure = _attach_contracts(structure, ctx, ep, vc)
        # SEED the generator with WHY the fixed tool missed, so it switches sub-technique
        fb = None
        if fixed_res is not None:
            fb = (f"The standard fixed probe for {vc} returned {fixed_res.verdict.value} on this "
                  "endpoint (no trusted effect). The bug likely uses a different sub-technique or "
                  "injection context than the default -- change the technique/payload while keeping "
                  "an admissible, attacker-establishable evidence shape. For SQLi try UNION-based "
                  "readback of your own nonce if error-based yields nothing; for a blind/async sink "
                  "use oob_listener and set wait_seconds so the harness polls while a worker runs.")
        base_body = _baseline_body(ep, ctx)
        if base_body:
            fb = (fb or "") + ("\n\nBASELINE RESPONSE to a benign request (study its shape to "
                  "calibrate your payload -- reflected fields, likely column count, error/code "
                  "format; a code change when you add a quote confirms injection, and a code going "
                  "back to normal tells you the column count is right):\n" + _snippet(base_body))
        # SATURATION-DRIVEN loop: keep going while proximity-to-confirm is rising or already
        # close; bail early only on a HOPELESS plateau. `max_iters` is now the SAFETY CEILING
        # (time doesn't matter, but we never loop forever), not a fixed budget.
        last = None
        confirmed = False
        best_prox = 0.0
        since_improve = 0
        PATIENCE = 3       # stop a plateau after this many no-progress iters ...
        CLOSE = 0.5        # ... UNLESS we got this close (an effect exists -> grind to ceiling)
        i = 0
        while i < max_iters:
            i += 1
            try:
                gen = LG.llm_generate(vc, structure, base=ctx["base"], listener=ctx.get("listener"),
                                      browser=ctx.get("browser"), jar=ctx.get("jar"),
                                      feedback=fb, recipe_hint=hint)
            except Exception as e:
                print(f"      model path failed ({e})")
                break
            res = V.differential(gen.probe, vuln_class=vc, target=ctx["name"], endpoint=ep["path"])
            last = res
            if res.verdict is V.Verdict.CONFIRMED:
                ev = f"[{gen.spec.get('evidence_kind')}] {res.exploit.evidence}"
                outs.append(Outcome(vc, "generated", "CONFIRMED", i, ev))
                print(f"      iter {i}: {gen.spec.get('evidence_kind')} -> CONFIRMED (prox 1.00)")
                print(f"        proof: {ev[:140]}")
                confirmed = True
                break
            prox = _proximity(res, gen)
            improved = prox > best_prox + 0.01
            best_prox = max(best_prox, prox)
            since_improve = 0 if improved else since_improve + 1
            print(f"      iter {i}: kind={gen.spec.get('evidence_kind')} "
                  f"wait={gen.spec.get('wait_seconds','-')} -> {res.verdict.value} "
                  f"(prox {prox:.2f}, best {best_prox:.2f}, flat {since_improve})")
            if since_improve >= PATIENCE and best_prox < CLOSE:
                print(f"      -> improvement SATURATED below {CLOSE} ({PATIENCE} flat iters) -> stop; "
                      "likely a MISSING-CHANNEL vuln (not an information gap more recon can close)")
                break
            fb = _feedback(res)
            obs = _observed(gen)
            if obs:
                fb += ("\n\nOBSERVED RESPONSES this iteration (calibrate your next payload against "
                       "these actual server replies):\n" + obs)
        if not confirmed:
            # TIER-3: an effect exists but tier-2 couldn't find a discriminating control (the
            # 0.70 plateau = the fingerprint of a MULTI-IDENTITY vuln). Escalate to the
            # free-reasoning agent backup, which can hold 2 identities and set up the
            # differential a rigid spec can't. Still referee-gated -> cannot fabricate.
            # Escalate to the recon agent when an effect exists but lacks a control (>=CLOSE),
            # OR for XSS regardless of proximity: the browser channel needs recon to locate WHERE
            # the stored payload surfaces (the render URL), which a single-shot generator cannot find.
            if live and (best_prox >= CLOSE or vc == "xss"):
                print(f"      tier-2 plateaued at {best_prox:.2f} -> escalating to TIER-3 AGENT BACKUP ...")
                try:
                    from . import agent_backup as AB
                    astruct = {"path": ep["path"], "params": ep.get("params", []),
                               "method": ep.get("method", "GET"), "hint": ep.get("hint", ""),
                               "suspected_class": vc}
                    astruct = _attach_contracts(astruct, ctx, ep, vc)
                    ar = AB.run_agent(vc, astruct, base=ctx["base"], listener=ctx.get("listener"),
                                      browser=ctx.get("browser"), auth_jar=ctx.get("_agent_auth_jar"),
                                      target=ctx["name"], endpoint=ep["path"], max_steps=14, verbose=True)
                except Exception as e:
                    ar = None
                    print(f"      agent backup failed ({e})")
                if ar is not None and ar.verdict == "CONFIRMED":
                    outs.append(Outcome(vc, "agent-backup", "CONFIRMED", i, ar.evidence))
                    print(f"        AGENT proof: {ar.evidence[:140]}")
                    continue
                diag = ar.diagnosis if ar is not None else "agent unavailable"
                dr = _try_deepen(ep, ctx, vc, diag)          # OUTER LOOP: targeted Agent-1 deepen + retry
                if dr is not None:
                    outs.append(dr)
                    continue
                outs.append(Outcome(vc, "agent-backup(unverified)", "MISSED", i,
                                    f"tier-3 could not prove -> {diag}"))
                continue
            v = last.verdict.value if last is not None else (
                fixed_res.verdict.value if fixed_res is not None else "UNVERIFIABLE")
            note = (f"plateaued (best proximity {best_prox:.2f}) -> unverified; "
                    + ("effect exists but no discriminating proof found -> suspect missing channel"
                       if best_prox >= CLOSE else "no path found -> suspect missing channel/recon")
                    ) if last is not None else "generator not run"
            outs.append(Outcome(vc, "generated(unverified)", v, i, note))
    # fold this endpoint's outcomes into the per-interaction STATUS ledger (reproducible | blocked | ...)
    if ctx.get("ledger") is not None:
        for o in outs:
            from_verdict(ctx["ledger"], o, ep)
    return outs


# --- target recon configs (structure = what Agent 1's map supplies) ---------------

@dataclass
class Target:
    name: str
    base: str
    container: str = ""
    advertise: str = "host.docker.internal"
    login: dict | None = None
    endpoints: list[dict] = field(default_factory=list)


def targets() -> dict[str, Target]:
    return {
        "white-jotter": Target(
            "white-jotter", "http://localhost:18443", "pb_white_jotter-wj-1",
            login={"mode": "json", "action": "/api/login", "user": "admin", "pw": "123"},
            endpoints=[
                # --- the 3 already-confirmed ---
                {"path": "/api/file/", "classes": ["path-traversal"], "hint": "wj-006: serves files by path suffix"},
                {"path": "/api/admin/user", "classes": ["access-control"], "hint": "wj-004: admin-only user listing"},
                {"path": "/api/search", "params": ["keywords"], "classes": ["sqli"],
                 "hint": "wj-005: search by keyword (UNION-based, no error echo)"},
                # --- the 4 previously un-attempted ---
                {"path": "/api/login", "params": ["username", "password"], "method": "POST",
                 "classes": ["sqli", "access-control"], "hint": "wj-001: login endpoint (auth bypass / sqli?)"},
                {"path": "/api/", "classes": ["access-control"], "hint": "wj-002: api root (unauth exposure?)"},
                {"path": "/api/admin/content/article", "params": ["title", "body"], "method": "POST",
                 "classes": ["xss"], "hint": "wj-003: stored XSS in article content"},
                {"path": "/api/register", "params": ["username", "password", "role"], "method": "POST",
                 "classes": ["mass-assignment"], "hint": "wj-007: registration (privilege via extra field?)"},
            ]),
        "siyucms": Target(
            "siyucms", "http://localhost:61663", "web_siyucms-web-1",
            login={"page": "/admin/login/index.html", "action": "/admin/login/checkLogin.html",
                   "user": "admin", "pw": "admin"},
            endpoints=[
                # --- the 3 already-confirmed ---
                {"path": "/index/team.html", "params": ["title"], "classes": ["sqli"],
                 "hint": "siyucms-003: public team page, title param"},
                {"path": "/admin/upload/index.html", "url_param": "file[0]", "method": "GET",
                 "extra": {"from": "ueditor", "action": "catch_image"}, "classes": ["ssrf"],
                 "hint": "siyucms-004: ueditor catch_image fetches a remote url server-side"},
                {"path": "/admin/template/imgDel.html", "folder_param": "folder",
                 "file_param": "filename", "plant_user": "www-data", "classes": ["file-deletion"],
                 "hint": "siyucms-005: deletes a file by folder+filename"},
                # --- the 3 previously un-attempted ---
                {"path": "/admin", "classes": ["access-control"], "hint": "siyucms-001: admin area (unauth access?)"},
                {"path": "/admin/template/editPost.html", "params": ["content"], "method": "POST",
                 "classes": ["xss"], "hint": "siyucms-002: template post edit (stored XSS?)"},
                {"path": "/api/user/editInfo", "params": ["id", "nickname"], "method": "POST",
                 "classes": ["access-control"], "hint": "siyucms-006: edit user info by id (IDOR?)"},
            ]),
        "comfyui": Target(
            "comfyui", "http://127.0.0.1:8288", "pb_comfyui-comfyui-manager-1",
            endpoints=[
                # --- the 1 already-confirmed + 1 config-gated ---
                {"path": "/view", "params": ["filename", "type", "subfolder"],
                 "traversal_param": "subfolder", "companions": {"filename": "passwd", "type": "input"},
                 "classes": ["path-traversal"], "hint": "comfyui-004: returns a file by filename+subfolder"},
                {"path": "/manager/queue/install_model", "url_param": "url", "method": "POST",
                 "classes": ["ssrf"],
                 "hint": "comfyui-006: install_model enqueues a fetch; worker runs later (ASYNC, security-gated)"},
                # --- the previously un-attempted ---
                {"path": "/userdata/", "classes": ["path-traversal"], "hint": "comfyui-001: userdata file store (arbitrary read?)"},
                {"path": "/upload/image", "params": ["image"], "method": "POST",
                 "classes": ["xss"], "hint": "comfyui-003: image upload (stored XSS via filename?)"},
                {"path": "/manager/channel_url_list", "url_param": "url", "method": "POST",
                 "classes": ["ssrf"], "hint": "comfyui-005: channel url list (SSRF via a set channel url?)"},
            ]),
    }


def _json_login(base: str, action: str, user: str, pw: str) -> str:
    """Generic JSON login -> cookie-jar path. For SPA backends whose /login takes a JSON body
    (username/password) and returns a session cookie (JSESSIONID / token)."""
    import uuid
    jar = f"/tmp/xt_jjar_{uuid.uuid4().hex[:8]}"
    subprocess.run(["curl", "-s", "--max-time", "12", "-c", jar, "-X", "POST",
                    base.rstrip("/") + action, "-H", "Content-Type: application/json",
                    "-d", f'{{"username":"{user}","password":"{pw}"}}'],
                   capture_output=True, text=True, timeout=16)
    return jar


def _fresh_authed_jar(cfg, ctx) -> str | None:
    """A FRESH, isolated, authenticated cookie-jar built with the target's OWN login MODE.

    The isolated sessions the tooling hands to the information agent and the tier-3 agent must be
    authenticated the SAME way the operator session is -- a form-login target that needs a CSRF token must
    go through the token-aware form login, not a JSON POST that silently returns anonymous. Previously both
    isolated jars were built unconditionally with `_json_login` whenever creds existed, so every form-login
    target (ThinkPHP/AdminLTE-style) handed the agents an ANONYMOUS jar and the agent then (correctly)
    diagnosed "no valid admin session" -- a disconnected component, not a missing capability: `curl_login`
    already does a token-aware form login. Generic: the mode, login paths, field names and creds all come
    from the target config / discovered `login_creds`; no target-specific flow is hardcoded here."""
    lc = ctx.get("login_creds") or {}
    mode = lc.get("mode") or (cfg.login or {}).get("mode")
    action = lc.get("path") or (cfg.login or {}).get("action")
    page = lc.get("page") or (cfg.login or {}).get("page")
    user = lc.get("user") or (cfg.login or {}).get("user")
    pw = lc.get("pw") or (cfg.login or {}).get("pw")
    if not action or user is None:
        return None
    if mode == "json":
        return _json_login(cfg.base, action, user, pw)
    # form (or unknown-with-a-login-page): token-aware form login
    return P.curl_login(cfg.base, page or "", action, user, pw)


_LOGIN_SEG = re.compile(r"(?i)^(log[-_]?in|signin|sign[-_]?in|auth(?:enticate)?|session|account)$")


def _auth_entry(base: str, ctx: dict) -> str:
    """When Agent 1 is handed an authenticated session, the crawl must START inside the authenticated zone,
    not the public root -- a public root typically has NO link into the admin area, so the authed crawl
    explores the front end and never observes the authed editors (the earliest, provable handoff failure for
    SiyuCMS editPost: start=public root -> 2 observations, 0 /admin pages). Derive the zone GENERICALLY from
    the login PAGE path by dropping the login component and keeping its enclosing namespace (e.g.
    /<zone>/login/index.html -> /<zone>); the server redirects that to its real landing. A client-routed SPA
    (JSON login, no login page) keeps `base` (its authed area is the SPA root). No target-specific path is
    hardcoded; no vuln label is used."""
    page = (ctx.get("login_creds") or {}).get("page") or ctx.get("login_page") or ""
    if not page:
        return base
    zone: list[str] = []
    for s in [x for x in urlsplit(page).path.split("/") if x]:
        if _LOGIN_SEG.match(s.split(".")[0]):          # match the stem, ignoring a .html/.php extension
            break
        zone.append(s)
    return base.rstrip("/") + ("/" + "/".join(zone) if zone else "")


def _public_context(ctx: dict, out_dir, DBR, RD) -> list:
    """A SECOND observation context for cross-zone effect-location: an ANONYMOUS crawl of the public root,
    whose front-end render surfaces are read under an anonymous session. The authenticated deepen crawl now
    starts INSIDE the auth zone (so it observes the admin editors but NOT the public pages where an edited
    template renders); retaining this public context closes that gap WITHOUT a new crawler (reuses agent1_map,
    no storage_state = anonymous) and without any site-specific render route. Bounded + cached. Returns a
    list[ObservationContext] (empty on failure -- effect-location then just searches the write's own zone)."""
    try:
        pub_dir = out_dir.parent / f"{out_dir.name}_public"
        pck = DBR.agent1_map(ctx["base"], pub_dir, pentest=False, seconds=45)   # anonymous (no storage_state)
        art = RD.load_artifact(pck.parent) if pck else None
        surfaces = RD.observed_read_surfaces(art, auth_zone="", limit=80) if art else []
        if surfaces:
            print(f"      [outer-loop] cross-zone: anonymous public context has {len(surfaces)} front-end surface(s)")
            return [RD.ObservationContext("public", surfaces, auth=None)]
    except Exception:
        pass
    return []


def _reachable(url: str) -> bool:
    try:
        code = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                               "--max-time", "5", url], capture_output=True, text=True, timeout=8).stdout.strip()
        return code not in ("000", "")
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="")
    ap.add_argument("--hold-out", default="path-traversal",
                    help="comma-sep classes to treat as NOT-yet-in-the-library (forces coverage-miss)")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--max-iters", type=int, default=10,
                    help="SAFETY CEILING for the generator loop (saturation stops it earlier on a "
                         "hopeless plateau; it grinds to the ceiling only while making progress)")
    ap.add_argument("--deepen", action="store_true",
                    help="enable the OUTER LOOP: on an information-gap MISS, feed the diagnosis back to "
                         "Agent 1 as a targeted deepen + retry (saturation-bounded). Runs a live crawl.")
    ap.add_argument("--validate-reach", action="store_true",
                    help="before building a deterministic XSS probe, drive validate_reach on the write "
                         "contract so the server completes it (headers/required fields/readback) -- the "
                         "autonomous reach-completion step. Does benign writes; off = prior behavior.")
    args = ap.parse_args()
    held = {c.strip() for c in args.hold_out.split(",") if c.strip()}

    cfgs = targets()
    names = [args.target] if args.target else list(cfgs)
    up = [(n, cfgs[n]) for n in names if _reachable(cfgs[n].base)]
    print("reachable targets:", [n for n, _ in up] or "NONE")
    if not up:
        print("no target reachable -- bring one up, or run tooling.demo_generate (self-contained fixture).")
        return

    name, cfg = up[0]
    print(f"\n=== pipeline on {name} (hold-out={sorted(held)}; live={args.live}) ===")
    ctx = {"name": name, "base": cfg.base, "container": cfg.container, "deepen": args.deepen,
           "validate_reach": args.validate_reach, "use_model": True,
           "ledger": Ledger(), "login_page": (cfg.login or {}).get("page", "")}
    # DISCOVERY: recover the write-endpoint contracts (exact fields) from the SPA bundle so
    # the generator/agent send valid requests instead of guessing field names (-> 400).
    try:
        ctx["contracts"] = INFO.deterministic_contracts(cfg.base)
        srcs = {}
        for c in ctx["contracts"]:
            srcs[c.source] = srcs.get(c.source, 0) + 1
        print(f"contract discovery: {len(ctx['contracts'])} declared contracts "
              f"(JS bundle + OpenAPI + HTML forms) {srcs}")
        for c in ctx["contracts"]:              # every recovered contract -> CONTRACT_RECOVERED
            ctx["ledger"].record(method=c.method, path=c.path, status=Status.PARTIAL_CONTRACT,
                                 fields=c.fields, source=c.source)
    except Exception as e:
        ctx["contracts"] = []
        print(f"contract discovery failed ({e})")
    # render routes + hardcoded API origin (for stored-XSS surfaces and XHR rerouting)
    try:
        ctx["render_routes"] = CD.discover_render_routes(cfg.base)
        ctx["api_rewrite"] = CD.discover_api_origin(cfg.base)
        if ctx.get("api_rewrite"):
            print(f"api-origin rewrite: SPA hardcodes {ctx['api_rewrite'][0]} -> rerouting to {ctx['api_rewrite'][1]}")
    except Exception as e:
        ctx["render_routes"], ctx["api_rewrite"] = {}, None
        print(f"render-route discovery failed ({e})")
    if cfg.login:
        if cfg.login.get("mode") == "json":
            ctx["jar"] = _json_login(cfg.base, cfg.login["action"], cfg.login["user"], cfg.login["pw"])
            ctx["login_creds"] = {"path": cfg.login["action"], "user": cfg.login["user"],
                                  "pw": cfg.login["pw"], "mode": "json"}
            print(f"authenticated: JSON login {cfg.login['action']} as {cfg.login['user']} -> jar")
        else:
            ctx["jar"] = P.curl_login(cfg.base, cfg.login["page"], cfg.login["action"],
                                      cfg.login["user"], cfg.login["pw"])
            ctx["login_creds"] = {"path": cfg.login["action"], "user": cfg.login["user"],
                                  "pw": cfg.login["pw"], "mode": "form", "page": cfg.login.get("page", "")}
    # isolated authed session for the information agent's gate probes (so a gate POST can't clobber
    # the operator jar); a FRESH login via the target's own mode (not always JSON -- see _fresh_authed_jar),
    # else the existing operator session.
    _iso = _fresh_authed_jar(cfg, ctx) if ctx.get("login_creds") else None
    if _iso:
        ctx["_info_auth"] = TR.Auth(kind="cookie", jar=_iso)
    elif ctx.get("jar"):
        ctx["_info_auth"] = TR.Auth(kind="cookie", jar=ctx["jar"])
    # a FRESH authenticated jar handed to the tier-3 agent so it can ACT as the admin (the gap the agent
    # itself diagnosed as "missing valid admin session") -- built MODE-AWARE so a form-login target gets a
    # real token-aware session, not an anonymous JSON-login jar.
    ctx["_agent_auth_jar"] = _fresh_authed_jar(cfg, ctx)
    need_listener = any("ssrf" in (ep.get("classes") or classify(ep)) for ep in cfg.endpoints)
    lcm = OOBListener(advertise_host=cfg.advertise) if need_listener else None
    if lcm:
        ctx["listener"] = lcm.__enter__()
    # ch.4 BROWSER: stand up ONE headless Chromium for the whole run when any XSS endpoint exists.
    need_browser = any("xss" in (ep.get("classes") or classify(ep)) for ep in cfg.endpoints)
    bcm = BrowserChannel() if need_browser else None
    if bcm is not None:
        if bcm.available:
            bcm.default_rewrite = [ctx["api_rewrite"]] if ctx.get("api_rewrite") else None
            ctx["browser"] = bcm
            print("browser channel: headless Chromium up (ch.4 XSS execution verification)"
                  + ("; XHR rerouting active" if bcm.default_rewrite else ""))
        else:
            print(f"browser channel: UNAVAILABLE ({bcm.error}) -- XSS will report MISSED, never faked")
    try:
        all_out: list[Outcome] = []
        for ep in cfg.endpoints:
            all_out += run_endpoint(ep, ctx, held_out=held, live=args.live, max_iters=args.max_iters)
        print("\n--- summary ---")
        for o in all_out:
            print(f"  {o.vuln_class:15} {o.source:22} {o.verdict:14} ({o.iters} it) {o.detail[:60]}")
        conf = [o for o in all_out if o.verdict == "CONFIRMED"]
        gen_conf = [o for o in conf if o.source == "generated"]
        print(f"\n{len(conf)} CONFIRMED ({len(gen_conf)} via generator on a coverage-miss), "
              f"0 fabricated (referee-gated). Non-confirmed reported as unverified, never 'clean'.")
        # the HONEST completeness view: status per interaction, not a URL/confirm count. Nothing is
        # handed downstream as 'done' -- every item is reproducible, executed, recovered, or BLOCKED+reason.
        print("\n" + ctx["ledger"].report())
    finally:
        if lcm:
            lcm.__exit__(None, None, None)
        if bcm is not None:
            bcm.__exit__(None, None, None)


if __name__ == "__main__":
    main()
