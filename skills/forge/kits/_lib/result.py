"""The normalised check result every kit reader prints as JSON.

{
  "tests":    [{"id", "status": passed|failed|skipped|error, "message", "file"?}],
  "metrics":  {"name": number or text},
  "warnings": [{"tool_id", "file", "line", "text", "severity": warning|critical}],
  "media":    ["relative/path.png", ...],
  "errors":   ["the check could not run because ..."]
}
"""
import argparse
import json
import os
import re
import sys

CRITERION = re.compile(r"REQ[_-]?(\d{3})[_.-]([a-z])(?![a-z])", re.I)


def empty():
    return {"tests": [], "metrics": {}, "warnings": [], "media": [], "errors": []}


def criterion_of(test_id):
    """test_REQ_001_b_highlight → REQ-001.b (the naming rule test writers follow)."""
    m = CRITERION.search(test_id or "")
    return f"REQ-{m.group(1)}.{m.group(2).lower()}" if m else None


def reader_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="folder the check wrote its output to")
    ap.add_argument("--root", required=True, help="the product folder (worktree) that was checked")
    ap.add_argument("--log", help="the check's own stdout/stderr")
    ap.add_argument("--settings", default="{}", help="kit settings as JSON")
    a = ap.parse_args()
    a.settings = json.loads(a.settings)
    return a


def rel(path, root):
    if not path:
        return path
    try:
        r = os.path.relpath(path, root)
        return path if r.startswith("..") else r
    except ValueError:
        return path


def emit(result):
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
