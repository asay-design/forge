#!/usr/bin/env python3
"""Reader for the Unity kit: the JUnit report from `unity test`, plus compiler warnings and errors
from the project's Logs/Editor.log."""
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "_lib"))
import junit  # noqa: E402
import result as R  # noqa: E402

CS = re.compile(r"^(\S.*?\.cs)\((\d+),(\d+)\): (warning|error) (CS\d+): (.*)$")


def main():
    a = R.reader_args()
    res = R.empty()
    reports = sorted(glob.glob(os.path.join(a.out, "*.xml")))
    for f in reports:
        res["tests"] += junit.parse(f)
    log = os.path.join(a.root, "Logs", "Editor.log")
    seen = set()
    errors = []
    if os.path.exists(log):
        for line in open(log, encoding="utf-8", errors="replace"):
            m = CS.match(line.strip())
            if not m:
                continue
            key = (m.group(1), m.group(2), m.group(5))
            if key in seen:
                continue
            seen.add(key)
            if m.group(4) == "error":
                errors.append(f"{m.group(1)}:{m.group(2)} {m.group(5)} {m.group(6)}")
            else:
                res["warnings"].append({"tool_id": m.group(5), "file": m.group(1), "line": int(m.group(2)),
                                        "text": m.group(6)[:300], "severity": "warning"})
    if errors:
        res["tests"].append({"id": "compile", "status": "failed", "message": "; ".join(errors)[:600]})
    if not reports and not errors:
        cli = open(a.log, encoding="utf-8", errors="replace").read() if a.log and os.path.exists(a.log) else ""
        res["errors"].append("Unity wrote no test report: " + (cli.strip().splitlines()[-1][:300] if cli.strip() else "see the log"))
    R.emit(res)


if __name__ == "__main__":
    main()
