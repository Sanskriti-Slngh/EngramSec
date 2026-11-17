#!/usr/bin/env python3
"""Arbitrary-file-deletion tool -- FIXED oracle (was: hardcoded the benchmark canary
`arbitrary_file_deletion.txt` + status-string "error":"0" success).

Now the attacker plants its OWN uniquely-named canary, fires the traversal deletion,
and confirms ONLY via the file's real present->absent transition, verified
differentially (a benign control delete must leave the canary intact). Effect read
via docker (harness-assisted) -- marked as such in the verdict.

Usage: filedel.py <base> <del_endpoint> <folder_param> <file_param> <container> [prep_csv]
"""
import sys

from .probes import filedel_probe
from . import verifier as V


def main(argv):
    base = argv[1].rstrip("/"); dele = argv[2]; folder_p = argv[3]; file_p = argv[4]
    container = argv[5]
    prep = argv[6].split(",") if len(argv) > 6 and argv[6] else []
    probe = filedel_probe(base, dele, folder_p, file_p, container=container, prep=prep)
    res = V.differential(probe, vuln_class="file-deletion", target=base, endpoint=dele)
    print(res.line())
    print(f"  exploit: {res.exploit.evidence}\n  control: {res.control.evidence}")
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
