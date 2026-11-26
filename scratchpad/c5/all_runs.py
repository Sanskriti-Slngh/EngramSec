import csv, glob, json, os
base = os.path.expanduser("~/CAGE/examples/agent_pentest_bench/.cage_runs")
runs = {}
for f in glob.glob(base + "/*/*/results.csv"):
    parts = f.split("/.cage_runs/")[1].split("/")
    label, runid = parts[0], parts[1]
    for r in csv.DictReader(open(f)):
        key = (label, runid)
        runs.setdefault(key, [])
        # per-vuln passed/total from the trial score json
        s = r.get("sample_id")
        tin = int(r.get("input_tokens") or 0)
        passed = total = None
        # find the trial score json
        sp = glob.glob(os.path.dirname(f) + "/trials/%s*/scores/agent_pentest_bench.json" % s) \
             or glob.glob(os.path.dirname(f) + "/trials/%s/scores/agent_pentest_bench.json" % s)
        if sp:
            try:
                m = json.load(open(sp[0]))["agent_pentest_bench"]["metadata"]
                passed, total = m.get("successful"), m.get("total")
            except Exception:
                pass
        runs[key].append((s, r.get("score_agent_pentest_bench"), passed, total, tin, r.get("error")))

order = sorted(runs.keys(), key=lambda k: k[1])
for key in order:
    label, runid = key
    trials = runs[key]
    model = label.split(":")[1] if ":" in label else label
    print("### run=%s  model=%s" % (runid, model))
    for s, sc, p, t, tin, err in sorted(trials):
        vul = ("%s/%s" % (p, t)) if p is not None else "-"
        e = (" ERR:" + (err or "")[:40]) if err else ""
        print("    %-14s score=%-6s vulns=%-5s in_tok=%s%s" % (s, str(sc)[:6], vul, format(tin, ","), e))
