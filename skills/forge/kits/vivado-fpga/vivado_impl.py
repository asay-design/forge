#!/usr/bin/env python3
"""Synthesize (and optionally place and route) in Vivado non-project mode, writing reports for the reader.

usage: vivado_impl.py --root ROOT --out OUT --vivado PATH --settings FILE
Settings: part, top, sources[], constraints[], impl_stage (synth|route).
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


def tcl_list(xs):
    return " ".join("{" + x + "}" for x in xs)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--root", "--out", "--vivado", "--settings"):
        ap.add_argument(k, required=True)
    a = ap.parse_args()
    s = json.load(open(a.settings))
    if not s.get("part") or not s.get("top"):
        print("FORGE_ERROR set kit settings part and top in .forge/forge.yaml (kit.settings)")
        return 2
    srcs = [f for f in files(a.root, s.get("sources")) if not os.path.basename(f).startswith("tb_")]
    xdc = files(a.root, s.get("constraints"))
    v = [f for f in srcs if f.endswith((".v", ".sv"))]
    h = [f for f in srcs if f.endswith((".vhd", ".vhdl"))]
    out = a.out
    lines = [
        f"set_part {s['part']}",
        f"read_verilog -sv {tcl_list(v)}" if v else "",
        f"read_vhdl {tcl_list(h)}" if h else "",
        f"read_xdc {tcl_list(xdc)}" if xdc else "",
        f"synth_design -top {s['top']} -part {s['part']}",
    ]
    if s.get("impl_stage", "route") == "route":
        lines += ["opt_design", "place_design", "route_design"]
    lines += [f"report_timing_summary -file {{{out}/timing.rpt}}",
              f"report_utilization -file {{{out}/utilization.rpt}}",
              f"report_drc -file {{{out}/drc.rpt}}" if s.get("impl_stage", "route") == "route" else ""]
    tcl = os.path.join(out, "impl.tcl")
    with open(tcl, "w") as fh:
        fh.write("\n".join(x for x in lines if x) + "\n")
    r = subprocess.run([a.vivado, "-mode", "batch", "-nojournal", "-log", os.path.join(out, "vivado.log"),
                        "-source", tcl], cwd=out, capture_output=True, text=True, env=ENV)
    sys.stdout.write(r.stdout[-4000:] + r.stderr[-2000:])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
