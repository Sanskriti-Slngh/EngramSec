import sys, threading, os
from pathlib import Path
ROOT = Path("/Users/sanskritisingh/EngramSec"); sys.path.insert(0, str(ROOT))
# hard watchdog: if the run exceeds 90s wall, dump stack and exit
import faulthandler, signal
faulthandler.dump_traceback_later(90, exit=True)
from agent1.profiles import PROFILES
from agent1.crawl.explorer import Explorer
from agent1.graph.schema import RunConfig
from development_apps import equiv_transfer as T
server,url,state,truth = T.start_fixture('warehouse')
try:
    base={**PROFILES['pentest'],'max_seconds':30.0,'max_browser_actions':600,'max_transitions':300,
          'record_unexecuted_frontier':True,'global_chrome_frontier_dedup':True,'restoration_shortcut':'direct_url',
          'conservative_instance_equivalence':True,'conservative_equiv_readmit_cap':64,
          'equiv_multiprobe':True,'equiv_multiprobe_adaptive':True,'equiv_budget_guard':True,'equiv_probe_budget':16}
    c=RunConfig(start_url=url,output_dir=ROOT/'scratchpad/c4/probe_out',context_label='p',
                environment_attestation='disposable:warehouse',**base)
    print("starting warehouse/E (30s cap, 90s watchdog)...", flush=True)
    m=Explorer(c,ROOT).run().metrics
    served=set(state.snapshot().get('functions',{})); deep=set(truth.deep_functional)
    print(f"DONE deep={len(served&deep)}/{len(deep)} act={m.browser_actions} probes={m.equiv_probes_total} readmit={m.conservative_siblings_readmitted}", flush=True)
finally:
    server.shutdown()
