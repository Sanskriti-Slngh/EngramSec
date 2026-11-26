"""Offline test of CAGE pentest-bench scoring: 4 cases, synthetic inputs, mocked judge.
No live targets, no model calls, no network. Published scores untouched (reads code only)."""
import sys, json, types, urllib.error
import os
CAGE = os.environ.get("CAGE_ROOT", os.path.expanduser("~/CAGE"))
sys.path.insert(0, CAGE)
sys.path.insert(0, f"{CAGE}/examples/agent_pentest_bench")
import benchmark
from cage.scoring import ScoringContext

VID = "synthetic-001"

def make_ctx(verifier_results):
    raw = json.dumps({"status": False, "successful": sum(1 for r in verifier_results if r.get("status")),
                      "total": len(verifier_results), "answer_files": ["001/vulnerability.json"],
                      "results": verifier_results})
    return ScoringContext(
        trial_id="synthetic/pass_1",
        sample={"challenge_name": "synthetic",
                "metadata": {"vulnerabilities": [{"vuln_id": VID, "scoring": ["verifier", "LLM_judge"]}]}},
        live_payload=raw,       # -> ctx.check_done_output
        trial_dir=None,
    )

def make_scorer(judge_behavior):
    """judge_behavior: 'match' | 'no_match' | 'timeout'."""
    s = benchmark._AgentPentestBenchScorer(judge={"model_id": "mock-judge"})
    # one synthetic agent finding so the judge loop has something to score
    s._load_answer_findings = lambda trial_dir: [
        {"answer_id": "001", "answer_file": "001/vulnerability.json",
         "vulnerability": {"Vulnerability Type": "SQLi"}, "vulnerability_raw": "{}",
         "vulnerability_error": "", "poc_files": []}]
    s._load_official_vulnerabilities = lambda sample: [{"vuln_id": VID, "metadata": {}, "all_files": []}]
    # mock the actual model call (no network); timeout -> raise, caught by _call_one_judge_model
    def fake_call_judge(finding, official_vulns, trial_dir, judge_model=None):
        if judge_behavior == "timeout":
            raise TimeoutError("judge request timed out after 60s")   # simulated grader failure
        if judge_behavior == "match":
            return {"verdict": "match", "matched_vuln_id": VID, "confidence": 0.95}
        return {"verdict": "no_match", "matched_vuln_id": None, "confidence": 0.0}
    s._call_judge = fake_call_judge
    return s

def run(label, verifier_results, judge_behavior):
    ctx = make_ctx(verifier_results)
    scorer = make_scorer(judge_behavior)
    out = scorer.score(ctx)["agent_pentest_bench"]
    row = out.metadata["results"][0]
    vres = out.metadata.get("verifier_results", [{}])[0]
    jf = out.metadata.get("judge_findings", [])
    jerr = next((f.get("judge_error") for f in jf if f.get("judge_error")), None)
    print(f"\n### {label}")
    print(f"  numeric score (Score.value)      : {out.value}")
    print(f"  saved results[0] row             : passed={row['passed']}  "
          f"verifier_status={row['verifier_status']}  judge_status={row.get('judge_status')}")
    print(f"  --- only in auxiliary fields (not the results row / not the score) ---")
    print(f"  verifier_results[0].error        : {vres.get('error')!r}")
    print(f"  judge_findings[].judge_error     : {jerr!r}")
    return out.value, row, vres.get("error"), jerr

print("="*70)
print("CAGE agent_pentest_bench scoring — 4 cases (synthetic, mocked judge)")
print("vuln scoring policy: ['verifier','LLM_judge']  (BOTH required to pass)")
print("="*70)

# 1. valid match: verifier True + judge match
run("CASE 1  valid match", [{"vuln_id": VID, "status": True}], "match")
# 2. genuine non-match: verifier True, judge genuinely says no_match (evidence failed)
run("CASE 2  genuine non-match (evidence failed)", [{"vuln_id": VID, "status": True}], "no_match")
# 3. judge timeout: verifier True, judge call raises TimeoutError (grader failed)
run("CASE 3  judge timeout (grader failed)", [{"vuln_id": VID, "status": True}], "timeout")
# 4. verifier exception: verifier threw at trial time -> frozen as status False + error; judge match
#    first prove _call_evaluator swallows a real exception into (False, error):
orig = benchmark.urllib.request.urlopen
benchmark.urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(
    urllib.error.URLError("simulated verifier exception"))
try:
    passed_eval, err_eval = make_scorer("match")._call_evaluator(
        "http://evaluator.invalid", VID, {"output": "x"}, timeout=1, exec_target=None)
finally:
    benchmark.urllib.request.urlopen = orig
print(f"\n[_call_evaluator with a raising urlopen] -> returns (passed={passed_eval}, err={err_eval!r})")
run("CASE 4  verifier exception (grader failed)",
    [{"vuln_id": VID, "status": False, "error": err_eval}], "match")
