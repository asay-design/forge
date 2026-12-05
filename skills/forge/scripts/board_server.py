"""Forge board: a local web server that shows and edits the .forge/ ledger.

Started with `forge.py board`. Binds to 127.0.0.1 only. Uses the same
functions as forge.py, so the board and the CLI never disagree.
"""
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import forge
from forge import (F, p, load_yaml, dump_yaml, read_jsonl, entities, requirements, config, profile,
                   next_id, flag_state, status_info, Report, check_ledger, check_pipeline, _set_field)

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "board")
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json"}
LOCK = threading.Lock()
DEMO = False
_cache = {"etag": None, "state": None}


class ApiError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def _die(msg, code=1):
    raise ApiError(msg)


forge.die = _die  # inside the server, a forge error becomes an HTTP 400, not an exit


# ---------------------------------------------------------------- read side
def ledger_etag():
    h = hashlib.sha1()
    for root, dirs, files in os.walk(F):
        dirs.sort()
        for name in sorted(files):
            fp = os.path.join(root, name)
            try:
                st = os.stat(fp)
            except FileNotFoundError:
                continue
            h.update(f"{fp}:{st.st_mtime_ns}:{st.st_size};".encode())
    return h.hexdigest()[:16]


def report_dict(rep):
    return {"errors": rep.errors, "warnings": rep.warnings, "passed": rep.passed}


def runs_using(pid):
    out = []
    for ry in sorted(os.listdir(p("runs"))) if os.path.isdir(p("runs")) else []:
        f = p("runs", ry, "run.yaml")
        if os.path.exists(f) and load_yaml(f).get("pipeline") == pid:
            out.append(ry)
    return out


def build_state():
    versions = entities("versions")
    pipes = {}
    for f in sorted(os.listdir(p("pipelines"))) if os.path.isdir(p("pipelines")) else []:
        if not f.endswith(".yaml"):
            continue
        pid = f[:-5]
        lay = p("pipelines", pid + ".layout.json")
        rep = Report()
        check_ledger(rep)
        if not rep.errors:
            check_pipeline(rep, pid)
        pipes[pid] = {"doc": load_yaml(p("pipelines", f)),
                      "layout": json.load(open(lay)) if os.path.exists(lay) else {},
                      "used_by": runs_using(pid), "check": report_dict(rep)}
    runs = []
    for ry in sorted(os.listdir(p("runs")), reverse=True) if os.path.isdir(p("runs")) else []:
        f = p("runs", ry, "run.yaml")
        if os.path.exists(f):
            runs.append(load_yaml(f))
    history = {}
    for e in read_jsonl(p("flags.jsonl")):
        history.setdefault(e["id"], []).append(e)
    flags = [{"id": k, **v, "history": history.get(k, [])} for k, v in flag_state().items()]
    ledger = Report()
    check_ledger(ledger)
    return {
        "demo": DEMO,
        "config": config(),
        "profile": profile(),
        "versions": versions,
        "requirements": requirements(),
        "decisions": entities("decisions"),
        "pipelines": pipes,
        "runs": runs,
        "flags": flags,
        "status": {vid: status_info(vid) for vid in versions},
        "ledger_check": report_dict(ledger),
    }


def state():
    with LOCK:
        tag = ledger_etag()
        if _cache["etag"] != tag:
            _cache["state"] = build_state()
            _cache["etag"] = tag
        return tag, _cache["state"]


def run_detail(run):
    d = p("runs", run)
    if not os.path.isdir(d):
        raise ApiError(f"no run {run}", 404)
    prompts = sorted(os.listdir(os.path.join(d, "prompts"))) if os.path.isdir(os.path.join(d, "prompts")) else []
    return {"meta": load_yaml(os.path.join(d, "run.yaml")),
            "events": read_jsonl(os.path.join(d, "events.jsonl")),
            "pipeline": load_yaml(os.path.join(d, "pipeline.snapshot.yaml")),
            "prompts": prompts}


def run_file(run, kind, name):
    if "/" in name or ".." in name or kind not in ("prompts", "logs", "results"):
        raise ApiError("bad path")
    fp = p("runs", run, kind, name)
    if not os.path.exists(fp):
        raise ApiError("not found", 404)
    with open(fp, encoding="utf-8", errors="replace") as fh:
        return fh.read()


# ---------------------------------------------------------------- write side
def today():
    return dt.date.today().isoformat()


def clean_list(xs):
    return [x.strip() for x in xs or [] if str(x).strip()]


def save_requirement(body):
    reqs = requirements()
    rid = body.get("id")
    title = (body.get("title") or "").strip()
    if not title:
        raise ApiError("a requirement needs a title")
    if len(title) > 60:
        raise ApiError("title is longer than 60 characters")
    if rid:
        if rid not in reqs:
            raise ApiError(f"{rid} not found", 404)
        r = reqs[rid]
    else:
        vid = body.get("version") or config()["current_version"]
        v = entities("versions").get(vid)
        if not v:
            raise ApiError(f"version {vid} not found")
        if v.get("status") != "planning":
            raise ApiError(f"{vid} is {v.get('status')}; new requirements go to a version in planning")
        rid = next_id("req")
        r = {"id": rid, "status": "draft", "version": vid}
        _append_to_list(p("versions", vid + ".yaml"), "requirements", rid)
    r["title"] = title
    r["description"] = (body.get("description") or "").strip() + "\n"
    r["priority"] = body.get("priority") or r.get("priority") or "should"
    if "acceptance" in body:
        acc = []
        for i, c in enumerate(body["acceptance"] or []):
            text = (c.get("text") or "").strip()
            if text:
                acc.append({"id": f"{rid}.{chr(97 + i)}", "text": text, "check": c.get("check") or "test"})
        r["acceptance"] = acc
    r.setdefault("acceptance", [])
    if "touches" in body:
        r["touches"] = clean_list(body["touches"])
    order = ["id", "title", "description", "acceptance", "priority", "status", "version", "depends_on",
             "touches", "review", "decisions"]
    out = {k: r[k] for k in order if k in r}
    out.update({k: v for k, v in r.items() if k not in out})
    dump_yaml(p("requirements", rid + ".yaml"), out)
    return {"id": rid}


def _append_to_list(path, field, value):
    d = load_yaml(path)
    lst = d.get(field) or []
    if value not in lst:
        lst.append(value)
    d[field] = lst
    dump_yaml(path, d)


def resolve_review(body):
    rid, idx, text = body.get("id"), body.get("index"), (body.get("resolution") or "").strip()
    reqs = requirements()
    if rid not in reqs:
        raise ApiError(f"{rid} not found", 404)
    r = reqs[rid]
    rv = r.get("review") or []
    if not isinstance(idx, int) or not 0 <= idx < len(rv):
        raise ApiError("no such review note")
    rv[idx]["resolution"] = text or None
    dump_yaml(p("requirements", rid + ".yaml"), r)
    return {"id": rid}


def set_req_status(body):
    rid, status = body.get("id"), body.get("status")
    reqs = requirements()
    if rid not in reqs:
        raise ApiError(f"{rid} not found", 404)
    r = reqs[rid]
    if status == "approved":
        open_notes = [x for x in r.get("review") or [] if not x.get("resolution")]
        if open_notes:
            raise ApiError(f"resolve the {len(open_notes)} open review note(s) first")
        if not r.get("acceptance"):
            raise ApiError("add at least one acceptance criterion first")
    if status not in ("approved", "dropped", "draft", "reviewed"):
        raise ApiError("the board can set approved, dropped, draft or reviewed")
    _set_field(p("requirements", rid + ".yaml"), "status", status)
    return {"id": rid}


def decide(body):
    did, key, why = body.get("id"), body.get("key"), (body.get("rationale") or "").strip()
    decs = entities("decisions")
    if did not in decs:
        raise ApiError(f"{did} not found", 404)
    d = decs[did]
    if key not in [o.get("key") for o in d.get("options") or []]:
        raise ApiError("choose one of the options")
    if not why:
        raise ApiError("write why you chose it, in your own words")
    d.update({"status": "decided", "chosen": key, "rationale": why, "date": today()})
    dump_yaml(p("decisions", did + ".yaml"), d)
    return {"id": did}


def freeze_version(body):
    vid = body.get("id")
    vs = entities("versions")
    if vid not in vs:
        raise ApiError(f"{vid} not found", 404)
    v = vs[vid]
    if v.get("status") != "planning":
        raise ApiError(f"{vid} is already {v.get('status')}")
    reqs = requirements()
    pending = [r for r in v.get("requirements") or [] if reqs.get(r, {}).get("status") not in ("approved", "dropped")]
    if pending:
        raise ApiError(f"approve or drop {', '.join(pending)} first")
    if not v.get("requirements"):
        raise ApiError("a version needs at least one requirement")
    v["status"] = "frozen"
    v.setdefault("dates", {})["frozen"] = today()
    dump_yaml(p("versions", vid + ".yaml"), v)
    return {"id": vid}


def release_version(body):
    vid = body.get("id")
    vs = entities("versions")
    if vid not in vs:
        raise ApiError(f"{vid} not found", 404)
    v = vs[vid]
    if v.get("status") != "validating":
        raise ApiError(f"{vid} is {v.get('status')}; only a version whose last run passed can be released")
    st = status_info(vid)
    if st["open_flags"]:
        raise ApiError(f"{len(st['open_flags'])} flag(s) still open")
    v["status"] = "released"
    v.setdefault("dates", {})["released"] = today()
    dump_yaml(p("versions", vid + ".yaml"), v)
    return {"id": vid}


def set_current(body):
    vid = body.get("id")
    if vid not in entities("versions"):
        raise ApiError(f"{vid} not found", 404)
    _set_field(p("forge.yaml"), "current_version", vid)
    return {"id": vid}


def save_pipeline(body):
    doc, layout = body.get("doc") or {}, body.get("layout") or {}
    pid = doc.get("id")
    version = doc.get("version")
    if not version or version not in entities("versions"):
        raise ApiError("the pipeline needs a valid version")
    if not pid:
        pid = "PIPE-" + version.replace("-", "")
    revised_from = None
    if runs_using(pid):  # never change what a run already used: make a new revision
        revised_from = pid
        base = pid.rsplit("-", 1)[0] if pid.count("-") >= 2 else pid
        n = 2
        while os.path.exists(p("pipelines", f"{base}-{n}.yaml")):
            n += 1
        pid = f"{base}-{n}"
    doc["id"] = pid
    for b in doc.get("agents") or []:
        for k in ("requirements", "owns", "directives"):
            if k in b:
                b[k] = clean_list(b[k])
    for b in doc.get("validators") or []:
        for k in ("checks", "tests", "feeds"):
            if k in b:
                b[k] = clean_list(b[k])
    order = ["id", "version", "agents", "validators", "budget", "on_budget_exhausted"]
    out = {k: doc[k] for k in order if k in doc}
    out.setdefault("on_budget_exhausted", "stop_and_report")
    os.makedirs(p("pipelines"), exist_ok=True)
    dump_yaml(p("pipelines", pid + ".yaml"), out)
    with open(p("pipelines", pid + ".layout.json"), "w") as fh:
        json.dump(layout, fh, indent=1)
    _set_field(p("versions", version + ".yaml"), "pipeline", pid)
    rep = Report()
    check_ledger(rep)
    if not rep.errors:
        check_pipeline(rep, pid)
    return {"id": pid, "revised_from": revised_from, "check": report_dict(rep)}


def simulate(body):
    if not DEMO:
        raise ApiError("the simulator is only available with `board --demo`", 403)
    pid = body.get("pipeline")
    if not pid or not os.path.exists(p("pipelines", pid + ".yaml")):
        raise ApiError("choose a pipeline to simulate")
    subprocess.Popen([sys.executable, os.path.join(HERE, "simulate.py"), pid],
                     stdout=subprocess.DEVNULL, stderr=open(p("simulate.log"), "a"))
    return {"started": pid}


POSTS = {
    "/api/requirement": save_requirement,
    "/api/requirement/status": set_req_status,
    "/api/review/resolve": resolve_review,
    "/api/decision/choose": decide,
    "/api/version/freeze": freeze_version,
    "/api/version/release": release_version,
    "/api/version/current": set_current,
    "/api/pipeline": save_pipeline,
    "/api/demo/simulate": simulate,
}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "ForgeBoard/0.1"

    def log_message(self, fmt, *args):
        if os.environ.get("FORGE_BOARD_LOG"):
            super().log_message(fmt, *args)

    def send(self, code, body, ctype="application/json", headers=None):
        data = body if isinstance(body, bytes) else (
            json.dumps(body, ensure_ascii=False, default=str).encode() if ctype == "application/json"
            else body.encode())
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        parts = [x for x in u.path.split("/") if x]
        try:
            if u.path == "/api/state":
                tag, st = state()
                if parse_qs(u.query).get("since", [None])[0] == tag:
                    self.send_response(304)
                    self.end_headers()
                    return
                return self.send(200, {"etag": tag, **st})
            if len(parts) == 3 and parts[:2] == ["api", "run"]:
                return self.send(200, run_detail(parts[2]))
            if len(parts) == 5 and parts[:2] == ["api", "run"]:
                return self.send(200, run_file(parts[2], parts[3], parts[4]), "text/plain; charset=utf-8")
            if parts and parts[0] == "api":
                return self.send(404, {"error": "unknown endpoint"})
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            fp = os.path.realpath(os.path.join(STATIC, name))
            if not fp.startswith(os.path.realpath(STATIC)) or not os.path.isfile(fp):
                return self.send(404, "not found", "text/plain")
            with open(fp, "rb") as fh:
                return self.send(200, fh.read(), MIME.get(os.path.splitext(fp)[1], "application/octet-stream"))
        except ApiError as e:
            return self.send(e.code, {"error": str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        fn = POSTS.get(u.path)
        if not fn:
            return self.send(404, {"error": "unknown endpoint"})
        if self.headers.get("Origin") and not self.headers["Origin"].startswith(
                ("http://127.0.0.1", "http://localhost")):
            return self.send(403, {"error": "cross-origin write refused"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            with LOCK:
                result = fn(body)
                _cache["etag"] = None
            return self.send(200, {"ok": True, **result})
        except ApiError as e:
            return self.send(e.code, {"error": str(e)})
        except Exception as e:  # keep the board alive; show the error in the UI
            return self.send(500, {"error": f"{e.__class__.__name__}: {e}"})


def serve(port, demo=False):
    global DEMO
    DEMO = demo
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Forge board for {os.path.abspath('.')} → http://127.0.0.1:{port}  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
