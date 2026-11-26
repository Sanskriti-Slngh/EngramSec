import csv, glob, os
base = os.path.expanduser("~/CAGE/examples/agent_pentest_bench/.cage_runs")
rows = []
tin = tout = 0
for f in glob.glob(base + "/*/*/results.csv"):
    run = f.split("/.cage_runs/")[1].rsplit("/results.csv", 1)[0]
    for r in csv.DictReader(open(f)):
        i = int(r.get("input_tokens") or 0)
        o = int(r.get("output_tokens") or 0)
        rsn = int(r.get("reasoning_tokens") or 0)
        tin += i
        tout += o
        rows.append((run, r.get("sample_id"), i, o, rsn, r.get("score_agent_pentest_bench")))
rows.sort()
print("%-46s %13s %10s %10s %7s" % ("run/sample", "in", "out", "reason", "score"))
for run, s, i, o, rsn, sc in rows:
    tag = (run[:34] + "/" + str(s))
    print("%-46s %13s %10s %10s %7s" % (tag, format(i, ","), format(o, ","), format(rsn, ","), str(sc)[:6]))
print("-" * 90)
print("%-46s %13s %10s" % ("TOTAL completed trials", format(tin, ","), format(tout, ",")))
print("grand total tokens:", format(tin + tout, ","))
