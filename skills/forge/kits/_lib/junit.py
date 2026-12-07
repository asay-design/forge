#!/usr/bin/env python3
"""Reads JUnit (pytest, Unity --report-format junit, Blender checks) and NUnit 3 XML into tests[].

As a kit reader: junit.py --out OUT --root ROOT [--settings '{"report": "junit.xml"}']
"""
import glob
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import result as R  # noqa: E402


def _text(el):
    return " ".join((el.get("message") or "", (el.text or "").strip())).strip()[:600]


def parse(path):
    tests = []
    root = ET.parse(path).getroot()
    if root.tag == "test-run" or root.find(".//test-case") is not None:  # NUnit 3
        for tc in root.iter("test-case"):
            res = (tc.get("result") or "").lower()
            msg = ""
            f = tc.find("failure")
            if f is not None:
                m = f.find("message")
                msg = ((m.text if m is not None else "") or "").strip()[:600]
            status = {"passed": "passed", "failed": "failed", "skipped": "skipped",
                      "inconclusive": "skipped"}.get(res, "error")
            tests.append({"id": tc.get("name") or tc.get("fullname"), "status": status, "message": msg,
                          "suite": tc.get("classname") or tc.get("fullname")})
        return tests
    for tc in root.iter("testcase"):
        status, msg = "passed", ""
        for tag, st in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            el = tc.find(tag)
            if el is not None:
                status, msg = st, _text(el)
                break
        tests.append({"id": tc.get("name"), "status": status, "message": msg,
                      "suite": tc.get("classname"), "file": tc.get("file")})
    return tests


def main():
    a = R.reader_args()
    res = R.empty()
    pattern = a.settings.get("report") or "*.xml"
    files = sorted(glob.glob(os.path.join(a.out, pattern)))
    if not files:
        res["errors"].append(f"no test report ({pattern}) in the check's output: the tests did not run")
    for f in files:
        try:
            res["tests"] += parse(f)
        except ET.ParseError as e:
            res["errors"].append(f"{os.path.basename(f)}: unreadable report ({e})")
    R.emit(res)


if __name__ == "__main__":
    main()
