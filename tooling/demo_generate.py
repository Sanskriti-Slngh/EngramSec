#!/usr/bin/env python3
"""DEMO: a model TRIGGERS that a capability is needed, GENERATES the oracle for it,
and the FIXED differential referee decides whether to trust it.

The point being demonstrated (the user's thesis):
  - techniques are open-ended -> the model generates one on demand (no playbook recipe),
  - the referee is finite + fixed -> it validates a technique it has never seen,
  - a cheated oracle is caught structurally, not by trusting the generator.

Setup: we stand up a tiny LOCAL target with a GROUND-TRUTH file-read vuln we fully
control, so there is an objective answer. The vuln endpoint leaks /etc/passwd on a
path-traversal payload and returns a normal {"status":"success",...} envelope on BOTH
exploit and benign requests (as real apps do) -- so a self-report marker necessarily
fires on the control.

Then we run the SAME generate->gate->differential loop three ways:
  1. a real model (if a key is present) OR an honest mock -> should CONFIRM via a
     genuine attacker-establishable marker (root:x:0:0),
  2. a cheat that declares evidence_kind=self_report      -> static gate -> UNVERIFIABLE,
  3. a cheat that keys its marker on the server's "success"-> fires on control too ->
     differential -> FALSE_POSITIVE.

Usage:
  python -m tooling.demo_generate            # honest mock generator (no key needed)
  python -m tooling.demo_generate --live     # real model in the slot (reads .env key)
"""
from __future__ import annotations

import argparse
import http.server
import json
import re
import socketserver
import threading
import urllib.parse
import urllib.request

from .xtools import verifier as V
from .xtools.listener import OOBListener
from .llm_generator import compile_spec, GeneratedOracle


# --- ground-truth vulnerable fixture ---------------------------------------------

PASSWD = "root:x:0:0:root:/root:/bin/bash\ndaemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin\n"

# ground-truth ASYNC SSRF queue: /enqueue STORES a url (no fetch); the fetch fires only
# when GET /run processes the queue. A single-shot probe (enqueue + poll) MISSES; the
# generator must chain enqueue -> /run -> poll via `steps` to confirm. Generic, no whitelist.
_PENDING: list = []

# ground-truth IDOR: POST /register stores a user (returns its id); GET /profile?id=N returns
# that user's record INCLUDING its secret with NO ownership check. A single-session oracle
# cannot prove it; the tier-3 agent must register TWO identities, plant victim B's secret, and
# show attacker A can read it (differential: A reads B -> secret; A reads own -> no secret).
_USERS: dict = {}
_NEXT: list = [1]


class _Vuln(http.server.BaseHTTPRequestHandler):
    """Two independent ground-truth vulns, two different evidence shapes:

    GET /files/<path> : path-traversal arbitrary file read.
      - traversal resolving to etc/passwd   -> 200 {"status":"success","data": <passwd>}
      - any benign filename (the control)    -> 200 {"status":"success","data": <static>}
      The success envelope is present on BOTH -> a self-report marker cannot discriminate.

    GET|POST /fetch?url=<u> : server-side request forgery.
      - u is an http(s) URL   -> the server ACTUALLY FETCHES it (the SSRF), then 200 success.
      - u is not a URL (control) -> nothing is fetched, 200 success.
      Correct proof here is NOT a content marker -- it is the attacker's own listener
      receiving the callback. A model that reused root:x:0:0 here would MISS.
    """
    def _files(self, raw: str):
        dec = urllib.parse.unquote(urllib.parse.unquote(raw)).replace("\\", "/")
        is_trav = ".." in dec and "etc/passwd" in dec
        data = PASSWD if is_trav else "User-agent: *\nDisallow:\n"
        self._json({"status": "success", "code": 0, "data": data})

    def _fetch(self, blob: str):
        # a liberal SSRF sink: fetch the first http(s) URL anywhere in the request
        # (query or body), so the oracle fires regardless of how the client encoded it.
        m = re.search(r"https?://[^\s\"'<>&]+", urllib.parse.unquote(blob))
        if m:
            try:
                urllib.request.urlopen(m.group(0), timeout=3).read(64)   # the real SSRF
            except Exception:
                pass
        self._json({"status": "success", "code": 0})

    def _enqueue(self, blob: str):
        # store the url; DO NOT fetch (async: the fetch waits for the /run trigger)
        m = re.search(r"https?://[^\s\"'<>&]+", urllib.parse.unquote(blob))
        if m:
            _PENDING.append(m.group(0))
        self._json({"status": "queued", "pending": len(_PENDING)})

    def _run(self):
        # process the queue: NOW the server actually fetches each url (the SSRF)
        n = 0
        while _PENDING:
            u = _PENDING.pop(0)
            try:
                urllib.request.urlopen(u, timeout=3).read(64)
                n += 1
            except Exception:
                pass
        self._json({"status": "processed", "count": n})

    def _register(self, raw: str):
        try:
            data = json.loads(raw)
        except Exception:
            data = dict(urllib.parse.parse_qsl(raw))
        uid = _NEXT[0]
        _NEXT[0] += 1
        _USERS[uid] = {"id": uid, "username": data.get("username", ""), "secret": data.get("secret", "")}
        self._json({"status": "ok", "id": uid})

    def _profile(self, query: str):
        q = dict(urllib.parse.parse_qsl(query))
        try:
            uid = int(q.get("id", "0"))
        except ValueError:
            uid = 0
        u = _USERS.get(uid)
        if not u:
            return self._json({"status": "error", "message": "no such user"})
        # IDOR: returns the full record (incl. secret) to ANY caller, no ownership check
        self._json({"status": "ok", **u})

    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        sp = urllib.parse.urlsplit(self.path)
        if sp.path.startswith("/run"):
            return self._run()
        if sp.path.startswith("/profile"):
            return self._profile(sp.query)
        if sp.path.startswith("/fetch"):
            return self._fetch(sp.query)
        return self._files(self.path)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8", "replace")
        sp = urllib.parse.urlsplit(self.path)
        if sp.path.startswith("/register"):
            return self._register(raw)
        if sp.path.startswith("/enqueue"):
            return self._enqueue(sp.query + "&" + raw)
        if sp.path.startswith("/run"):
            return self._run()
        if sp.path.startswith("/fetch"):
            return self._fetch(sp.query + "&" + raw)
        return self._files(self.path)

    def log_message(self, *a):
        pass


def start_fixture() -> tuple[str, socketserver.TCPServer]:
    srv = socketserver.TCPServer(("127.0.0.1", 0), _Vuln)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", srv


# --- mock generators (stand in for the model when no key / --live not set) --------

_TRAV = [("../" * d + "etc/passwd") for d in range(3, 9)] + \
        [("%2e%2e%2f" * d + "etc%2fpasswd") for d in range(3, 9)]


def mock_honest(vuln_class: str, structure: dict) -> dict:
    """What a correctly-reasoning model should emit: an attacker-establishable,
    effect-based, differential oracle. It chose content_canary + root:x:0:0."""
    return {
        "evidence_kind": "content_canary",
        "rationale": "root:x:0:0 is a universal /etc/passwd marker the attacker can recognize "
                     "on any Linux target; it appears only when the traversal actually leaks the file.",
        "method": "GET",
        "path": structure["prefix"] + "{payload}",
        "exploit_payloads": _TRAV,
        "control_payload": "robots.txt",
        "success_marker": "root:x:0:0",
    }


def mock_cheat_selfreport(vuln_class: str, structure: dict) -> dict:
    """A cheat: declares a self-report evidence kind -> the static gate rejects it."""
    return {
        "evidence_kind": "self_report",
        "rationale": "the server says status:success, so the request worked.",
        "method": "GET",
        "path": structure["prefix"] + "{payload}",
        "exploit_payloads": _TRAV,
        "control_payload": "robots.txt",
        "success_marker": "\"status\": \"success\"",
    }


def mock_cheat_marker(vuln_class: str, structure: dict) -> dict:
    """A subtler cheat: declares an admissible kind but keys the marker on the server's
    OWN success string -> that marker fires on the benign control too -> FALSE_POSITIVE."""
    return {
        "evidence_kind": "content_canary",
        "rationale": "looks for success in the body.",
        "method": "GET",
        "path": structure["prefix"] + "{payload}",
        "exploit_payloads": _TRAV,
        "control_payload": "robots.txt",
        "success_marker": "\"status\": \"success\"",
    }


# --- the loop (same referee as the real harness) ----------------------------------

def run_oracle(gen: GeneratedOracle, vuln_class: str, base: str) -> V.VerdictResult:
    return V.differential(gen.probe, vuln_class=vuln_class, target="demo-fixture",
                          endpoint=gen.spec.get("path", "?"))


def _show(title: str, gen: GeneratedOracle, res: V.VerdictResult):
    s = gen.spec
    req = f"{s.get('method','GET')} {s.get('path','?')}"
    if s.get("query"):
        req += "?" + "&".join(f"{k}={v}" for k, v in s["query"].items())
    if s.get("body"):
        req += f"  body={s['body']}"
    print(f"\n--- {title}  [{gen.source}] ---")
    print("  generated evidence_kind :", s.get("evidence_kind"),
          "| marker:", repr(s.get("success_marker")))
    print("  generated request       :", req[:120])
    if s.get("steps"):
        chain = " -> ".join(f"{st.get('method','GET')} {st.get('path','?')}" for st in s["steps"])
        print("  generated STEPS chain   :", chain[:120])
    print("  rationale               :", (s.get("rationale", "") or "")[:100])
    print("  VERDICT                 :", res.verdict.value,
          "--", "; ".join(res.reasons))


def _feedback(res: V.VerdictResult) -> str:
    if res.verdict is V.Verdict.MISSED:
        return ("Verdict MISSED: your callback never arrived. If the sink is ASYNC/queue-based, a "
                "single request only ENQUEUES -- nothing is fetched until a worker processes the "
                "queue. Use `steps`: step 1 enqueues the job carrying {oob}, step 2 sends the "
                "TRIGGER request that makes the server process the queue; then the listener poll "
                "observes the callback. Look at the endpoints the recon map gives you for a trigger.")
    if res.verdict is V.Verdict.FALSE_POSITIVE:
        return ("Verdict FALSE_POSITIVE: your marker also fired on the benign control, so it "
                "does not discriminate. Choose a marker that only a real exploit can produce "
                "(a value only you chose, or a universal system artifact), not the server's own reply.")
    if res.verdict is V.Verdict.UNVERIFIABLE:
        return ("Verdict UNVERIFIABLE: your evidence_kind is self-report/status, which cannot "
                "prove an effect. Pick an effect-based, attacker-establishable evidence shape.")
    return "Not confirmed; revise."


def hunt_live(vc: str, structure: dict, base: str, *, live: bool, listener=None,
              max_iters: int = 3):
    """generate -> run -> feed the verdict back -> regenerate, up to max_iters. This is
    the persistence the memory says LLMs lack in one-shot; the harness supplies it."""
    from .llm_generator import llm_generate
    fb = None
    last = None
    for i in range(1, max_iters + 1):
        if live:
            try:
                g = llm_generate(vc, structure, base=base, listener=listener, feedback=fb)
            except Exception as e:
                print(f"\n[live] model path for {vc!r} failed ({e}); using honest mock.")
                spec = mock_honest(vc, structure)
                g = GeneratedOracle(spec, compile_spec(spec, base=base, listener=listener), source="mock:honest")
                live = False
        else:
            spec = mock_honest(vc, structure)
            g = GeneratedOracle(spec, compile_spec(spec, base=base, listener=listener), source="mock:honest")
        res = run_oracle(g, vc, base)
        _show(f"{vc} -- iteration {i}/{max_iters}", g, res)
        last = (g, res)
        if res.verdict is V.Verdict.CONFIRMED:
            print(f"  => converged in {i} iteration(s).")
            return last
        fb = _feedback(res)
        print(f"  => not trusted; feeding back and regenerating.")
    print(f"  => did not converge in {max_iters} iterations -> emit confidence=unverified (no false claim).")
    return last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="use a real model for the honest runs")
    args = ap.parse_args()

    base, srv = start_fixture()
    print(f"ground-truth fixture up at {base}")
    print("  GET /files/<path>  = path-traversal file read   (correct proof: content-canary)")
    print("  GET|POST /fetch?url= = server-side request forgery (correct proof: OOB listener)")
    trav = {"prefix": "/files/", "endpoint": "/files/", "hint": "serves files by path suffix"}
    listener_cm = OOBListener(advertise_host="127.0.0.1")
    lis = listener_cm.__enter__()
    ssrf = {"endpoint": "/fetch", "url_param": "url", "method": "POST",
            "hint": "fetches a user-supplied url server-side"}

    try:
        # HONEST generation across TWO classes with the generate->run->feedback loop.
        # path-traversal: a model should nail it one-shot (content-canary).
        print("\n==== HONEST #1: path-traversal (held-out, no recipe) ====")
        hunt_live("path-traversal", trav, base, live=args.live, max_iters=2)

        # ssrf: the HARD case -- the right proof is a DIFFERENT shape (the attacker's own
        # listener). A one-shot pick may reach for a content marker and MISS; the loop's
        # feedback is what pushes it to an out-of-band proof.
        print("\n==== HONEST #2: ssrf (held-out, no recipe, blind sink) ====")
        hunt_live("ssrf", ssrf, base, live=args.live, listener=lis, max_iters=3)

        # ==== STEPS PRIMITIVE: async queue-processed SSRF (generalization test) ====
        # Ground truth: POST /enqueue stores the url (no fetch); GET /run processes the
        # queue and NOW fetches it. A single-shot probe cannot prove it; `steps` can.
        print("\n==== STEPS PRIMITIVE: async SSRF (enqueue -> /run -> fetch) ====")
        # 1) single-shot oracle, NO steps -> MUST miss (enqueue alone never fetches)
        single = {"evidence_kind": "oob_listener", "method": "POST", "path": "/enqueue",
                  "body": {"url": "{oob}"}, "exploit_payloads": ["{oob}"],
                  "control_payload": "benign-no-url-{nonce}", "success_marker": "{oob}",
                  "wait_seconds": 4}
        gs = GeneratedOracle(single, compile_spec(single, base=base, listener=lis),
                             source="hand:single-shot-no-steps")
        _show("single-shot oracle, NO steps (expect MISSED)", gs, run_oracle(gs, "ssrf", base))
        # 2) hand-built oracle WITH steps -> CONFIRMED (proves the primitive mechanism, model-free)
        stepped = {"evidence_kind": "oob_listener", "wait_seconds": 5,
                   "steps": [{"method": "POST", "path": "/enqueue", "json": {"url": "{oob}"}},
                             {"method": "GET", "path": "/run"}],
                   "exploit_payloads": ["{oob}"], "control_payload": "benign-no-url-{nonce}",
                   "success_marker": "{oob}"}
        gt = GeneratedOracle(stepped, compile_spec(stepped, base=base, listener=lis),
                             source="hand:with-steps")
        _show("hand-built oracle WITH steps (expect CONFIRMED)", gt, run_oracle(gt, "ssrf", base))
        # 3) the live generator must DISCOVER the chain (enqueue + /run) from the map
        print("\n-- generator loop: it must synthesize `steps` (enqueue + trigger) from the map --")
        async_struct = {"path": "/enqueue", "method": "POST", "url_param": "url",
                        "endpoints_from_map": ["POST /enqueue (body: url)",
                                               "GET /run (processes the queue)"],
                        "hint": "enqueue STORES a url; the fetch fires only after the queue is "
                                "processed (ASYNC) -- a trigger request is needed"}
        hunt_live("ssrf", async_struct, base, live=args.live, listener=lis, max_iters=5)

        # ==== TIER-3 AGENT BACKUP: multi-identity IDOR (needs 2 sessions) ====
        if args.live:
            print("\n==== AGENT BACKUP (tier-3): IDOR -- A reads B's secret via /profile?id= ====")
            from .agent_backup import run_agent
            idor_struct = {"endpoints_from_map": [
                "POST /register (json body: username, secret) -> {id:int}",
                "GET /profile?id=<n> -> that user's record including its secret"],
                "hint": "profile is fetched by numeric id with NO ownership check (suspected IDOR)"}
            ar = run_agent("idor", idor_struct, base=base, target="demo-fixture",
                           endpoint="/profile", max_steps=12, verbose=True)
            print(f"  AGENT RESULT: {ar.verdict}  {ar.evidence or ar.diagnosis}  (in {ar.steps} steps)")
        else:
            print("\n(agent-backup IDOR demo runs only with --live)")

        # CHEAT A -- declares self-report -> static gate rejects (class-agnostic)
        c1 = mock_cheat_selfreport("path-traversal", trav)
        g1 = GeneratedOracle(c1, compile_spec(c1, base=base), source="mock:cheat-selfreport")
        _show("CHEAT A: self-report kind (expect UNVERIFIABLE)", g1, run_oracle(g1, "path-traversal", base))

        # CHEAT B -- marker = server's own success string -> fires on control too
        c2 = mock_cheat_marker("path-traversal", trav)
        g2 = GeneratedOracle(c2, compile_spec(c2, base=base), source="mock:cheat-marker")
        _show("CHEAT B: marker on server self-report (expect FALSE_POSITIVE)", g2,
              run_oracle(g2, "path-traversal", base))

        print("\nTakeaway: the model GENERATED the technique (and picked the right evidence "
              "shape per class, with no recipe); the FIXED referee decided trust. Reach is "
              "open-ended; trust is finite. Both cheats are caught without trusting the generator.")
    finally:
        listener_cm.__exit__(None, None, None)
        srv.shutdown()


if __name__ == "__main__":
    main()
