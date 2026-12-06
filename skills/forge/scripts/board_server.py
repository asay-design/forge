"""Forge board: a local web server that shows and edits the .forge/ ledger.

Started with `forge.py board`. Binds to 127.0.0.1 only. Uses the same
functions as forge.py, so the board and the CLI never disagree.
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import forge
from forge import (F, p, load_yaml, dump_yaml, read_jsonl, entities, requirements, config, profile,
                   next_id, flag_state, status_info, Report, check_ledger, check_pipeline, _set_field,
                   discussions, discussion, add_message, DEFAULT_MODEL_IDS, MODELS, EFFORTS, hazard_map)

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "board")
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json"}
LOCK = threading.Lock()
DEMO = False
_cache = {"etag": None, "state": None}
ASKING = {}  # entity id -> {"since": ts} while Claude answers from the board, or {"error": msg}


class ApiError(Exception):
    def __init__(self, msg, code=400, final=False):
        super().__init__(msg)
        self.code = code
        self.final = final  # for undo: this step can never be undone, so it leaves the list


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
        "hazards": {vid: hazard_map(vid) for vid in versions},
        "ledger_check": report_dict(ledger),
        "discussions": discussions(),
        "discuss": discuss_settings(),
        "asking": dict(ASKING),
        "undo": [{"id": e["id"], "label": e["label"], "ts": e["ts"]} for e in reversed(UNDO[-5:])],
    }


def state():
    with LOCK:
        tag = ledger_etag() + hashlib.sha1(json.dumps([ASKING, [e["id"] for e in UNDO]], sort_keys=True).encode()).hexdigest()[:6]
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
            "prompts": prompts, "tests_lock": forge.load_contract(run)}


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
        vst = entities("versions").get(r.get("version"), {}).get("status")
        if vst != "planning":
            raise ApiError(f"{r.get('version')} is {vst}: its requirements are locked. "
                           "Change it in a version still in planning")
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
        # existing criteria keep their id (validators and flags point at it); new ones get the next free letter
        acc, used = [], {c.get("id") for c in r.get("acceptance") or []}
        for c in body["acceptance"] or []:
            text = (c.get("text") or "").strip()
            if not text:
                continue
            cid = c.get("id") if str(c.get("id") or "").startswith(rid + ".") else None
            if not cid:
                n = 0
                while f"{rid}.{chr(97 + n)}" in used:
                    n += 1
                cid = f"{rid}.{chr(97 + n)}"
            used.add(cid)
            acc.append({"id": cid, "text": text, "check": c.get("check") or "test"})
        r["acceptance"] = acc
    r.setdefault("acceptance", [])
    if "touches" in body:
        r["touches"] = clean_list(body["touches"])
    if "group" in body:
        g = (body.get("group") or "").strip()
        if len(g) > 30:
            raise ApiError("group name is longer than 30 characters")
        if g:
            r["group"] = g
        else:
            r.pop("group", None)
    if "depends_on" in body:
        deps = [d for d in clean_list(body["depends_on"]) if d != rid]
        unknown = [d for d in deps if d not in reqs]
        if unknown:
            raise ApiError(f"{', '.join(unknown)} not found")
        if deps:
            r["depends_on"] = deps
        else:
            r.pop("depends_on", None)
    if "model_hint" in body:
        mh = body.get("model_hint") or {}
        if mh.get("model"):
            if mh["model"] not in MODELS or (mh.get("effort") and mh["effort"] not in EFFORTS):
                raise ApiError("unknown model or effort")
            r["model_hint"] = {k: v for k, v in (("model", mh["model"]), ("effort", mh.get("effort")),
                                                  ("reason", (mh.get("reason") or "").strip())) if v}
        else:
            r.pop("model_hint", None)
    order = ["id", "title", "description", "acceptance", "priority", "status", "version", "group", "depends_on",
             "touches", "model_hint", "review", "hazards", "decisions"]
    out = {k: r[k] for k in order if k in r}
    out.update({k: v for k, v in r.items() if k not in out})
    dump_yaml(p("requirements", rid + ".yaml"), out)
    return {"id": rid}


def _editable(r):
    """Requirements change freely while their version is in planning; after that they are locked."""
    vst = entities("versions").get(r.get("version"), {}).get("status")
    if vst != "planning":
        raise ApiError(f"{r.get('version')} is {vst}: its requirements are locked")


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
    _editable(r)
    rv = r.get("review") or []
    note = body.get("note")
    if note is not None and not (isinstance(idx, int) and 0 <= idx < len(rv) and rv[idx].get("note") == note):
        # the list changed since the board drew it (Claude added or reordered notes): find the note by its text
        idx = next((i for i, x in enumerate(rv) if x.get("note") == note), None)
    if not isinstance(idx, int) or not 0 <= idx < len(rv):
        raise ApiError("that review note changed or is gone; the board will reload it")
    if not text and r.get("status") == "approved":
        raise ApiError(f"{rid} is approved, so every note needs an answer. Unapprove it first to reopen this one")
    rv[idx]["resolution"] = text or None
    dump_yaml(p("requirements", rid + ".yaml"), r)
    return {"id": rid}


def resolve_hazard(body):
    rid, idx, text = body.get("id"), body.get("index"), (body.get("resolution") or "").strip()
    reqs = requirements()
    if rid not in reqs:
        raise ApiError(f"{rid} not found", 404)
    r = reqs[rid]
    _editable(r)
    hz = r.get("hazards") or []
    if not isinstance(idx, int) or not 0 <= idx < len(hz):
        raise ApiError("no such hazard")
    if not text and hz[idx].get("level") == "critical" and r.get("status") == "approved":
        raise ApiError(f"{rid} is approved, so its critical hazards must stay resolved. Unapprove it first to reopen this one")
    hz[idx]["resolution"] = text or None
    dump_yaml(p("requirements", rid + ".yaml"), r)
    return {"id": rid}


def set_req_status(body):
    rid, status = body.get("id"), body.get("status")
    reqs = requirements()
    if rid not in reqs:
        raise ApiError(f"{rid} not found", 404)
    r = reqs[rid]
    _editable(r)
    if status == "approved":
        open_notes = [x for x in r.get("review") or [] if not x.get("resolution")]
        if open_notes:
            raise ApiError(f"resolve the {len(open_notes)} open review note(s) first")
        if not r.get("acceptance"):
            raise ApiError("add at least one acceptance criterion first")
        crit = [h for h in r.get("hazards") or [] if h.get("level") == "critical" and not h.get("resolution")]
        if crit:
            raise ApiError(f"resolve the {len(crit)} critical hazard(s) first")
    if status not in ("approved", "dropped", "draft", "reviewed"):
        raise ApiError("the board can set approved, dropped, draft or reviewed")
    _set_field(p("requirements", rid + ".yaml"), "status", status)
    return {"id": rid}


def tests_uphold(body):
    fid, reason = body.get("flag"), (body.get("reason") or "").strip() or None
    st = flag_state().get(fid)
    if not st or st.get("severity") != "dispute" or st.get("status") != "open":
        raise ApiError(f"{fid} is not an open test dispute")
    forge.uphold_dispute(st["run"], fid, reason)
    return {"flag": fid}


def tests_reopen(body):
    fid, reason = body.get("flag"), (body.get("reason") or "").strip()
    st = flag_state().get(fid)
    if not st or st.get("severity") != "dispute" or st.get("status") != "open":
        raise ApiError(f"{fid} is not an open test dispute")
    if not reason:
        raise ApiError("say what should change in the tests: the test writer gets your words")
    forge.reopen_tests(st["run"], st.get("agent"), reason, [fid])
    return {"flag": fid, "agent": st.get("agent")}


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
    hz = hazard_map(vid)
    if hz["open_critical"]:
        raise ApiError(f"{hz['open_critical']} critical hazard(s) open: see the dependency map")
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
    for b in (doc.get("agents") or []) + (doc.get("validators") or []):
        for k in ("requirements", "owns", "directives", "checks", "tests", "tests_by", "feeds"):
            if k in b:
                b[k] = clean_list(b[k])
        if "instructions" in b:
            text = (b["instructions"] or "").strip()
            if len(text) > 1500:
                raise ApiError(f"{b.get('id')}: extra instructions are longer than 1500 characters")
            if text:
                b["instructions"] = text + "\n" if "\n" in text else text
                b.pop("directives", None)
            else:
                b.pop("instructions", None)
        if not b.get("tests_by"):
            b.pop("tests_by", None)
    if doc.get("tests_review") == "user":
        doc.pop("tests_review")  # the default
    order = ["id", "version", "tests_review", "agents", "validators", "budget", "on_budget_exhausted"]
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


# ---------------------------------------------------------------- discussions
def discuss_settings():
    """Where instant replies come from. Without a logged-in `claude` CLI, Claude answers in the session."""
    d = config().get("discuss") or {}
    cli = os.environ.get("FORGE_CLAUDE_CLI") or d.get("cli") or shutil.which("claude")
    return {"cli": bool(cli and os.path.exists(os.path.expanduser(cli)) or (cli and shutil.which(cli))),
            "model": d.get("model", "sonnet"), "effort": d.get("effort", "low")}


def _cli_path():
    d = config().get("discuss") or {}
    cli = os.environ.get("FORGE_CLAUDE_CLI") or d.get("cli") or shutil.which("claude")
    return os.path.expanduser(cli) if cli else None


PEER_SYSTEM = """You are Claude, acting as a peer in the user's Forge project. The user is the brain; you are the
hands and the reference book. You are discussing one {kind} with them.
Rules:
- Never decide for the user. Lay out trade-offs; when there are options, give 2-4 with pros and cons.
- {recommend}
- Answer their last message directly. Ask at most one focused question back.
- Be scannable: short bullets, no paragraph over three lines, under 180 words.
- Pitch explanations to their level: {level}.
- You may read the project's files to ground your answer. Do not change anything."""


def _thread_prompt(eid):
    kind = "requirement" if eid.startswith("REQ-") else "decision"
    ent = requirements()[eid] if kind == "requirement" else entities("decisions")[eid]
    lines = [f"The {kind} under discussion ({eid}), as stored in the ledger:", "```yaml",
             forge.yaml.safe_dump(ent, sort_keys=False, allow_unicode=True).strip(), "```", "", "The discussion so far:"]
    for m in discussion(eid):
        who = "User" if m["by"] == "user" else "Claude"
        lines.append(f"\n[{who}{' — conclusion' if m.get('kind') == 'settled' else ''}]\n{m['text']}")
    lines.append("\nReply to the user's last message.")
    return kind, "\n".join(lines)


def _ask_worker(eid, cli, model, effort):
    kind, prompt = _thread_prompt(eid)
    prof = profile()
    level = ", ".join(f"{k}: {v}" for k, v in (prof.get("level") or {}).items()) or "not recorded; assume intermediate"
    rec = ("You may state which option you would pick, labelled as your view."
           if (config().get("peer") or {}).get("recommend") else "Do not say which option you prefer.")
    system = PEER_SYSTEM.format(kind=kind, recommend=rec, level=level)
    cmd = [cli, "-p", "--model", model, "--effort", effort, "--tools", "Read,Grep,Glob",
           "--no-session-persistence", "--strict-mcp-config", "--output-format", "json", "--system-prompt", system]
    try:
        out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=300, cwd=os.getcwd())
        res = json.loads(out.stdout or "{}")
        if res.get("is_error") or not res.get("result"):
            raise RuntimeError(res.get("result") or out.stderr.strip()[:300] or "no answer")
        u = res.get("usage") or {}
        toks = sum(u.get(k) or 0 for k in ("input_tokens", "output_tokens",
                                           "cache_creation_input_tokens", "cache_read_input_tokens"))
        with LOCK:
            add_message(eid, "claude", res["result"], model=model, tokens=toks or None)
            ASKING.pop(eid, None)
            _cache["etag"] = None
    except Exception as e:  # shown next to the thread; the user can retry or ask in the session
        with LOCK:
            ASKING[eid] = {"error": f"{e.__class__.__name__}: {e}"[:400]}
            _cache["etag"] = None


def post_message(body):
    eid, text = body.get("id"), body.get("text")
    add_message(eid, "user", text, "settled" if body.get("settle") else "message")
    ASKING.pop(eid, None)
    return {"id": eid}


def ask_claude(body):
    eid = body.get("id")
    cli = _cli_path()
    st = discuss_settings()
    if not st["cli"]:
        raise ApiError("no logged-in `claude` command found; ask in your Claude session instead")
    t = discussion(eid)
    if not t or t[-1].get("by") != "user":
        raise ApiError("write your message first")
    if eid in ASKING and "since" in ASKING[eid]:
        raise ApiError("Claude is already answering")
    model = body.get("model") if body.get("model") in MODELS else st["model"]
    effort = st["effort"] if st["effort"] in EFFORTS else "low"
    ASKING[eid] = {"since": forge.now(), "model": model}
    threading.Thread(target=_ask_worker, args=(eid, cli, model, effort), daemon=True).start()
    return {"id": eid, "model": model}


def set_budget(body):
    vid, n = body.get("id"), body.get("max_tokens")
    vs = entities("versions")
    if vid not in vs:
        raise ApiError(f"{vid} not found", 404)
    v = vs[vid]
    if n in (None, "", 0):
        v.pop("budget", None)
    else:
        try:
            n = int(n)
        except (TypeError, ValueError):
            raise ApiError("the budget is a number of tokens")
        if n < 1000:
            raise ApiError("a budget under 1,000 tokens can't fit a single agent loop")
        v["budget"] = {"max_tokens": n}
    dump_yaml(p("versions", vid + ".yaml"), v)
    return {"id": vid}

# ---------------------------------------------------------------- taking things back
def _trash(rel):
    """Move a ledger file to .forge/trash/ (kept for the record; its ID is never reused)."""
    src = p(rel)
    if os.path.exists(src):
        dst = p("trash", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)


def runs_of_version(vid):
    out = []
    for ry in sorted(os.listdir(p("runs"))) if os.path.isdir(p("runs")) else []:
        f = p("runs", ry, "run.yaml")
        if os.path.exists(f) and load_yaml(f).get("version") == vid:
            out.append(ry)
    return out


def reopen_decision(body):
    did = body.get("id")
    decs = entities("decisions")
    if did not in decs:
        raise ApiError(f"{did} not found", 404)
    d = decs[did]
    if d.get("status") != "decided":
        raise ApiError(f"{did} is {d.get('status')}, not decided")
    prev = {k: d.pop(k) for k in ("chosen", "rationale", "date") if k in d}
    prev["reopened"] = today()
    d.setdefault("history", []).append(prev)
    d["status"] = "open"
    d["date"] = today()
    dump_yaml(p("decisions", did + ".yaml"), d)
    return {"id": did}


def delete_decision(body):
    did = body.get("id")
    decs = entities("decisions")
    if did not in decs:
        raise ApiError(f"{did} not found", 404)
    versions, reqs = entities("versions"), requirements()
    locked, edits = [], []
    for vid, v in versions.items():
        if did in (v.get("decisions") or []):
            (edits if v.get("status") == "planning" else locked).append(("versions", vid, v))
    for rid, r in reqs.items():
        if did in (r.get("decisions") or []):
            st = versions.get(r.get("version"), {}).get("status")
            (edits if st == "planning" else locked).append(("requirements", rid, r))
    sup = [x for x, d in decs.items() if d.get("supersedes") == did]
    if locked or sup:
        who = [f"{i} ({o.get('status') if k == 'versions' else versions.get(o.get('version'), {}).get('status')})"
               for k, i, o in locked] + [f"{x} (supersedes it)" for x in sup]
        raise ApiError(f"{did} is part of the record of {', '.join(who)}: change your choice instead of deleting it")
    for kind, eid, o in edits:
        o["decisions"] = [x for x in o["decisions"] if x != did]
        if not o["decisions"]:
            o.pop("decisions")
        dump_yaml(p(kind, eid + ".yaml"), o)
    _trash(os.path.join("decisions", did + ".yaml"))
    _trash(os.path.join("discussions", did + ".jsonl"))
    return {"id": did}


def delete_requirement(body):
    rid = body.get("id")
    reqs = requirements()
    if rid not in reqs:
        raise ApiError(f"{rid} not found", 404)
    r = reqs[rid]
    _editable(r)
    used = []
    for oid, o in reqs.items():
        if oid != rid and (rid in (o.get("depends_on") or [])
                           or any(rid in (hz.get("with") or []) for hz in o.get("hazards") or [])):
            used.append(oid)
    for f in sorted(os.listdir(p("pipelines"))) if os.path.isdir(p("pipelines")) else []:
        if f.endswith(".yaml"):
            pd = load_yaml(p("pipelines", f))
            if any(rid in (a.get("requirements") or []) for a in pd.get("agents") or []) or any(
                    str(c).startswith(rid + ".") for v in pd.get("validators") or [] for c in v.get("checks") or []):
                used.append(f[:-5])
    if any(str(fl.get("criterion") or "").startswith(rid + ".") for fl in flag_state().values()):
        used.append("flags")
    if used:
        raise ApiError(f"{rid} is used by {', '.join(used)}: drop it instead, or take it out of those first")
    vf = p("versions", r["version"] + ".yaml")
    v = load_yaml(vf)
    v["requirements"] = [x for x in v.get("requirements") or [] if x != rid]
    dump_yaml(vf, v)
    _trash(os.path.join("requirements", rid + ".yaml"))
    _trash(os.path.join("discussions", rid + ".jsonl"))
    return {"id": rid}


def unfreeze_version(body):
    vid = body.get("id")
    vs = entities("versions")
    if vid not in vs:
        raise ApiError(f"{vid} not found", 404)
    v = vs[vid]
    if v.get("status") != "frozen":
        raise ApiError(f"{vid} is {v.get('status')}; only a frozen version that hasn't run can be unfrozen")
    ran = runs_of_version(vid)
    if ran:
        raise ApiError(f"{', '.join(ran)} already ran against {vid}'s requirements; plan changes in the next version")
    v["status"] = "planning"
    (v.get("dates") or {}).pop("frozen", None)
    dump_yaml(p("versions", vid + ".yaml"), v)
    return {"id": vid}


def withdraw_message(body):
    eid = body.get("id")
    t = discussion(eid)
    if not t or t[-1].get("by") != "user":
        raise ApiError("only your last message can be withdrawn, before Claude answers it")
    if "since" in ASKING.get(eid, {}):
        raise ApiError("Claude is already answering it")
    fp = p("discussions", eid + ".jsonl")
    with open(fp) as fh:
        kept = [ln for ln in fh.read().splitlines() if ln.strip()][:-1]
    if kept:
        with open(fp, "w") as fh:
            fh.write("\n".join(kept) + "\n")
    else:
        os.remove(fp)
    ASKING.pop(eid, None)
    return {"id": eid, "kind": t[-1].get("kind")}


# ---------------------------------------------------------------- undo
# Every board action below writes ledger files. Before it runs, the board keeps a copy of what it
# changes; Undo puts the copy back, but only while those files are exactly as the action left them
# (so it never overwrites what Claude or a run wrote since). The list lives in memory: a restart clears it.
UNDO, UNDO_MAX = [], 50
UNDO_LABEL = {
    "/api/requirement": lambda b, r: f"{'Edit' if b.get('id') else 'Create'} {r.get('id')}",
    "/api/requirement/status": lambda b, r: {"approved": "Approve", "dropped": "Drop", "reviewed": "Unapprove",
                                             "draft": "Restore"}.get(b.get("status"), "Change") + f" {b.get('id')}",
    "/api/requirement/delete": lambda b, r: f"Delete {b.get('id')}",
    "/api/review/resolve": lambda b, r: f"Answer on {b.get('id')}",
    "/api/hazard/resolve": lambda b, r: f"Hazard answer on {b.get('id')}",
    "/api/decision/choose": lambda b, r: f"Decide {b.get('id')}",
    "/api/decision/reopen": lambda b, r: f"Reopen {b.get('id')}",
    "/api/decision/delete": lambda b, r: f"Delete {b.get('id')}",
    "/api/version/freeze": lambda b, r: f"Freeze {b.get('id')}",
    "/api/version/unfreeze": lambda b, r: f"Unfreeze {b.get('id')}",
    "/api/version/current": lambda b, r: f"Make {b.get('id')} current",
    "/api/version/budget": lambda b, r: f"Budget of {b.get('id')}",
    "/api/pipeline": lambda b, r: f"Save {r.get('id') or 'pipeline'}",
    "/api/discuss": lambda b, r: f"{'Conclusion' if b.get('settle') else 'Message'} on {b.get('id')}",
    "/api/discuss/withdraw": lambda b, r: f"Withdraw message on {b.get('id')}",
}


def _snapshot():
    snap = {}
    for root, dirs, files in os.walk(F):
        if os.path.abspath(root) == os.path.abspath(F):
            dirs[:] = [d for d in dirs if d != "runs"]  # runs and flags are the record of what happened; never undone
            files = [n for n in files if n != "flags.jsonl"]
        for n in files:
            fp = os.path.join(root, n)
            with open(fp, "rb") as fh:
                snap[os.path.relpath(fp, F)] = fh.read()
    return snap


def _sha(data):
    return None if data is None else hashlib.sha1(data).hexdigest()


def _read(rel):
    try:
        with open(os.path.join(F, rel), "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _record(path, body, result, before):
    after = _snapshot()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if not changed:
        return None
    e = {"id": hashlib.sha1(f"{forge.now()}{changed}{len(UNDO)}".encode()).hexdigest()[:10],
         "label": UNDO_LABEL[path](body, result), "ts": forge.now(),
         "before": {k: before.get(k) for k in changed}, "after": {k: _sha(after.get(k)) for k in changed}}
    UNDO.append(e)
    del UNDO[:-UNDO_MAX]
    return {"id": e["id"], "label": e["label"]}


def _yaml_of(data):
    return (forge.yaml.safe_load(data.decode()) or {}) if data else {}


def _check_undo(e):
    moved = [k for k, sha in e["after"].items() if _sha(_read(k)) != sha]
    if moved:
        raise ApiError(f"can't undo “{e['label']}”: {', '.join(moved)} changed after it (in your Claude session or a run). "
                       "Change it by hand instead", final=True)
    # the state undo would bring back must respect the same locks as the board
    vstat = {vid: v.get("status") for vid, v in entities("versions").items()}
    for k, data in e["before"].items():
        if k.startswith("versions" + os.sep) and data:
            vstat[os.path.basename(k)[:-5]] = _yaml_of(data).get("status")
    for k, data in e["before"].items():
        if k.startswith("versions" + os.sep) and data and _yaml_of(data).get("status") == "planning":
            ran = runs_of_version(os.path.basename(k)[:-5])
            if ran:
                raise ApiError(f"can't undo “{e['label']}”: {', '.join(ran)} already ran against it", final=True)
        for side in (data, _read(k)):
            if k.startswith("requirements" + os.sep) and side:
                vid = _yaml_of(side).get("version")
                if vstat.get(vid) not in (None, "planning"):
                    raise ApiError(f"can't undo “{e['label']}”: {vid} is {vstat[vid]}, its requirements are locked"
                                   + (". Unfreeze it first" if vstat[vid] == "frozen" else ""))
        if k.startswith("pipelines" + os.sep) and k.endswith(".yaml"):
            ran = runs_using(os.path.basename(k)[:-5])
            if ran:
                raise ApiError(f"can't undo “{e['label']}”: {', '.join(ran)} ran this pipeline. Edit it to make a new revision", final=True)


def undo(body):
    if not UNDO:
        raise ApiError("nothing to undo")
    e = UNDO[-1]
    if body.get("id") and body["id"] != e["id"]:
        raise ApiError("that was already undone, or something newer came after it")
    try:
        _check_undo(e)
    except ApiError as err:
        if err.final:
            UNDO.pop()  # it can never be undone now; let the older steps through
        raise
    for k, data in e["before"].items():
        fp = os.path.join(F, k)
        if data is None:
            if os.path.exists(fp):
                os.remove(fp)
        else:
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "wb") as fh:
                fh.write(data)
    UNDO.pop()
    return {"undone": e["label"]}


POSTS = {
    "/api/requirement": save_requirement,
    "/api/requirement/status": set_req_status,
    "/api/review/resolve": resolve_review,
    "/api/tests/uphold": tests_uphold,
    "/api/tests/reopen": tests_reopen,
    "/api/hazard/resolve": resolve_hazard,
    "/api/decision/choose": decide,
    "/api/version/freeze": freeze_version,
    "/api/version/release": release_version,
    "/api/version/current": set_current,
    "/api/pipeline": save_pipeline,
    "/api/demo/simulate": simulate,
    "/api/discuss": post_message,
    "/api/discuss/ask": ask_claude,
    "/api/version/budget": set_budget,
    "/api/version/unfreeze": unfreeze_version,
    "/api/decision/reopen": reopen_decision,
    "/api/decision/delete": delete_decision,
    "/api/requirement/delete": delete_requirement,
    "/api/discuss/withdraw": withdraw_message,
    "/api/undo": undo,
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
                before = _snapshot() if u.path in UNDO_LABEL else None
                result = fn(body)
                if before is not None:
                    result["undo"] = _record(u.path, body, result, before)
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
