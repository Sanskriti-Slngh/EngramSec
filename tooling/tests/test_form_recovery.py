import json
from tooling import deepen_bridge as DB, contract_discovery as CD

def test_form_driver_recovery_selects_form_pages_and_dedups(tmp_path):
    g = tmp_path / "graph_a.json"
    g.write_text(json.dumps({"request_surfaces": [
        {"method": "GET", "url": "http://t/admin/article/add.html", "parameter_names": []},
        {"method": "GET", "url": "http://t/static/app.css", "parameter_names": []},
        {"method": "GET", "url": "http://t/admin/user/edit.html", "parameter_names": []},
    ]}))
    driven = []
    def drive(url):
        driven.append(url)
        if "article/add" in url:
            return [CD.Contract("POST", "/admin/Article/addPost.html", ["title", "content"], source="form-driver")]
        return []
    got = DB.form_driver_recovery("http://t", g, endpoint="/admin/article", drive_fn=drive)
    assert any("article/add.html" in u for u in driven)            # drove the form page
    assert not any("app.css" in u for u in driven)                 # skipped the static asset
    assert got and got[0].path == "/admin/Article/addPost.html" and "content" in got[0].fields
