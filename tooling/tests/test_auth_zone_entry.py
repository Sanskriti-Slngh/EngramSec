"""The authenticated deepen crawl must START inside the authenticated zone, not the public root -- the
earliest provable handoff failure for SiyuCMS editPost was start=public-root -> the crawl explored the
front-end catalog and never observed any /admin page (so the editor control was never discovered). The
auth-zone entry is derived GENERICALLY from the login page path (drop the login component, keep its enclosing
namespace); a client-routed SPA (no login page) keeps base. See tooling/pipeline.py:_auth_entry."""
from __future__ import annotations

from tooling.pipeline import _auth_entry


def test_server_rendered_admin_login_yields_zone_root():
    assert _auth_entry("http://h", {"login_creds": {"page": "/admin/login/index.html"}}) == "http://h/admin"
    assert _auth_entry("http://h", {"login_creds": {"page": "/admin/Login/login.html"}}) == "http://h/admin"


def test_login_component_is_stripped_regardless_of_depth_or_extension():
    assert _auth_entry("http://h", {"login_creds": {"page": "/manage/signin.html"}}) == "http://h/manage"
    assert _auth_entry("http://h", {"login_creds": {"page": "/backend/auth/login"}}) == "http://h/backend"


def test_root_login_and_spa_keep_base():
    assert _auth_entry("http://h", {"login_creds": {"page": "/login/index.html"}}) == "http://h"
    assert _auth_entry("http://h", {}) == "http://h"                      # JSON/SPA login: no login page
    assert _auth_entry("http://h", {"login_page": ""}) == "http://h"
