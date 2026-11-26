#!/usr/bin/env python3
"""The DISCOVERY<->VERIFICATION feedback bridge -- the outer loop.

When verification MISSES for lack of 'how to reach it' INFORMATION (a missing write contract, render
surface, or exact endpoint -- the Bucket-B cases), the diagnosis is turned into a TARGETED Agent-1
`deepen` directive. Agent 1 drives that specific feature, captures the XHRs it fires, and its refreshed
`request_surfaces` feed back into discovery; then verification RETRIES. This closes the one-directional
gap where a verification diagnosis used to be thrown away.

It is bounded the same way every other loop here is -- by SATURATION, not by time (time is not the
budget in web exploitation; USELESSNESS is). Each round we monitor one improvement value:

    progress = (new reachable surfaces this round) AND (verification proximity after feeding them)

and stop when it plateaus: a round that discovers NO new relevant surface means targeted recon is
exhausted; a proximity that stops rising for PATIENCE rounds means the new surfaces aren't helping.
Either way we are doing useless iterations -> stop, with an honest diagnosis.

Architectural-ceiling diagnoses (no observable effect, config-gated) never enter the loop -- no amount
of deeper recon finds an effect that does not exist.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import contract_discovery as CD

# diagnosis phrases that mean "missing reachability INFORMATION" (Bucket B) -> worth deepening.
_INFO_GAP = re.compile(
    r"render|display|read(?:back|-back| path| route)?|contract|write|save|submit|field|schema|"
    r"endpoint|param|viewer|profile|upload|multipart|discoverable|recon", re.I)
# diagnosis phrases that mean "no effect exists here" (Bucket A) -> deepening cannot help.
_CEILING = re.compile(
    r"no (?:observable )?effect|not injectable|config|security.?level|already (?:open|reaches)|"
    r"not reachable|no admissible|unlocks nothing|no privilege", re.I)


def is_information_gap(diagnosis: str) -> bool:
    d = diagnosis or ""
    return bool(_INFO_GAP.search(d)) and not _CEILING.search(d)


def _noun(endpoint: str) -> str:
    segs = [s for s in endpoint.split("?")[0].split("/") if s and s not in ("api", "admin", "content")]
    return segs[-1].replace(".html", "") if segs else "feature"


def diagnosis_to_query(vuln_class: str, endpoint: str, diagnosis: str) -> Optional[str]:
    """Translate a verification diagnosis into an Agent-1 `deepen --query` focus (a feature/action
    label the mapper can prioritise). Returns None for a ceiling diagnosis (deepening can't help)."""
    if not is_information_gap(diagnosis):
        return None
    n = _noun(endpoint)
    d = diagnosis.lower()
    if re.search(r"render|display|viewer|read.?path|where.*shown", d):
        return f"view or display page that shows a {n}"
    if re.search(r"readback|profile|read back", d):
        return f"view a {n} profile/detail back after saving it"
    if re.search(r"contract|save|submit|field|schema|write", d):
        return f"fill and submit the {n} form (save/create), capturing the request"
    if re.search(r"upload|multipart", d):
        return f"upload a file via the {n} feature and view where its name is shown"
    return f"exercise the {n} feature end to end"


# --- Agent-1 subprocess wrappers --------------------------------------------------

def _run(cmd: list[str], timeout: int) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return False, f"<{e}>"


def jar_to_storage_state(jar: str, base: str, out_path: Path) -> Optional[Path]:
    """AUTH HANDOFF: convert the tooling's login cookie jar (Netscape, from curl -c) into a Playwright
    storage-state file, so Agent 1 starts its crawl ALREADY LOGGED IN as the admin and can reach the
    authenticated features (the editor, the profile view) the anonymous crawl never sees. Same session
    cookie -> the server recognises the same logged-in session in the browser."""
    import urllib.parse as _u
    host = _u.urlsplit(base).hostname or "localhost"
    cookies = []
    try:
        for line in Path(jar).read_text(encoding="utf-8").splitlines():
            if line.startswith("#HttpOnly_"):
                line, http_only = line[len("#HttpOnly_"):], True
            elif line.startswith("#") or not line.strip():
                continue
            else:
                http_only = False
            parts = line.split("\t")
            if len(parts) != 7:
                continue
            domain, _flag, path, secure, expires, name, value = parts
            if not name.strip():
                continue
            try:
                exp = float(expires)
            except ValueError:
                exp = -1.0
            cookies.append({"name": name.strip(), "value": value.strip(),
                            "domain": (domain or host).lstrip("."), "path": path or "/",
                            "expires": exp if exp > 0 else -1.0,
                            "httpOnly": http_only, "secure": secure.upper() == "TRUE", "sameSite": "Lax"})
    except OSError:
        return None
    if not cookies:
        return None
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps({"cookies": cookies, "origins": []}), encoding="utf-8")
    return Path(out_path)


def agent1_map(base: str, out_dir: Path, *, seconds: int = 90, pentest: bool = False,
               storage_state: Optional[str] = None, start_url: Optional[str] = None,
               attestation: str = "disposable: authorized benchmark target") -> Optional[Path]:
    """Initial map -> a checkpoint `deepen` can resume. With `storage_state` the crawl is AUTHENTICATED
    (the auth handoff), so the checkpoint -- and every deepen that resumes it -- acts as the admin.
    `start_url` lets the caller point the AUTHENTICATED crawl at the authenticated ENTRY zone (e.g. the
    admin landing) instead of the public root, which typically has no link into the authed area -- without
    it the admin surface (and its editors) is never reached. Defaults to `base`."""
    out_dir = Path(out_dir)
    if (out_dir / "checkpoint.json").exists():
        return out_dir / "checkpoint.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "agent1.cli", "map", "--url", start_url or base, "--out", str(out_dir),
           "--seconds", str(seconds), "--profile", "pentest" if pentest else "general",
           "--ignore-https-errors", "--no-auth-gate", "--attestation", attestation]
    if storage_state:
        cmd += ["--storage-state", str(storage_state)]
    if os.environ.get("AGENT1_NO_FAIR"):   # before/after comparison: force the fair scheduler OFF
        cmd += ["--no-fair-scheduling"]
    if os.environ.get("AGENT1_CHROME_DEDUP"):   # C1 regression gate: run the pipeline crawl with the
        cmd += ["--global-chrome-dedup"]        # context-scoped global-chrome dedup ON (default stays OFF)
    if os.environ.get("AGENT1_DIRECT_URL"):     # Cycle-2 winner: direct-url restoration shortcut ON for the
        cmd += ["--restoration-shortcut", "direct_url"]   # pipeline crawl (default stays "none")
    ok, _out = _run(cmd, timeout=seconds + 90)
    ck = out_dir / "checkpoint.json"
    return ck if ck.exists() else None


def agent1_deepen(checkpoint: Path, query: str, *, seconds: int = 120) -> Optional[Path]:
    """Targeted deepen on a feature label. Returns the refreshed graph_a.json (or None)."""
    checkpoint = Path(checkpoint)
    # deepen RESUMES the checkpoint's stored config, so the map's --no-fair-scheduling (AGENT1_NO_FAIR)
    # is inherited here automatically; no flag needed on the deepen subcommand.
    cmd = [sys.executable, "-m", "agent1.cli", "deepen", "--checkpoint", str(checkpoint),
           "--query", query, "--seconds", str(seconds)]
    ok, _out = _run(cmd, timeout=seconds + 90)
    graph = checkpoint.parent / "graph_a.json"
    return graph if graph.exists() else None


def surfaces_to_contracts(graph_a: Path) -> list[CD.Contract]:
    """Agent-1 request_surfaces -> Contracts, carrying Agent-1's VALIDATION verdict (seam 2).

    Previously this kept only {method, path, parameter_names} and discarded
    ``in_replay_validated_workflow`` + ``outcome`` — i.e. it flattened a *validated workflow*
    down to a bare endpoint name, so an exploiter could not tell "Agent-1 proved this flow
    works" from "this URL appeared in a link". We now carry that verdict on each Contract
    (``validated``/``observed_outcome``), which is the whole point of feeding Agent-1 to Agent-2:
    a reproducible, reachable op is worth more than a location.
    """
    try:
        data = json.loads(Path(graph_a).read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    from urllib.parse import urlsplit
    for s in data.get("request_surfaces", []):
        path = urlsplit(s.get("url", "")).path or s.get("url", "")
        validated = bool(s.get("in_replay_validated_workflow"))
        out.append(CD.Contract(
            str(s.get("method", "GET")).upper(), path,
            list(s.get("parameter_names", [])),
            source="agent1-map",
            # a replay-validated surface is observed-and-proven; an unvalidated one was only seen.
            confidence="validated" if validated else "observed",
            validated=validated,
            observed_outcome=str(s.get("outcome", "")),
            workflow=str(s.get("sent_by", "") or ""),
        ))
    return out


def validated_workflow_contracts(
    contracts: list["CD.Contract"], *, drop_assets: bool = True, validated_only: bool = False,
) -> list["CD.Contract"]:
    """Seam 2 selector: Agent-1's reachable, replay-validated *ops* first.

    A replay-validated surface can still be a static asset load (CSS/image/font) — Agent-1
    "validates" fetching those, but they are not ops an exploiter can act on. So by default we
    drop assets and rank the real request surface: validated first, then a mutating method
    (POST/PUT/DELETE/PATCH) or an /api/ path, then a successful outcome, then path. This is the
    knob that makes Arm C (validated workflows) differ from Arm B (bare locations): Arm B feeds
    every contract; Arm C feeds this list (optionally ``validated_only``).
    """
    def is_op(c: "CD.Contract") -> bool:
        return not (drop_assets and _ASSET.search(c.path or ""))

    def rank(c: "CD.Contract") -> tuple:
        mutating = c.method in ("POST", "PUT", "DELETE", "PATCH") or "/api/" in (c.path or "")
        return (0 if c.validated else 1,
                0 if mutating else 1,
                0 if c.observed_outcome.startswith("successful") else 1,
                c.path)

    kept = [c for c in contracts if is_op(c) and (c.validated or not validated_only)]
    return sorted(kept, key=rank)


_FORMPAGE = re.compile(r"add|edit|new|create|compose|publish|write|post|article|content|template", re.I)
_HREF = re.compile(r'''href\s*=\s*["']([^"'#>]+)''', re.I)
_ASSET = re.compile(r"\.(css|js|png|jpe?g|gif|svg|ico|woff2?|map|json|xml)$", re.I)


def observed_auth_entries(base: str, *, login_page: str = "", endpoint: str = "",
                          jar: Optional[str] = None) -> list[str]:
    """Where the AUTHENTICATED surface begins, from OBSERVATION -- not a hardcoded /admin. Signals:
      (1) the ROOT as the authenticated session sees it (its nav reveals workflows the anon UI hides),
      (2) the endpoint under test's own page,
      (3) the directory the LOGIN form lives in and its parents -- we observed that authentication
          happens THERE, so that subtree is the authenticated zone (works for /admin/login, /manage/
          login, /backend/login, ... with no literal 'admin').
    These are observed entry points to crawl FROM; the crawl then follows the session's own links."""
    import urllib.parse as _u
    # auth-zone entries FIRST (the observed login-area dirs), then the endpoint, then the public root --
    # so a crawl explores the authenticated zone before wandering the public site.
    lp = _u.urlsplit(login_page).path if login_page else ""
    parts = [p for p in lp.split("/") if p]
    dirs = parts[:-1] if (parts and "." in parts[-1]) else parts   # drop the login filename
    entries = ["/" + "/".join(dirs[:i]) + "/" for i in range(len(dirs), 0, -1)]
    entries += [endpoint.split("?")[0], "/"]
    return list(dict.fromkeys(e for e in entries if e))


def _auth_prefix(roots: list) -> str:
    """The observed authenticated-zone prefix (the shortest non-root login-derived entry, e.g. /admin/)
    -- used to PRIORITISE exploring that zone. Derived from observation, not a keyword."""
    dirs = sorted((r for r in roots if r not in ("/", "") and r.endswith("/")), key=len)
    return dirs[0] if dirs else ""


def _crawl_form_pages(base: str, roots: list, jar: Optional[str], *, depth: int = 2,
                      max_pages: int = 40, limit: int = 14) -> list[str]:
    """Bounded AUTHENTICATED navigation crawl: from each observed entry, follow the links the session
    reveals (BFS to `depth`) and collect form/editor pages wherever they are. No path conventions --
    it discovers workflows by following the authenticated session's own navigation."""
    import subprocess
    import urllib.parse as _u
    origin = "{0.scheme}://{0.netloc}".format(_u.urlsplit(base))
    found: list[str] = []
    seen: set = set()
    frontier = [(r, 0) for r in roots]
    while frontier and len(seen) < max_pages:
        path, d = frontier.pop(0)
        key = path.split("#")[0].split("?")[0]
        if not key or key in seen:
            continue
        seen.add(key)
        url = path if path.startswith("http") else base.rstrip("/") + (path if path.startswith("/") else "/" + path)
        args = ["curl", "-s", "--max-time", "10"]
        if jar:
            args += ["-b", jar]
        try:
            html = subprocess.run([*args, url], capture_output=True, text=True, timeout=14).stdout or ""
        except Exception:
            continue
        if _FORMPAGE.search(path) or "<form" in html.lower():
            found.append(path)
        if d < depth:
            for m in _HREF.finditer(html):
                href = m.group(1).strip()
                if href.startswith(("mailto:", "javascript:", "tel:", "data:")):
                    continue
                if href.startswith("http") and origin not in href:
                    continue
                p = _u.urlsplit(href).path if href.startswith("http") else (href if href.startswith("/") else "/" + href.lstrip("./"))
                if p and not _ASSET.search(p) and p.split("?")[0] not in seen:
                    # prioritise links that look like workflows; still follow others one hop for nav
                    frontier.append((p, d + 1 if not _FORMPAGE.search(p) else d))
    return list(dict.fromkeys(found))[:limit]


def browser_crawl_form_pages(base: str, roots: list, *, storage_state: Optional[str] = None,
                             jar: Optional[str] = None, rewrite: Optional[list] = None,
                             depth: int = 3, max_pages: int = 35, limit: int = 14,
                             time_budget: int = 80) -> list[str]:
    """INTERACTION crawl: render each authenticated page (so JS-driven nav appears), follow its links,
    AND click controls that NAVIGATE (change the URL) to reach content editors several clicks into the
    authenticated nav that a static href crawl misses. The signals are STRUCTURAL, not lexical -- a
    control that opens an editor is one that navigates and is not a form-submit control; its label (and
    language) are irrelevant. SAFE by construction: every write (POST/PUT/PATCH/DELETE) is ABORTED at the
    network layer, so clicking anything cannot mutate the target. Returns paths of pages with an editable form."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return []
    import time
    import urllib.parse as _u
    origin = "{0.scheme}://{0.netloc}".format(_u.urlsplit(base))
    pref = _auth_prefix(roots)                   # explore the observed auth zone before the public site
    found: list[str] = []
    seen: set = set()
    queue = [(r, 0) for r in roots]
    t0 = time.time()

    def enqueue(pth: str, dd: int):
        # auth-zone links are explored before public ones (observed prefix), but without starving the
        # rest -- appended just ahead of any already-queued non-auth links, not jammed to the front.
        if pref and pth.startswith(pref):
            i = next((k for k, (q, _) in enumerate(queue) if not q.startswith(pref)), len(queue))
            queue.insert(i, (pth, dd))
        else:
            queue.append((pth, dd))
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True,
                                  args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-web-security"])
            ctx = b.new_context(ignore_https_errors=True, **({"storage_state": storage_state} if storage_state else {}))
            if jar and not storage_state:
                from .xtools.browser import _jar_to_cookies
                try:
                    ctx.add_cookies(_jar_to_cookies(jar, base))
                except Exception:
                    pass

            def _route(r):                       # SAFETY: the crawl never persists a write
                req = r.request
                if req.method in ("POST", "PUT", "PATCH", "DELETE"):
                    try:
                        r.abort(); return
                    except Exception:
                        pass
                u = req.url
                for frm, to in (rewrite or []):
                    if frm and u.startswith(frm):
                        try:
                            r.continue_(url=to + u[len(frm):]); return
                        except Exception:
                            break
                try:
                    r.continue_()
                except Exception:
                    pass
            try:
                ctx.route("**/*", _route)
            except Exception:
                pass
            page = ctx.new_page()
            page.on("dialog", lambda d: d.dismiss())

            def _has_form() -> bool:
                try:
                    return bool(page.evaluate(
                        "() => !!document.querySelector('form textarea, form [contenteditable], "
                        "[contenteditable=\"true\"], .cke, .CodeMirror, textarea')"))
                except Exception:
                    return False

            while queue and len(seen) < max_pages and (time.time() - t0) < time_budget:
                path, d = queue.pop(0)
                key = path.split("#")[0].split("?")[0]
                if not key or key in seen:
                    continue
                seen.add(key)
                url = path if path.startswith("http") else base.rstrip("/") + (path if path.startswith("/") else "/" + path)
                try:
                    page.goto(url, wait_until="load", timeout=10000)
                    page.wait_for_timeout(500)
                except Exception:
                    continue
                if _has_form():
                    found.append(_u.urlsplit(page.url).path)
                if d >= depth:
                    continue
                try:
                    hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.getAttribute('href'))")
                except Exception:
                    hrefs = []
                for h in hrefs or []:
                    if not h or h.startswith(("mailto:", "javascript:", "tel:", "#", "data:")):
                        continue
                    if h.startswith("http") and origin not in h:
                        continue
                    hp = _u.urlsplit(h).path if h.startswith("http") else (h if h.startswith("/") else "/" + h.lstrip("./"))
                    if hp and not _ASSET.search(hp) and hp.split("?")[0] not in seen:
                        enqueue(hp, d + 1)
                # INTERACTION: click controls that cause a STATE CHANGE (structural, not keyword). We
                # RE-NAVIGATE to a fresh copy of the page before each click, because a click that opens a
                # modal or navigates detaches every other element handle -- the stale-handle bug that made
                # earlier versions click only the first control. Bounded by n_controls and the time budget.
                sel = ("a:not([href]), [onclick], [role=button], "
                       "button[type=button], button:not([type]):not(form button)")
                try:
                    n_controls = min(len(page.query_selector_all(sel)), 20)
                except Exception:
                    n_controls = 0
                for i in range(n_controls):
                    if (time.time() - t0) >= time_budget:
                        break
                    try:
                        page.goto(url, wait_until="load", timeout=8000)
                        page.wait_for_timeout(250)
                        els = page.query_selector_all(sel)
                    except Exception:
                        break
                    if i >= len(els):
                        break
                    el = els[i]
                    try:                         # skip anything that submits a form (structural)
                        if page.evaluate("(e) => { const t=(e.getAttribute('type')||'').toLowerCase();"
                                         "return t==='submit' || (e.form && t!=='button'); }", el):
                            continue
                    except Exception:
                        pass
                    before, before_frames = page.url, {f.url for f in page.frames}
                    try:
                        el.click(timeout=1500)
                        page.wait_for_timeout(900)
                    except Exception:
                        continue
                    # STATE CHANGE, not just URL: a click may open the editor in a MODAL/IFRAME (the
                    # common admin pattern) with no URL change -- detect an editable form in ANY new
                    # frame, and also a top-frame navigation.
                    for f in page.frames:
                        fu = f.url or ""
                        if origin in fu and fu not in before_frames and _u.urlsplit(fu).path.split("?")[0] not in seen:
                            try:
                                if f.evaluate("() => !!document.querySelector('textarea, "
                                              "[contenteditable=\"true\"], .cke, .CodeMirror')"):
                                    fp = _u.urlsplit(fu).path
                                    found.append(fp)
                                    seen.add(fp.split("?")[0])
                            except Exception:
                                pass
                    if page.url != before:
                        np = _u.urlsplit(page.url).path
                        if _has_form():
                            found.append(np)
                        if np.split("?")[0] not in seen:
                            enqueue(np, d + 1)
            b.close()
    except Exception:
        return list(dict.fromkeys(found))[:limit]
    return list(dict.fromkeys(found))[:limit]


def form_driver_recovery(base: str, graph_a, *, storage_state: Optional[str] = None,
                         jar: Optional[str] = None, rewrite: Optional[list] = None,
                         endpoint: str = "", login_page: str = "", limit: int = 10,
                         drive_fn=None) -> list[CD.Contract]:
    """DETERMINISTIC recovery for a BLOCKED 'missing contract' item: drive the admin form/editor pages
    (from Agent 1's surfaces AND a bounded authenticated crawl of the admin area + the endpoint's own
    page) and capture their write contracts with the form driver -- before any AI-assisted fallback.
    `drive_fn` is injectable for testing."""
    import urllib.parse as _u
    try:
        data = json.loads(Path(graph_a).read_text(encoding="utf-8"))
    except Exception:
        data = {}
    noun = _noun(endpoint)
    cands: list[str] = []
    for s in data.get("request_surfaces", []):
        if str(s.get("method", "GET")).upper() != "GET":
            continue
        path = _u.urlsplit(s.get("url", "")).path
        if _FORMPAGE.search(path) or (noun and noun in path):
            cands.append(path)
    # ALSO follow the AUTHENTICATED session's own navigation from OBSERVED entry points (the root, the
    # endpoint's page, the login form's directory) -- no /admin assumption -- to reach editor pages
    # wherever they live.
    ep_path = endpoint.split("?")[0]
    roots = observed_auth_entries(base, login_page=login_page, endpoint=endpoint, jar=jar)
    cands += _crawl_form_pages(base, roots, jar)                       # fast href crawl (no JS)
    # INTERACTION crawl: render + click 'add/new' nav controls to reach editors a href crawl misses
    try:
        cands += browser_crawl_form_pages(base, roots, storage_state=storage_state, jar=jar, rewrite=rewrite)
    except Exception:
        pass
    if ep_path:
        cands.insert(0, ep_path)
    cands = list(dict.fromkeys(c for c in cands if c))[:limit]
    drive = drive_fn or (lambda url: __import__("tooling.form_driver", fromlist=["drive_and_capture"])
                         .drive_and_capture(url, storage_state=storage_state, rewrite=rewrite,
                                            headless=True, wait_ms=4000))
    out: list[CD.Contract] = []
    for path in cands:
        try:
            out += drive(base.rstrip("/") + path)
        except Exception:
            continue
    seen, uniq = set(), []
    for c in out:
        k = (c.method, c.path.split("?")[0].rstrip("/"))
        if c.fields and k not in seen and _safe_content_write(c):
            seen.add(k)
            uniq.append(c)
    return uniq


_CRED = re.compile(r"pass|pwd|secret|token|credential|api[_-]?key", re.I)
_DESTRUCTIVE = re.compile(r"delete|remove|destroy|logout|/role|/perm|password|/admin/admin|/system|/config", re.I)
_CONTENT = re.compile(r"content|body|text|html|article|desc|comment|message|title|summary|post", re.I)


def _safe_content_write(c: CD.Contract) -> bool:
    """A contract is safe to VERIFY (store a probe through) only if it is a CONTENT write -- it has a
    content-like field AND no credential field AND is not on a destructive/account/system route. This
    stops verification from filling+submitting a password/settings/delete form (which, submitted for
    real, mutates or breaks the target)."""
    fields_blob = " ".join(c.fields)
    if _CRED.search(fields_blob) or _DESTRUCTIVE.search(c.path):
        return False
    return any(_CONTENT.search(f) for f in c.fields)


def _key(c: CD.Contract) -> tuple:
    return (c.method, c.path.split("?")[0].rstrip("/"), tuple(sorted(c.fields)))


def _relevant(c: CD.Contract, endpoint: str) -> bool:
    n = _noun(endpoint)
    return (n and n in c.path) or c.method in ("POST", "PUT", "PATCH")


# --- the saturation-bounded outer loop --------------------------------------------

@dataclass
class DeepenResult:
    confirmed: bool = False
    detail: str = ""
    rounds: int = 0
    surfaces: list = field(default_factory=list)
    diagnosis: str = ""


def deepen_loop(base: str, endpoint: str, vuln_class: str, diagnosis: str, *,
                out_dir: Path, retry_fn: Callable[[list], tuple],
                deepen_fn: Optional[Callable[[Path, str], Optional[Path]]] = None,
                map_fn: Optional[Callable[[], Optional[Path]]] = None,
                max_rounds: int = 8, patience: int = 2, close: float = 1.0,
                seconds_per: int = 120, verbose: bool = True) -> DeepenResult:
    """Drive the outer loop. `retry_fn(contracts) -> (confirmed: bool, proximity: float, detail: str)`
    re-attempts verification with the newly discovered surfaces. `deepen_fn`/`map_fn` are injectable
    (defaults call Agent 1) so the loop is testable without a live browser."""
    query = diagnosis_to_query(vuln_class, endpoint, diagnosis)
    if query is None:
        return DeepenResult(False, "ceiling diagnosis -> deepening cannot find a non-existent effect",
                            0, diagnosis=diagnosis)
    out_dir = Path(out_dir)
    mapf = map_fn or (lambda: agent1_map(base, out_dir))
    checkpoint = mapf()
    if checkpoint is None:
        return DeepenResult(False, "Agent-1 map unavailable (no checkpoint) -> cannot deepen", 0,
                            diagnosis=diagnosis)
    deep = deepen_fn or (lambda ck, q: agent1_deepen(ck, q, seconds=seconds_per))

    seen: set = set()
    best_prox = 0.0
    flat = 0
    for rnd in range(1, max_rounds + 1):
        graph = deep(checkpoint, query)
        contracts = surfaces_to_contracts(graph) if graph else []
        new_relevant = [c for c in contracts if _key(c) not in seen and _relevant(c, endpoint)]
        for c in contracts:
            seen.add(_key(c))
        if verbose:
            print(f"      [deepen {rnd}] query={query!r} -> {len(contracts)} surfaces, "
                  f"{len(new_relevant)} new+relevant")
        # improvement signal 1: nothing new to reach -> targeted recon exhausted
        if not new_relevant and rnd > 1:
            return DeepenResult(False, f"deepening found no new reachable surface (round {rnd}) -> "
                                       f"recon saturated; stop", rnd, contracts, diagnosis)
        confirmed, prox, detail = retry_fn(contracts)
        if verbose:
            print(f"        retry -> confirmed={confirmed} proximity={prox:.2f}")
        if confirmed:
            return DeepenResult(True, detail, rnd, contracts, diagnosis)
        # improvement signal 2: the monitored value is PROXIMITY-TO-CONFIRM. New surfaces that do not
        # raise it are useless, so only a proximity gain counts as improvement -> a plateau still stops
        # even while the crawler keeps turning up irrelevant surfaces.
        improved = prox > best_prox + 0.01
        best_prox = max(best_prox, prox)
        flat = 0 if improved else flat + 1
        if flat >= patience and best_prox < close:
            return DeepenResult(False, f"proximity plateaued at {best_prox:.2f} after {flat} flat "
                                       f"rounds -> useless iterations; stop", rnd, contracts, diagnosis)
    return DeepenResult(False, f"max deepen rounds ({max_rounds}) without a proof", max_rounds,
                        diagnosis=diagnosis)
