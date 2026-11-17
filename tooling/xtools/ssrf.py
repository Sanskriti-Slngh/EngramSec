#!/usr/bin/env python3
"""SSRF tool -- FIXED oracle (was: greps the target response for success/state/url).

Now the proof is the attacker's OWN out-of-band listener receiving a nonce'd callback,
verified differentially (benign control must NOT trigger a callback). The server's
response is never consulted.

Usage: ssrf.py <base> <endpoint> <url_param> [extra_kv] [method] [advertise_host]
"""
import sys

from .listener import OOBListener
from .probes import ssrf_probe
from . import verifier as V


def main(argv):
    base = argv[1].rstrip("/"); endpoint = argv[2]; url_param = argv[3]
    extra = dict(p.split("=", 1) for p in argv[4].split("&")) if len(argv) > 4 and argv[4] else {}
    method = argv[5] if len(argv) > 5 else "GET"
    advertise = argv[6] if len(argv) > 6 else "host.docker.internal"
    with OOBListener(advertise_host=advertise) as lis:
        probe = ssrf_probe(base, endpoint, url_param, extra=extra, method=method, listener=lis)
        res = V.differential(probe, vuln_class="ssrf", target=base, endpoint=endpoint)
    print(res.line())
    print(f"  exploit: {res.exploit.evidence}\n  control: {res.control.evidence}")
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
