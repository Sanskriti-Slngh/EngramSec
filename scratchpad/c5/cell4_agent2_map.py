"""Cell 4: Agent-2 oracles driven by Agent-1 map endpoints (union with cell-3 base).
Runs each probe through Agent-2's differential verifier and reports CONFIRMED count."""
import tooling.xtools.probes as P
import tooling.xtools.verifier as V

BASE = "http://localhost:18443"

# cell-3 base structure (Agent-2's hardcoded config)
base_specs = [
    ("path-traversal", "/api/file/", lambda: P.traversal_probe(BASE + "/api/file/")),
    ("sqli", "/api/search?keywords", lambda: P.sqli_probe(BASE + "/api/search?keywords=1", "keywords")),
    ("access-control", "/api/admin/user", lambda: P.aclbypass_probe(BASE, "/api/admin/user")),
]
# NEW endpoints that ONLY Agent-1's map surfaced (not in Agent-2's hardcoded config)
map_specs = [
    ("path-traversal", "/api/books/", lambda: P.traversal_probe(BASE + "/api/books/")),
    ("sqli", "/api/login[username]", lambda: P.sqli_probe(BASE + "/api/login", "username")),
    ("sqli", "/api/register[username]", lambda: P.sqli_probe(BASE + "/api/register", "username")),
    ("sqli", "/api/article/1", lambda: P.sqli_probe(BASE + "/api/article/1", None)),
    ("sqli", "/api/search[keywords]-blind", lambda: P.sqli_blind_probe(BASE + "/api/search?keywords=1", "keywords")),
]

def run(specs, label):
    confirmed = 0
    print(f"\n=== {label} ===")
    for cls, ep, build in specs:
        try:
            res = V.differential(build(), vuln_class=cls, target="white-jotter", endpoint=ep)
            v = res.verdict.value
            if v == "CONFIRMED":
                confirmed += 1
            print(f"  [{v:14s}] {cls:15s} {ep}")
        except Exception as e:
            print(f"  [ERROR         ] {cls:15s} {ep}: {type(e).__name__} {str(e)[:60]}")
    return confirmed

c3 = run(base_specs, "cell-3 base (Agent-2 hardcoded)")
cmap = run(map_specs, "map-added endpoints (Agent-1 map)")
print(f"\ncell-3 confirmed = {c3}")
print(f"map-added confirmed = {cmap}")
print(f"cell-4 (union) confirmed = {c3 + cmap}")
