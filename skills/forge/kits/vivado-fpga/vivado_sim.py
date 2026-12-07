#!/usr/bin/env python3
"""Simulate every testbench with the Vivado simulator (xvlog/xvhdl, xelab, xsim).

Testbenches report results with lines the reader understands:
    $display("FORGE_TEST PASS test_REQ_001_a_counts_up");
    $display("FORGE_TEST FAIL test_REQ_001_b_wraps expected 0 got %0d", q);
A testbench that doesn't compile or never reports counts as one failed test.

usage: vivado_sim.py --root ROOT --out OUT --vivado PATH --settings FILE
"""
import argparse
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vivado_common  # noqa: E402

ENV = vivado_common.env()


def files(root, patterns):
    out = []
    for pat in patterns or []:
        out += sorted(glob.glob(os.path.join(root, pat), recursive=True))
    return list(dict.fromkeys(out))


def main():
    ap = argparse.ArgumentParser()
    for k in ("--root", "--out", "--vivado", "--settings"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    s = json.load(open(a.settings))
    bindir = os.path.dirname(os.path.realpath(a.vivado))
    tool = {t: os.path.join(bindir, t) for t in ("xvlog", "xvhdl", "xelab", "xsim")}
    sources = [f for f in files(a.root, s.get("sources")) if not os.path.basename(f).startswith("tb_")]
    benches = files(a.root, s.get("testbenches"))
    if not benches:
        print("FORGE_NOTE no testbenches matched " + ", ".join(s.get("testbenches") or []))
        return 0
    worst = 0
    for tb in benches:
        top = os.path.splitext(os.path.basename(tb))[0]
        work = os.path.join(a.out, "sim_" + top)
        os.makedirs(work, exist_ok=True)
        print(f"FORGE_BENCH {top}", flush=True)
        verilog = [f for f in sources + [tb] if f.endswith((".v", ".sv"))]
        vhdl = [f for f in sources + [tb] if f.endswith((".vhd", ".vhdl"))]
        steps = []
        if verilog:
            steps.append([tool["xvlog"], "--sv", *verilog])
        if vhdl:
            steps.append([tool["xvhdl"], *vhdl])
        steps.append([tool["xelab"], top, "-debug", "typical" if s.get("waveforms") else "off", "-s", top + "_snap"])
        tcl = os.path.join(work, "run.tcl")
        with open(tcl, "w") as fh:
            if s.get("waveforms"):
                fh.write("log_wave -recursive *\n")
            fh.write(f"run {s.get('sim_time', 'all')}\nquit\n")
        steps.append([tool["xsim"], top + "_snap", "-tclbatch", tcl]
                     + (["-wdb", os.path.join(work, top + ".wdb")] if s.get("waveforms") else []))
        for st in steps:
            r = subprocess.run(st, cwd=work, capture_output=True, text=True, env=ENV)
            sys.stdout.write(r.stdout + r.stderr)
            sys.stdout.flush()
            if r.returncode != 0:
                errs = [x.strip() for x in (r.stdout + r.stderr).splitlines() if x.startswith("ERROR")]
                why = errs[0] if errs else f"exit {r.returncode}"
                if "43-3388" in why:
                    print("FORGE_NOTE the Vivado simulator compiles with the system GCC at /usr/bin/gcc, "
                          "which is not installed: install it (e.g. `sudo apt install gcc`) and run the check again")
                print(f"FORGE_TEST FAIL {top} {os.path.basename(st[0])} failed: {why}")
                worst = 1
                break
        print(f"FORGE_BENCH_END {top}", flush=True)
    return worst


if __name__ == "__main__":
    sys.exit(main())
