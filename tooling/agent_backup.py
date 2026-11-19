#!/usr/bin/env python3
"""Tier-3 AGENT BACKUP: a free-reasoning recon agent for the long tail.

Fires when tier-2 (the structured generator) SATURATES -- typically the 0.70 "effect
exists but no discriminating control" plateau, which is the fingerprint of a
MULTI-IDENTITY vuln (IDOR / broken-access / mass-assignment) the single-session
generator cannot express.

Unlike tier-2 (which emits a rigid JSON oracle spec), this agent runs a ReAct loop:
think -> `request` (send any HTTP call under a NAMED identity) -> observe -> think ...
and can hold several identities at once (attacker A, victim B). It discovers the API
shape, plants a victim-chosen nonce, and sets up the differential a fixed schema can't.

CRUCIAL: the agent NEVER decides the verdict. The only way it yields CONFIRMED is via
`submit_oracle`, which compiles its concrete exploit/control requests into a
`verifier.Probe` and hands them to the FIXED `verifier.differential` referee. So even a
free-thinking agent CANNOT fabricate -- it generates technique + recon + setup; the
referee proves the effect. If it cannot find an admissible differential it returns
`unverified` + a DIAGNOSIS of the missing channel/transport/precondition (never a hang,
never a false claim).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from typing import Optional

from .xtools import verifier as V
from .xtools.listener import OOBListener
from .llm_generator import _load_key, _dotenv, _KINDS, _SYSTEM as _GEN_SYSTEM


# --- named-identity session pool (the multi-identity EXECUTOR) ---------------------

class SessionPool:
    """Holds one cookie jar per named identity, so the agent can act as several users
    (attacker A, victim B) in one run. Each `request` persists/sends cookies for that
    identity, which is exactly what an IDOR/access-control differential needs."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self._dir = tempfile.mkdtemp(prefix="agent_jars_")
        self._jars: dict[str, str] = {}

    def jar(self, identity: str) -> str:
        identity = identity or "anon"
        if identity not in self._jars:
            self._jars[identity] = os.path.join(self._dir, f"{re.sub(r'[^a-zA-Z0-9]', '_', identity)}.jar")
        return self._jars[identity]

    def seed(self, identity: str, src_jar: str) -> None:
        """Pre-load a named identity with an already-authenticated cookie jar, so the agent can ACT as
        that session (admin/operator) without re-deriving a token-aware login it often can't."""
        import shutil
        try:
            shutil.copyfile(src_jar, self.jar(identity))
        except Exception:
            pass

    def request(self, identity: str, method: str, path: str,
                body=None, json_body=None, query: dict | None = None,
                files: dict | None = None, encoding: str | None = None,
                timeout: int = 10) -> tuple[int, str]:
        # multipart / non-default encodings route through the unified mechanism layer (transport.py),
        # so the agent can upload files (filename-XSS, etc.) under the same named identity/session.
        if files is not None or encoding in ("multipart", "xml", "raw", "graphql"):
            from .xtools import transport as TR
            r = TR.send(method, self.base + (path if path.startswith("/") else "/" + path),
                        encoding=encoding or ("multipart" if files else "auto"),
                        fields=(json_body if isinstance(json_body, dict) else {}),
                        files=files, query=query, auth=TR.Auth(kind="cookie", jar=self.jar(identity)),
                        timeout=timeout)
            return r.status, r.body
        jar = self.jar(identity)
        url = self.base + (path if path.startswith("/") else "/" + path)
        if query:
            import urllib.parse
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        args = ["curl", "-s", "--path-as-is", "-c", jar, "-b", jar,
                "-w", "\nHTTPSTATUS:%{http_code}", "--max-time", str(timeout)]
        m = (method or "GET").upper()
        if m != "GET":
            args += ["-X", m]
        if json_body is not None:
            args += ["-H", "Content-Type: application/json", "-d", json.dumps(json_body)]
        elif body is not None:
            args += ["-d", body if isinstance(body, str) else json.dumps(body)]
        args.append(url)
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=timeout + 4).stdout
        except Exception as e:
            return 0, f"<request failed: {e}>"
        status = 0
        if "HTTPSTATUS:" in out:
            out, _, s = out.rpartition("\nHTTPSTATUS:")
            try:
                status = int(s.strip())
            except ValueError:
                status = 0
        return status, out


def _subst(s, nonce: str, oob: str, xss: str = ""):
    if not isinstance(s, str):
        return s
    return s.replace("{nonce}", nonce).replace("{oob}", oob).replace("{xss}", xss)


def _subst_tree(v, nonce: str, oob: str, xss: str):
    """Recursively substitute placeholders INTO the parsed structure, so an {xss} vector that
    contains quotes/brackets can never corrupt a JSON re-serialization."""
    if isinstance(v, str):
        return _subst(v, nonce, oob, xss)
    if isinstance(v, dict):
        return {k: _subst_tree(x, nonce, oob, xss) for k, x in v.items()}
    if isinstance(v, list):
        return [_subst_tree(x, nonce, oob, xss) for x in v]
    return v


def _subst_req(req: dict, nonce: str, oob: str, xss: str = "") -> dict:
    return _subst_tree(dict(req), nonce, oob, xss)


# --- compile the agent's concrete oracle into a referee Probe ----------------------

def _build_probe(pool: SessionPool, spec: dict, listener: Optional[OOBListener], browser=None):
    """exploit/control = {setup:[req...], observe:req}; each req = {identity,method,path,
    query,body|json}. A fresh {nonce} (and {oob}) is injected per run so the marker is a
    value only the attacker chose. The referee runs this twice and decides.

    `browser` is the ch.4 BrowserChannel: for kind=browser_exec the agent's setup requests may
    carry the {xss} placeholder, which the harness fills with its own vectors (each setting our
    canary to {nonce}); then it renders the spec's `render` path in a real DOM and checks whether
    the script executed. Control fills {xss} with a benign string."""
    kind = _KINDS.get(str(spec.get("kind", "")).lower(), V.SignalKind.CONTENT_CANARY)
    marker_t = str(spec.get("marker", ""))

    def _run_req(req: dict, nonce: str, oob: str, xss: str = "") -> tuple[int, str]:
        req = _subst_req(req, nonce, oob, xss)   # {xss} is substituted INTO the parsed tree (quote-safe)
        return pool.request(req.get("identity", "anon"), req.get("method", "GET"),
                            req.get("path", "/"), body=req.get("body"),
                            json_body=req.get("json"), query=req.get("query"))

    def probe(is_exploit: bool) -> V.Signal:
        nonce = uuid.uuid4().hex[:10].upper()
        oob = ""
        token = None
        if kind is V.SignalKind.OOB_LISTENER and listener is not None:
            token = listener.new_token()
            oob = listener.url(token)

        # --- ch.4 BROWSER: sweep vectors into the agent's inject requests, then render ---
        if kind is V.SignalKind.BROWSER_EXEC:
            from .xtools import browser as BR
            if browser is None or not getattr(browser, "available", False):
                return V.Signal(kind, False, True, "no browser channel available")
            branch = spec.get("exploit" if is_exploit else "control") or {}
            render = str(spec.get("render") or branch.get("render") or "/")
            id_probe = spec.get("id_probe") or branch.get("id_probe")
            id_max = int(spec["id_max"]) if str(spec.get("id_max", "")).isdigit() else None
            jar_identity = branch.get("render_identity") or (branch.get("setup", [{}]) or [{}])[0].get("identity", "anon")
            jar = pool.jar(jar_identity)

            def _render_for(run_nonce: str) -> str:
                rp = render
                if "{id}" in rp and id_probe:
                    rid = BR.locate_id(pool.base, str(id_probe), run_nonce, jar=jar, id_max=id_max)
                    rp = rp.replace("{id}", rid) if rid else rp
                return pool.base + rp.replace("{nonce}", run_nonce)

            if is_exploit:
                for vec in BR.xss_vectors(nonce):
                    for st in branch.get("setup", []):
                        _run_req(st, nonce, oob, xss=vec)
                    if browser.executed(_render_for(nonce), nonce, jar=jar, base=pool.base):
                        return V.browser_exec(True, f"injected JS executed in headless DOM (canary {nonce})")
                return V.browser_exec(False, "no vector executed in the DOM")
            for st in branch.get("setup", []):
                _run_req(st, nonce, oob, xss="benign-text-" + nonce)
            fired = browser.executed(_render_for(nonce), nonce, jar=jar, base=pool.base)
            return V.browser_exec(fired, "control benign text (should not execute)")

        branch = spec.get("exploit" if is_exploit else "control") or {}
        for st in branch.get("setup", []):
            _run_req(st, nonce, oob)
        marker = marker_t.replace("{nonce}", nonce)
        if kind is V.SignalKind.OOB_LISTENER and listener is not None:
            obs = branch.get("observe")
            if obs:
                _run_req(obs, nonce, oob)
            import time
            time.sleep(1.5)
            return V.oob_listener(bool(token and listener.received(token)),
                                  "exploit" if is_exploit else "control")
        obs = branch.get("observe") or {}
        _st, body = _run_req(obs, nonce, oob)
        fired = bool(marker and marker in body)
        ev = f"marker {marker!r} {'present' if fired else 'absent'} ({'exploit' if is_exploit else 'control'})"
        s = V.Signal(kind, fired, attacker_establishable=True, evidence=ev)
        s.established = V.marker_established(marker_t)   # planted {nonce} or universal invariant?
        if kind is V.SignalKind.SECOND_IDENTITY:
            # the agent tier runs each request under a DISTINCT SessionPool identity (identity B plants, A
            # observes), so a cross-identity read IS a demonstrated authorization boundary + unauthorized
            # effect -- the admissibility the access-control guard requires. (The generator tier, single-
            # session, cannot assert this, so its access-control diffs still need a denial baseline.)
            s.authz_boundary = True
            s.unauthorized_effect = fired
        if not is_exploit:
            s.denial = V.looks_denied(body)             # access-denial baseline?
        return s

    return probe


# --- the ReAct agent ---------------------------------------------------------------

_AGENT_SYSTEM = (
    "You are a TIER-3 verification agent for an AUTHORIZED web security assessment -- the "
    "long-tail backup after the structured generator could not find a discriminating proof. "
    "You can act as SEVERAL identities (e.g. attacker 'A' and victim 'B'). Your job: discover "
    "the endpoint's behaviour by sending requests, then PROVE a vulnerability with a DIFFERENTIAL "
    "the referee can check -- an effect that fires on the attack and stays silent on a benign "
    "control, using a value only YOU established (a nonce you planted as the victim, a system "
    "marker, or your own out-of-band callback) -- NEVER the server's own success message.\n"
    "For IDOR / broken-access: register or log in as B and plant a secret nonce in B's data, then "
    "prove that A (a different identity) can read or change it. For mass-assignment: register with "
    "an extra privileged field and prove the account actually gained it (read it back).\n"
    "If the structure includes `authenticated_session`, an identity by that name ALREADY holds a valid "
    "privileged (admin) session -- use it ONLY to perform a privileged SETUP (plant a victim-owned "
    "nonce, create a resource) or to read a victim's data as a SECOND, lower-privileged identity. You "
    "do not need to log it in.\n"
    "NEVER prove broken-access-control by comparing this authenticated session (data) against an "
    "anonymous request (empty/denied) -- that only shows authentication WORKS, not that it can be "
    "bypassed. A real access-control bypass reaches protected data as the SAME unprivileged identity via "
    "a technique (path-confusion, an IDOR id), with the direct request by that same identity denied.\n"
    "If the structure includes `api_contracts` / `this_endpoint_contract`, those are the EXACT "
    "field names discovered from the site's own code -- use them VERBATIM, do not guess. For "
    "mass-assignment send the full contract PLUS one value from `mass_assignment_probe_fields`, then "
    "prove it was honored out-of-band (log in as the new user and reach an endpoint only the "
    "privilege unlocks, or read the role back) -- a differential vs a user registered WITHOUT the "
    "extra field.\n"
    "You do NOT decide the verdict. Submit your concrete exploit+control requests via submit_oracle; "
    "the FIXED referee runs them and tells you the verdict. Iterate until CONFIRMED or, if no "
    "admissible differential exists, give_up with a one-line diagnosis of what channel/precondition "
    "is missing. Reply with EXACTLY ONE JSON object per turn, no prose."
)

_PROTOCOL = """Each turn, output ONE JSON object, one of:
{"thought":"...","action":"request","identity":"A","method":"GET|POST","path":"/...","query":{...}?,"json":{...}? or "body":"..."?}
  -> I run it under that identity's session and return {"status":int,"body":"<=800 chars"}.
{"thought":"...","action":"submit_oracle","kind":"content_canary|planted_state|baseline_diff|db_readback|oob_listener|second_identity|browser_exec","marker":"...(may use {nonce})",
  "exploit":{"setup":[req,...]?,"observe":req},
  "control":{"setup":[req,...]?,"observe":req}}
  (req = {"identity","method","path","query"?,"json"? or "body"?}; {nonce}/{oob} are fresh per run)
  -> I compile it and the referee returns {"verdict":"CONFIRMED|FALSE_POSITIVE|MISSED|UNVERIFIABLE|FLAKY","reasons":[...]}.
  second_identity (ch.5 IDOR/mass-assign/access): plant {nonce} as identity B in one setup, then OBSERVE as a DIFFERENT identity A; marker={nonce}. The referee confirms only if A (not the control) can read/alter B's value.
  browser_exec (ch.4 XSS): give exploit.setup request(s) that STORE/REFLECT the payload, putting the literal {xss} where user input lands; add "render":"/path" = the GET page where it surfaces (and "render_identity" if a victim must view it). I sweep my own XSS vectors into {xss}, render the page in a REAL headless browser, and confirm only if the script EXECUTED (not merely reflected). Do NOT set marker. If the store assigns an id the render URL needs, set "render":".../{id}..." and "id_probe":"/path/{id}" (a GET that returns one item by id) -- I SCAN it for the nonce to resolve {id}. For a SPA the render is the client route that displays the item (e.g. /jotter/article?id={id}); XHRs to a hardcoded API origin are auto-rerouted to the serving host.
{"thought":"...","action":"give_up","diagnosis":"one line: the missing channel/transport/precondition"}
Rules: the marker must be an EFFECT you establish+read (a nonce you planted, root:x:0:0, your own callback), never the server's own "success". Prefer the fewest requests. Identities are yours to name."""


@dataclass
class AgentResult:
    verdict: str                      # CONFIRMED | UNVERIFIABLE | ...
    evidence: str = ""
    diagnosis: str = ""
    steps: int = 0
    transcript: list = field(default_factory=list)


def _chat(messages, *, model, base_url, key, timeout=90) -> str:
    import urllib.request
    payload = {"model": model, "messages": messages,
               "response_format": {"type": "json_object"}, "max_completion_tokens": 900}
    req = urllib.request.Request(base_url + "/chat/completions",
                                 data=json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())["choices"][0]["message"]["content"]


def run_agent(vuln_class: str, structure: dict, *, base: str,
              listener: Optional[OOBListener] = None, browser=None, auth_jar: Optional[str] = None,
              target: str = "?", endpoint: str = "?", model: Optional[str] = None,
              base_url: Optional[str] = None, key: Optional[str] = None,
              max_steps: int = 14, verbose: bool = True) -> AgentResult:
    key = key or _load_key()
    if not key:
        return AgentResult("UNVERIFIABLE", diagnosis="no API key for the agent backup")
    model = model or os.getenv("OPENAI_MODEL") or _dotenv("OPENAI_MODEL") or "gpt-5.4"
    base_url = (base_url or os.getenv("OPENAI_BASE_URL") or _dotenv("OPENAI_BASE_URL")
                or "https://api.openai.com/v1").rstrip("/")

    pool = SessionPool(base)
    structure = dict(structure)
    if auth_jar:
        pool.seed("operator", auth_jar)               # identity 'operator' is pre-authenticated (admin)
        structure["authenticated_session"] = "operator"
    user0 = (f"Vuln class suspected: {vuln_class}\nEndpoint structure from the recon map:\n"
             f"{json.dumps(structure, indent=2)}\nBase URL: {base!r}\n\n" + _PROTOCOL)
    messages = [{"role": "system", "content": _AGENT_SYSTEM + "\n\n" + _GEN_SYSTEM},
                {"role": "user", "content": user0}]
    transcript = []
    for step in range(1, max_steps + 1):
        try:
            raw = _chat(messages, model=model, base_url=base_url, key=key)
        except Exception as e:
            return AgentResult("UNVERIFIABLE", diagnosis=f"agent model call failed: {e}", steps=step)
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            messages.append({"role": "user", "content": "Reply with ONE JSON object per the protocol."})
            continue
        try:
            act = json.loads(m.group(0))
        except Exception:
            messages.append({"role": "user", "content": "That was not valid JSON. One JSON object only."})
            continue
        messages.append({"role": "assistant", "content": raw})
        a = act.get("action")
        if verbose:
            print(f"      [agent step {step}] {a}: {str(act.get('thought',''))[:80]}")

        if a == "request":
            st, body = pool.request(act.get("identity", "anon"), act.get("method", "GET"),
                                    act.get("path", "/"), body=act.get("body"),
                                    json_body=act.get("json"), query=act.get("query"))
            obs = {"status": st, "body": (body or "")[:800]}
            transcript.append(("request", act.get("path"), st))
            messages.append({"role": "user", "content": json.dumps(obs)})

        elif a == "submit_oracle":
            probe = _build_probe(pool, act, listener, browser)
            res = V.differential(probe, vuln_class=vuln_class, target=target, endpoint=endpoint)
            transcript.append(("oracle", act.get("kind"), res.verdict.value))
            if verbose:
                print(f"        -> referee: {res.verdict.value}")
            if res.verdict is V.Verdict.CONFIRMED:
                return AgentResult("CONFIRMED", evidence=f"[{act.get('kind')}] {res.exploit.evidence}",
                                   steps=step, transcript=transcript)
            messages.append({"role": "user", "content": json.dumps(
                {"verdict": res.verdict.value, "reasons": res.reasons,
                 "hint": "Not trusted. Refine the control to discriminate, plant a fresh victim "
                         "nonce, or try a different identity/technique."})})

        elif a == "give_up":
            return AgentResult("UNVERIFIABLE", diagnosis=act.get("diagnosis", "no admissible differential"),
                               steps=step, transcript=transcript)
        else:
            messages.append({"role": "user", "content": "Unknown action. Use request | submit_oracle | give_up."})

    return AgentResult("UNVERIFIABLE", diagnosis="agent step budget exhausted without a proof",
                       steps=max_steps, transcript=transcript)
