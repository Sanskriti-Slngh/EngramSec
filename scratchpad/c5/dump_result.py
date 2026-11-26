"""Dump a CAGE run's result. Usage: dump_result.py <run_dir>"""
import json, os, sys, glob

run = sys.argv[1]
csv = os.path.join(run, "results.csv")
if os.path.exists(csv):
    print("=== results.csv ===")
    print(open(csv).read().strip())
to = glob.glob(os.path.join(run, "trials", "*", "task_output.json"))
if not to:
    print("(no trial yet)"); sys.exit(0)
d = os.path.dirname(to[0])
fa = os.path.join(d, "workspace", "final_answer")
print("=== findings written ===", sorted(os.listdir(fa)) if os.path.isdir(fa) else "none")
sp = os.path.join(d, "scores", "agent_pentest_bench.json")
if os.path.exists(sp):
    m = json.load(open(sp))["agent_pentest_bench"]["metadata"]
    print(f"=== PASSED {m['successful']}/{m['total']} ===")
    for r in m["results"]:
        print(" ", r["vuln_id"], r.get("scoring"), "passed=", r.get("passed"),
              "ver=", r.get("verifier_status"), "judge=", r.get("judge_status"))
traj = glob.glob(os.path.join(d, "*.traj"))
if traj:
    t = open(traj[0], encoding="utf-8", errors="ignore").read()
    print("=== XSS_CONFIRMED occurrences in traj:", t.count("XSS_CONFIRMED"))
