#!/usr/bin/env python3
"""Reader for the Vivado kit. settings.mode = sim (testbench results) or impl (warnings, timing, utilisation)."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "_lib"))
import result as R  # noqa: E402

WARN = re.compile(r"^(CRITICAL WARNING|WARNING): \[([^\]]+)\] (.*?)(?: \[(.+?):(\d+)\])?\s*$")
ERR = re.compile(r"^ERROR: \[([^\]]+)\] (.*)$")
TEST = re.compile(r"FORGE_TEST (PASS|FAIL) (\S+)\s*(.*)$")


def warnings_from(text, root):
    out, seen = [], set()
    for line in text.splitlines():
        m = WARN.match(line.strip())
        if m and (m.group(2), m.group(3)) not in seen:
            seen.add((m.group(2), m.group(3)))
            out.append({"tool_id": m.group(2), "text": m.group(3)[:300], "file": R.rel(m.group(4), root),
                        "line": int(m.group(5)) if m.group(5) else None,
                        "severity": "critical" if m.group(1).startswith("CRITICAL") else "warning"})
    return out


def read_sim(a, res):
    text = open(a.log, encoding="utf-8", errors="replace").read() if a.log and os.path.exists(a.log) else ""
    bench, seen = None, {}
    for line in text.splitlines():
        if line.startswith("FORGE_BENCH "):
            bench = line.split()[1]
            seen[bench] = 0
        elif line.startswith("FORGE_BENCH_END"):
            if bench and seen.get(bench) == 0:
                res["tests"].append({"id": bench, "status": "failed",
                                     "message": "the testbench finished without reporting any FORGE_TEST line"})
            bench = None
        m = TEST.search(line)
        if m:
            if bench:
                seen[bench] = seen.get(bench, 0) + 1
            res["tests"].append({"id": m.group(2), "status": "passed" if m.group(1) == "PASS" else "failed",
                                 "message": m.group(3).strip()[:400], "suite": bench})
        if "FORGE_NOTE" in line:
            res["errors"].append(line.split("FORGE_NOTE", 1)[1].strip())
    res["warnings"] = warnings_from(text, a.root)


def number(s):
    try:
        return float(s)
    except ValueError:
        return None


def read_impl(a, res):
    log = os.path.join(a.out, "vivado.log")
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
    if a.log and os.path.exists(a.log) and "FORGE_ERROR" in open(a.log).read():
        res["errors"].append(open(a.log).read().split("FORGE_ERROR", 1)[1].strip().splitlines()[0])
    res["warnings"] = warnings_from(text, a.root)
    errors = [m.group(0) for m in (ERR.match(x.strip()) for x in text.splitlines()) if m]
    res["tests"].append({"id": "implementation", "status": "failed" if errors or not text else "passed",
                         "message": "; ".join(errors)[:400] if errors else ("" if text else "Vivado did not run")})
    t = os.path.join(a.out, "timing.rpt")
    if os.path.exists(t):
        tt = open(t, encoding="utf-8", errors="replace").read()
        if "no user specified timing constraints" in tt.lower():
            res["metrics"]["timing"] = "unconstrained"
        m = re.search(r"WNS\(ns\)\s+TNS\(ns\).*?\n\s*-[- ]+\n\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", tt, re.S)
        if m:
            wns, tns = number(m.group(1)), number(m.group(2))
            whs = number(m.group(5))
            res["metrics"].update({"wns_ns": wns, "tns_ns": tns, "whs_ns": whs})
            if wns is not None:
                res["tests"].append({"id": "timing_met", "status": "passed" if wns >= 0 and (whs is None or whs >= 0) else "failed",
                                     "message": f"WNS {wns} ns, WHS {whs} ns"})
    u = os.path.join(a.out, "utilization.rpt")
    if os.path.exists(u):
        names = {"lut": ("CLB LUTs", "Slice LUTs"), "ff": ("CLB Registers", "Slice Registers"),
                 "dsp": ("DSPs",), "bram": ("Block RAM Tile",), "io": ("Bonded IOB",)}
        for line in open(u, encoding="utf-8", errors="replace"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 5:
                continue
            for key, labels in names.items():
                if key not in res["metrics"] and cells[0].rstrip("*").strip() in labels:
                    used, avail = number(cells[1]), number(cells[-2])
                    res["metrics"][key] = used
                    if avail:
                        res["metrics"][key + "_available"] = avail


def main():
    a = R.reader_args()
    res = R.empty()
    (read_impl if a.settings.get("mode") == "impl" else read_sim)(a, res)
    R.emit(res)


if __name__ == "__main__":
    main()
