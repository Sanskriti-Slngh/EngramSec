import sys
from pathlib import Path
ROOT = Path("/Users/sanskritisingh/EngramSec"); sys.path.insert(0, str(ROOT))
from agent1.profiles import PROFILES
from agent1.crawl.explorer import Explorer
from agent1.graph.schema import RunConfig
from development_apps import semantic_fixtures as F

STASH = {"conservative_equiv_readmit_cap": 64}
ARMS = {
  "A": {},
  "ref": {"conservative_instance_equivalence": True, **STASH},
  "B_multiprobe": {"conservative_instance_equivalence": True, "equiv_multiprobe": True, **STASH},
  "C_guard": {"conservative_instance_equivalence": True, "equiv_budget_guard": True, **STASH},
  "D_both": {"conservative_instance_equivalence": True, "equiv_multiprobe": True, "equiv_budget_guard": True, **STASH},
}
def run(fx, arm, cfg):
    server, url, state, truth = F.start_fixture(fx)
    try:
        base = {**PROFILES["pentest"], "max_seconds": 30.0, "max_browser_actions": 600,
                "max_transitions": 300, "record_unexecuted_frontier": True,
                "global_chrome_frontier_dedup": True, "restoration_shortcut": "direct_url"}
        c = RunConfig(start_url=url, output_dir=ROOT/"scratchpad/c4/probe_out", context_label="p",
                      environment_attestation=f"disposable:{fx}", **{**base, **cfg})
        art = Explorer(c, ROOT).run(); m = art.metrics
        served = set(state.snapshot().get("functions", {}))
        deep = set(truth.deep_functional); fams = {truth.families[d] for d in deep if d in truth.families}
        served_fams = {truth.families[d] for d in served&deep if d in truth.families}
        print(f"  {fx:9s}/{arm:13s} deep={len(served&deep)}/{len(deep)} fam={len(served_fams)}/{len(fams)} "
              f"act={m.browser_actions} probes={m.equiv_probes_total} readmit={m.conservative_siblings_readmitted} "
              f"expand={m.conservative_classes_expanded} homog={m.equiv_classes_homogeneous} paused={m.equiv_classes_paused}")
    finally:
        server.shutdown()
for fx in ("twins","homonyms","vocab"):
    for arm,cfg in ARMS.items():
        run(fx, arm, cfg)
    print()
