#!/usr/bin/env python3
"""Reader for the Blender kit: the JUnit report, Python warnings, Blender errors and the preview render."""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "_lib"))
import junit  # noqa: E402
import result as R  # noqa: E402


def main():
    a = R.reader_args()
    res = R.empty()
    if a.settings.get("mode") == "render":
        shots = sorted(glob.glob(os.path.join(a.out, "preview_*")))
        res["media"] = [os.path.basename(s) for s in shots]
        res["tests"].append({"id": "preview_render", "status": "passed" if shots else "failed",
                             "message": "" if shots else "Blender wrote no image"})
        R.emit(res)
        return
    report = os.path.join(a.out, "junit.xml")
    if os.path.exists(report):
        res["tests"] = junit.parse(report)
    else:
        res["errors"].append("Blender wrote no test report: the checks did not run (see the log)")
    wpath = os.path.join(a.out, "warnings.json")
    if os.path.exists(wpath):
        res["warnings"] = json.load(open(wpath))
    log = open(a.log, encoding="utf-8", errors="replace").read() if a.log and os.path.exists(a.log) else ""
    for m in re.finditer(r"^Error: (.*)$", log, re.M):
        res["warnings"].append({"tool_id": "BlenderError", "text": m.group(1)[:300], "file": None, "line": None,
                                "severity": "critical"})
    R.emit(res)


if __name__ == "__main__":
    main()
