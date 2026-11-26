"""Distill an Agent-1 map into a concise exploit-oriented surface summary."""
import json, re, sys
from collections import Counter

d = "scratchpad/c5/agent1map/wj"
urls = Counter()
apis = set()
forms = set()
labels = Counter()

def walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("url", "href", "action", "request_url", "endpoint") and isinstance(v, str):
                m = re.search(r"https?://[^\s\"']+", v) or None
                u = v
                if u.startswith("http"):
                    path = re.sub(r"https?://[^/]+", "", u)
                    urls[path.split("?")[0][:80]] += 1
                    if "/api/" in path or path.count("/") >= 2:
                        apis.add(path.split("?")[0][:90])
            if k in ("label", "name", "text") and isinstance(v, str) and v.strip():
                labels[v.strip()[:40]] += 1
            walk(v)
    elif isinstance(o, list):
        for x in o:
            walk(x)

for fn in ("graph_a.json", "run.json"):
    try:
        walk(json.load(open(f"{d}/{fn}")))
    except Exception as e:
        print("skip", fn, e, file=sys.stderr)

# also scan trace.jsonl for request URLs
try:
    for ln in open(f"{d}/trace.jsonl"):
        for m in re.findall(r'"(?:url|request_url)"\s*:\s*"([^"]+)"', ln):
            if m.startswith("http"):
                p = re.sub(r"https?://[^/]+", "", m).split("?")[0]
                urls[p[:80]] += 1
                if "/api/" in p:
                    apis.add(p[:90])
except Exception:
    pass

print("### DISTINCT PATHS (top 40) ###")
for p, c in urls.most_common(40):
    print(f"{c:4d}  {p}")
print("\n### API / deep endpoints ###")
for a in sorted(apis)[:60]:
    print(a)
print("\n### UI action labels (top 25) ###")
for l, c in labels.most_common(25):
    print(f"{c:3d}  {l}")
