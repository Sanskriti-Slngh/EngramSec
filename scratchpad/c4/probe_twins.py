import sys, json
from pathlib import Path
ROOT = Path("/Users/sanskritisingh/EngramSec")
sys.path.insert(0, str(ROOT))
from agent1.profiles import PROFILES
from agent1.crawl.explorer import Explorer
from agent1.graph.schema import RunConfig
from development_apps import semantic_fixtures as F

def run(arm_cfg, label):
    server, url, state, truth = F.start_fixture("twins")
    try:
        base = {**PROFILES["pentest"], "max_seconds": 30.0, "max_browser_actions": 600,
                "max_transitions": 300, "record_unexecuted_frontier": True,
                "global_chrome_frontier_dedup": True, "restoration_shortcut": "direct_url"}
        cfg = RunConfig(start_url=url, output_dir=ROOT/"scratchpad/c4/probe_out",
                        context_label="probe", environment_attestation="disposable:twins-probe",
                        **{**base, **arm_cfg})
        ex = Explorer(cfg, ROOT)
        art = ex.run()
        m = art.metrics
        snap = state.snapshot()
        served = set(snap.get("functions", {}))
        inv = set(truth.inventory); deep = set(truth.deep_functional)
        # which record pages + ledgers visited
        paths = snap.get("log_paths", [])
        recs = sorted({p for p in paths if p.startswith("/records/") and p.count("/")==2})
        ledgers = sorted({p for p in paths if p.endswith("/ledger")})
        print(f"[{label}] actions={m.browser_actions} served_deep={len(served&deep)}/{len(deep)} "
              f"stashed={getattr(m,'conservative_siblings_stashed',0)} "
              f"readmitted={getattr(m,'conservative_siblings_readmitted',0)} "
              f"classes_expanded={getattr(m,'conservative_classes_expanded',0)}")
        print(f"    record_pages_visited({len(recs)}): {recs[:12]}")
        print(f"    ledgers_visited: {ledgers}")
        print(f"    served_deep: {sorted(served&deep)}")
    finally:
        server.shutdown()

run({}, "A-baseline")
run({"conservative_instance_equivalence": True}, "ref-conservative")
