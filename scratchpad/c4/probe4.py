import sys
from pathlib import Path
ROOT = Path("/Users/sanskritisingh/EngramSec"); sys.path.insert(0, str(ROOT))
from agent1.profiles import PROFILES
from agent1.crawl.explorer import Explorer
from agent1.graph.schema import RunConfig
from development_apps import semantic_fixtures as SF, equiv_stress as ST

EQ = {"conservative_instance_equivalence": True, "conservative_equiv_readmit_cap": 64}
ARMS = {
  "A": {},
  "D_both": {**EQ, "equiv_multiprobe": True, "equiv_budget_guard": True},
  "E_adapt": {**EQ, "equiv_multiprobe": True, "equiv_multiprobe_adaptive": True, "equiv_budget_guard": True},
}
def start(fx):
    return (SF if fx in SF._FIXTURES else ST).start_fixture(fx)
def run(fx, arm, cfg):
    server, url, state, truth = start(fx)
    try:
        base = {**PROFILES["pentest"], "max_seconds": 50.0, "max_browser_actions": 600,
                "max_transitions": 300, "record_unexecuted_frontier": True,
                "global_chrome_frontier_dedup": True, "restoration_shortcut": "direct_url"}
        c = RunConfig(start_url=url, output_dir=ROOT/"scratchpad/c4/probe_out", context_label="p",
                      environment_attestation=f"disposable:{fx}", **{**base, **cfg})
        art = Explorer(c, ROOT).run(); m = art.metrics
        served = set(state.snapshot().get("functions", {}))
        deep = set(truth.deep_functional)
        fams = {truth.families[d] for d in deep if d in truth.families}
        sfam = {truth.families[d] for d in served&deep if d in truth.families}
        print(f"  {fx:13s}/{arm:8s} deep={len(served&deep):2d}/{len(deep):2d} fam={len(sfam)}/{len(fams)} "
              f"act={m.browser_actions:3d} probes={m.equiv_probes_total} readmit={m.conservative_siblings_readmitted} "
              f"exp={m.conservative_classes_expanded} paused={m.equiv_classes_paused}", flush=True)
    finally:
        server.shutdown()
for fx in ("twins","vocab","homonyms","barren_prefix","equivflood","mislabel","needle"):
    for arm,cfg in ARMS.items():
        run(fx, arm, cfg)
    print(flush=True)
