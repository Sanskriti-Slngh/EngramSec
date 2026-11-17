"""Shared generic form-login for the authenticated primitives. Handles the common
case: GET a login page, auto-extract any hidden *token* field, POST username/password
(+token+vercode) to a login-action endpoint. App-specific parts (endpoints, creds) are
arguments from recon; the flow itself is generic."""
import re, urllib.request, urllib.parse, http.cookiejar

def opener():
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [("X-Requested-With", "XMLHttpRequest"), ("User-Agent", "xtool")]
    return op

def login(op, base, login_page, login_action, user, pw,
          user_field="username", pass_field="password"):
    if not login_action:
        return True
    tok = None
    if login_page:
        try:
            pg = op.open(base + login_page, timeout=15).read().decode("utf-8", "replace")
            m = re.search(r'name=["\']([^"\']*token[^"\']*)["\'][^>]*value=["\']([^"\']*)["\']', pg, re.I)
            if m:
                tok = (m.group(1), m.group(2))
        except Exception:
            pass
    body = {user_field: user, pass_field: pw, "vercode": ""}
    if tok:
        body[tok[0]] = tok[1]
    try:
        r = op.open(urllib.request.Request(base + login_action, data=urllib.parse.urlencode(body).encode()),
                    timeout=15).read().decode("utf-8", "replace")
    except Exception as e:
        return False
    return ('"error":"0"' in r) or ("成功" in r) or ('"code":1' in r) or ("success" in r.lower())
