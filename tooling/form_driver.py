#!/usr/bin/env python3
"""Rich-editor FORM DRIVER: drive a complex form/editor to SUBMIT and capture the write contract.

Agent 1's crawl discovers forms but doesn't reliably SUBMIT a complex JS editor (CKEditor, TinyMCE, a
contenteditable div, an iframe-bodied editor) -- the interaction-depth wall. This is a targeted
Playwright routine that does exactly that: load the authenticated session, open a page, fill EVERY
field and EVERY rich editor with a tagged marker, click the save/submit control, and capture the
POST/XHR it fires. The captured request IS the write contract (method, path, field names, encoding),
which the information agent / verifier needs to prove a stored-XSS or mass-assignment.

Generic by construction: it fills whatever inputs/editors the page has and clicks whatever save
control it exposes -- no per-site table. A marker tags our values so we can pick OUR submit out of
any incidental traffic.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import uuid
from typing import Optional

from . import contract_discovery as CD

_SUBMIT_RE = re.compile(r"save|submit|publish|update|create|confirm|apply|post\b|"
                        r"保存|提交|确定|确认|发布|更新|添加|新增", re.I)

# fill every editable field + rich editor; fire input/change so frameworks (Vue/React/CKEditor) sync.
_FILL_JS = r"""(m) => {
  const fire = el => { try { el.dispatchEvent(new Event('input',{bubbles:true}));
                             el.dispatchEvent(new Event('change',{bubbles:true})); } catch(e){} };
  document.querySelectorAll('input,textarea').forEach(el => {
    const t=(el.type||'text').toLowerCase();
    if (['hidden','submit','button','file','checkbox','radio','image','reset','search','password'].includes(t)) return;
    if (/pass|pwd|secret|token|csrf/i.test(el.name||el.id||'')) return;   // never touch credentials
    if (t==='email') el.value='drv'+m+'@example.com';
    else if (t==='number'||t==='range') el.value='1';
    else if (t==='url') el.value='http://example.com/'+m;
    else if (t==='date') el.value='2026-01-01';
    else el.value = m;
    fire(el);
  });
  document.querySelectorAll('[contenteditable="true"],[contenteditable=""]').forEach(el => {
    el.innerHTML = '<b>'+m+'</b>'; fire(el);
  });
  document.querySelectorAll('select').forEach(el => {
    if (el.options.length) { el.selectedIndex = Math.min(1, el.options.length-1); fire(el); }
  });
  return document.querySelectorAll('input,textarea,[contenteditable]').length;
}"""

_IFRAME_FILL_JS = r"""(m) => { const b=document.body;
  if (b && (b.isContentEditable || document.designMode==='on')) {
    b.innerHTML = '<b>'+m+'</b>';
    b.dispatchEvent(new Event('input',{bubbles:true})); return true; } return false; }"""


def _fill(page, marker: str) -> None:
    try:
        page.evaluate(_FILL_JS, marker)
    except Exception:
        pass
    for fr in page.frames:                       # CKEditor-style iframe-bodied editors
        if fr == page.main_frame:
            continue
        try:
            fr.evaluate(_IFRAME_FILL_JS, marker)
        except Exception:
            pass


def _submit(page) -> bool:
    """Click a save/submit control; fall back to requestSubmit (fires handlers, syncs editors)."""
    for sel in ("button[type=submit]", "input[type=submit]"):
        try:
            el = page.query_selector(sel)
            if el:
                el.click(timeout=2500)
                return True
        except Exception:
            pass
    try:
        page.get_by_role("button", name=_SUBMIT_RE).first.click(timeout=2500)
        return True
    except Exception:
        pass
    # any clickable element whose text looks like save
    try:
        for el in page.query_selector_all("button, a, input[type=button], [onclick], [role=button]"):
            txt = (el.inner_text() if el else "") or (el.get_attribute("value") or "")
            if txt and _SUBMIT_RE.search(txt):
                el.click(timeout=2500)
                return True
    except Exception:
        pass
    try:                                         # last resort: submit each form, firing its handlers
        return bool(page.evaluate("""() => { let n=0;
            document.querySelectorAll('form').forEach(f => { try { (f.requestSubmit?f.requestSubmit():f.submit()); n++; } catch(e){} });
            return n; }"""))
    except Exception:
        return False


def _to_contracts(captured: list, marker: str, api_prefix: str = "") -> list[CD.Contract]:
    out: list[tuple] = []
    for c in captured:
        pd = c.get("post_data") or ""
        path = urllib.parse.urlsplit(c["url"]).path
        fields: list[str] = []
        enc = "form"
        s = pd.strip()
        if s.startswith("{"):
            enc = "json"
            try:
                fields = list(json.loads(s).keys())
            except Exception:
                fields = []
        elif "multipart/form-data" in (c.get("content_type") or ""):
            enc = "multipart"
            fields = re.findall(r'name="([^"]+)"', pd)
        if not fields:
            fields = [k for k, _ in urllib.parse.parse_qsl(pd)]
        ct = CD.Contract(c["method"], path, list(dict.fromkeys(fields)), source="form-driver", confidence="observed")
        ct.encoding = enc                        # type: ignore[attr-defined]
        out.append((marker.lower() in pd.lower(), ct))
    out.sort(key=lambda x: not x[0])             # marker-carrying submits first (that's OUR write)
    return [ct for _tagged, ct in out if ct.fields]


def drive_and_capture(url: str, *, storage_state: Optional[str] = None, jar: Optional[str] = None,
                      base: Optional[str] = None, rewrite: Optional[list] = None, marker: Optional[str] = None,
                      headless: bool = True, wait_ms: int = 5000, dry_run: bool = True) -> list[CD.Contract]:
    """Open `url` as the authenticated session, fill all fields+editors, submit, and return the write
    contracts captured from the resulting POST/PUT/PATCH requests.

    dry_run=True (DEFAULT, SAFE): the write request is captured and then ABORTED -- we learn the contract
    (method/path/fields) WITHOUT the server ever processing it, so a credential/settings/delete form can
    never mutate the target. (Submitting those forms for real once changed siyucms's admin password and
    broke the run.) Set dry_run=False only when you intend the write to actually persist."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return []
    marker = marker or ("DRV" + uuid.uuid4().hex[:8].upper())
    captured: list = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless,
                                        args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-web-security"])
            kw = {"ignore_https_errors": True}
            if storage_state:
                kw["storage_state"] = storage_state
            ctx = browser.new_context(**kw)
            if jar and not storage_state:
                from .xtools.browser import _jar_to_cookies
                try:
                    ctx.add_cookies(_jar_to_cookies(jar, base or url))
                except Exception:
                    pass
            def _route(r):
                req = r.request
                if req.method in ("POST", "PUT", "PATCH", "DELETE"):
                    try:
                        captured.append({"method": req.method, "url": req.url,
                                         "post_data": req.post_data or "",
                                         "content_type": (req.headers or {}).get("content-type", "")})
                    except Exception:
                        pass
                    if dry_run:
                        try:
                            r.abort()                    # SAFE: capture the contract, never execute the write
                            return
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
            try:
                page.goto(url, wait_until="load", timeout=12000)
            except Exception:
                pass
            page.wait_for_timeout(900)
            _fill(page, marker)
            page.wait_for_timeout(300)
            _submit(page)
            page.wait_for_timeout(wait_ms)
            browser.close()
    except Exception:
        return _to_contracts(captured, marker)
    return _to_contracts(captured, marker)


if __name__ == "__main__":
    import sys
    u = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:61663/admin/template/editPost.html"
    for c in drive_and_capture(u, headless=True):
        print(f"  {c.method} {c.path} fields={c.fields} enc={getattr(c,'encoding','?')}")
