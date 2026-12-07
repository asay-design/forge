"""Runs a Blender project's checks inside Blender and writes a JUnit report.

blender -b [file.blend] --factory-startup --python-exit-code 1 -P forge_checks.py -- --root R --out O --tests DIR [--blend F]

Each tests/test_*.py file may define functions named test_REQ_NNN_x_…; each gets a fresh
copy of the .blend file (if one is set) and runs with `bpy` available. Python warnings
raised during a test are reported as Forge warnings.
"""
import argparse
import importlib.util
import json
import os
import sys
import time
import traceback
import warnings
from xml.sax.saxutils import escape, quoteattr

import bpy  # noqa: F401  (only available inside Blender)


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tests", default="blender_tests")
    ap.add_argument("--blend", default="")
    return ap.parse_args(argv)


def main():
    a = args()
    os.makedirs(a.out, exist_ok=True)
    sys.path.insert(0, a.root)
    tdir = os.path.join(a.root, a.tests)
    cases, found = [], []
    for name in sorted(os.listdir(tdir)) if os.path.isdir(tdir) else []:
        if name.startswith("test_") and name.endswith(".py"):
            spec = importlib.util.spec_from_file_location(name[:-3], os.path.join(tdir, name))
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception:
                cases.append((name, name[:-3], "error", traceback.format_exc(limit=3), 0.0))
                continue
            found += [(name, fn, getattr(mod, fn)) for fn in sorted(dir(mod)) if fn.startswith("test_")]
    blend = os.path.join(a.root, a.blend) if a.blend else ""
    caught = []
    for fname, fn, func in found:
        if blend:
            bpy.ops.wm.open_mainfile(filepath=blend)
        t0 = time.time()
        with warnings.catch_warnings(record=True) as ws:
            warnings.simplefilter("always")
            try:
                func()
                status, msg = "passed", ""
            except AssertionError as e:
                status, msg = "failed", str(e) or traceback.format_exc(limit=2)
            except Exception:
                status, msg = "error", traceback.format_exc(limit=3)
        for w in ws:
            caught.append({"tool_id": w.category.__name__, "text": str(w.message)[:300],
                           "file": os.path.relpath(w.filename, a.root) if w.filename.startswith(a.root) else w.filename,
                           "line": w.lineno, "severity": "warning"})
        cases.append((fname, fn, status, msg, time.time() - t0))
    with open(os.path.join(a.out, "junit.xml"), "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0" encoding="utf-8"?>\n<testsuite name="blender">\n')
        for fname, fn, status, msg, dur in cases:
            fh.write(f'  <testcase classname={quoteattr(fname)} name={quoteattr(fn)} time="{dur:.3f}">')
            if status != "passed":
                tag = "failure" if status == "failed" else "error"
                fh.write(f'<{tag} message={quoteattr(msg.splitlines()[0][:200] if msg else status)}>{escape(msg)}</{tag}>')
            fh.write("</testcase>\n")
        fh.write("</testsuite>\n")
    with open(os.path.join(a.out, "warnings.json"), "w", encoding="utf-8") as fh:
        json.dump(caught, fh)
    print(f"FORGE_BLENDER {len(cases)} test(s), {sum(c[2] != 'passed' for c in cases)} not passing")


main()
