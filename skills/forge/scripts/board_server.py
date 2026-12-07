"""The Forge board: a local web page over the ledger (schema 2).

It only listens on 127.0.0.1 and refuses requests from other origins or hosts. Everything
it shows comes from .forge/, so it works without any Claude session. Long jobs (drafting,
reviewing, answering a question, running a build) run in the background and show up in
the state the page polls.
"""
import glob
import hashlib
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chat  # noqa: E402
import iterations as IT  # noqa: E402
import kits  # noqa: E402
import ledger as L  # noqa: E402
import runner  # noqa: E402
import usage  # noqa: E402
from ledger import ForgeError  # noqa: E402

STATIC = os.path.join(L.SKILL_DIR, "board")
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json"}
DEMO = False
PORT = 7777
LOCK = threading.RLock()
JOBS = {}          # key -> {"kind", "ref", "started", "error"?}; finished jobs are dropped
TRIES = {}         # iteration -> the build the user is trying: {"proc", "port", "url", "worktree", "includes", ...}
_cache = {"etag": None, "state": None}
_cli = {"checked": 0, "logged_in": None}


class ApiError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------- state
def ledger_etag():
    h = hashlib.sha1()
    for f in sorted(glob.glob(L.p("**", "*"), recursive=True)):
        if f"{os.sep}.git{os.sep}" in f + os.sep or not os.path.isfile(f):
            continue
        st = os.stat(f)
        h.update(f"{f}{st.st_mtime_ns}{st.st_size}".encode())
    h.update(json.dumps(JOBS, sort_keys=True, default=str).encode())
    h.update(str(_cli["logged_in"]).encode())
    h.update(json.dumps({i: [t["port"], try_alive(t)] for i, t in TRIES.items()}).encode())
    h.update(json.dumps(sorted(L.try_env())).encode())
    return h.hexdigest()[:16]


def cli_status():
    import time
    if time.time() - _cli["checked"] > 60:
        _cli["checked"] = time.time()
        _cli["logged_in"] = chat.logged_in()
    return _cli["logged_in"]


def runs_state():
    out = []
    for meta in L.runs_meta():
        try:
            meta["state"] = L.run_state(meta.get("id"))
        except ForgeError:
            continue
        out.append(meta)
    return out


def kit_state():
    try:
        k = kits.load()
    except ForgeError:
        return None
    return {"name": k.get("name"), "version": k.get("version"), "area": k.get("area"), "description": k.get("description"),
            "checks": {n: c.get("description") for n, c in (k.get("checks") or {}).items()},
            "templates": {n: t.get("description") for n, t in (k.get("pipelines") or {}).items()},
            "user_decisions": k.get("user_decisions") or [], "needs_approval": k.get("needs_approval") or [],
            "validation_media": k.get("validation_media") or [], "weak_at": k.get("weak_at") or [],
            "settings": k.get("settings") or {}, "estimates": k.get("estimates") or {}, "upgrade": kits.upgrade_info(),
            "can_run": bool((k.get("try") or {}).get("commands")), "run_label": (k.get("try") or {}).get("label")}


def pipelines_state():
    out = {}
    names = kits.check_names()
    for f in sorted(glob.glob(L.p("pipelines", "PIPE-*.yaml"))):
        pid = os.path.basename(f)[:-5]
        doc = L.load_yaml(f)
        rep = L.Report()
        if not doc.get("legacy"):
            try:
                L.check_pipeline(rep, pid, names)
            except Exception as e:  # a half-edited pipeline must not break the page
                rep.err(str(e))
        out[pid] = {"doc": doc, "check": rep.as_dict()}
    return out


def build_state():
    rep = L.Report()
    L.check_ledger(rep)
    docs = L.load_yaml(L.p("docs", "index.yaml")) if os.path.exists(L.p("docs", "index.yaml")) else {"blocks": [], "edges": []}
    tags = (L.git("tag", "--list", "v*", cwd=L.F) or "").split() if L.ledger_is_repo() else []
    return {
        "demo": DEMO, "config": L.config(), "profile": L.profile(), "depth": L.depth_for(),
        "status": L.status_info(), "versions": L.entities("versions"), "iterations": L.entities("iterations"),
        "requirements": L.requirements(), "decisions": L.entities("decisions"), "issues": L.entities("issues"),
        "notes": L.entities("notes"), "knowledge": L.entities("knowledge"), "docs": docs, "pipelines": pipelines_state(), "runs": runs_state(),
        "kit": kit_state(), "consultations": chat.open_consultations(), "jobs": dict(JOBS), "tags": tags,
        "pending_builds": L.pending_builds(), "tries": {i: try_info(i, t) for i, t in TRIES.items()},
        "try_env": sorted(L.try_env()),
        "pricing": {f: L.price(f) for f in L.PRICES},
        "spend": {vid: usage.breakdown(vid) for vid in L.entities("versions")},
        "cli": {"logged_in": cli_status()}, "ledger_check": rep.as_dict(),
        "discussions": {os.path.basename(f)[:-6]: L.read_jsonl(f) for f in glob.glob(L.p("discussions", "*.jsonl"))},
    }


def state():
    tag = ledger_etag()
    if _cache["etag"] != tag:
        with LOCK:
            _cache["state"] = build_state()
            _cache["etag"] = tag
    return tag, _cache["state"]


def run_detail(run):
    d = L.run_dir(run)
    meta = L.load_yaml(os.path.join(d, "run.yaml"))
    meta["state"] = L.run_state(run)
    reports = {}
    rdir = os.path.join(d, "results")
    for f in sorted(os.listdir(rdir)) if os.path.isdir(rdir) else []:
        if f.endswith(".report.yaml"):
            reports[f[:-12]] = L.load_yaml(os.path.join(rdir, f))
    snap = os.path.join(d, "pipeline.snapshot.yaml")
    pdir = os.path.join(d, "prompts")
    return {"meta": meta, "events": L.events(run), "pipeline": L.load_yaml(snap) if os.path.exists(snap) else {},
            "reports": reports, "prompts": sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []}


def run_file(run, kind, name):
    if kind not in ("prompts", "logs", "results") or "/" in name or ".." in name:
        raise ApiError("no such file", 404)
    fp = os.path.join(L.run_dir(run), kind, name)
    if not os.path.isfile(fp):
        raise ApiError("no such file", 404)
    return open(fp, encoding="utf-8", errors="replace").read()


def run_media(run, rel):
    """A screenshot or render a check saved under the run's results (images only, never outside that folder)."""
    base = os.path.realpath(os.path.join(L.run_dir(run), "results"))
    import urllib.parse
    fp = os.path.realpath(os.path.join(base, urllib.parse.unquote(rel)))
    if not fp.startswith(base + os.sep) or not fp.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")) or not os.path.isfile(fp):
        raise ApiError("no such file", 404)
    ext = fp.rsplit(".", 1)[-1].lower()
    return open(fp, "rb").read(), {"jpg": "image/jpeg"}.get(ext, f"image/{ext}")


def doc_text(bid, tag=None):
    if "/" in bid or ".." in bid:
        raise ApiError("no such block", 404)
    name = f"{bid}.md"
    if tag:
        txt = L.git("show", f"{tag}:docs/{name}", cwd=L.F)
        if txt is None:
            raise ApiError(f"{bid} did not exist at {tag}", 404)
        return txt
    fp = L.p("docs", name)
    if not os.path.exists(fp):
        raise ApiError("no such block", 404)
    return open(fp, encoding="utf-8").read()


def at_tag(tag):
    """The ledger as it was when a version was closed: docs index, decisions, notes, iterations."""
    if tag not in ((L.git("tag", "--list", "v*", cwd=L.F) or "").split()):
        raise ApiError(f"no tag {tag}", 404)
    import yaml
    files = (L.git("ls-tree", "-r", "--name-only", tag, cwd=L.F) or "").splitlines()

    def load_all(folder):
        out = {}
        for f in files:
            if f.startswith(folder + "/") and f.endswith(".yaml"):
                d = yaml.safe_load(L.git("show", f"{tag}:{f}", cwd=L.F) or "") or {}
                out[d.get("id", f)] = d
        return out
    idx = L.git("show", f"{tag}:docs/index.yaml", cwd=L.F)
    return {"tag": tag, "docs": yaml.safe_load(idx or "") or {"blocks": [], "edges": []},
            "decisions": load_all("decisions"), "notes": load_all("notes"), "iterations": load_all("iterations"),
            "knowledge": load_all("knowledge")}


# ---------------------------------------------------------------- background jobs
def job(key, kind, ref, fn):
    with LOCK:
        if key in JOBS and not JOBS[key].get("error"):
            raise ApiError(f"{ref} is already busy ({JOBS[key]['kind']})")
        JOBS[key] = {"kind": kind, "ref": ref, "started": L.now()}

    def work():
        err = None
        try:
            fn()
        except Exception as e:  # shown next to the element; the user can retry
            err = str(e) if isinstance(e, ForgeError) else f"{e.__class__.__name__}: {e}"
            if not isinstance(e, ForgeError):
                traceback.print_exc()
        with LOCK:
            if err:
                JOBS[key] = {**JOBS.get(key, {}), "error": err}
            else:
                JOBS.pop(key, None)
            _cache["etag"] = None
    threading.Thread(target=work, daemon=True).start()
    return {"job": key}


def clear_job(b):
    with LOCK:
        JOBS.pop(b.get("key"), None)
    return {}


# ---------------------------------------------------------------- actions
def need(b, *keys):
    for k in keys:
        if b.get(k) in (None, ""):
            raise ApiError(f"missing {k}")


def it_new(b):
    need(b, "description")
    it = IT.new(b["description"], b.get("title"), b.get("fix") or None)
    if b.get("draft", True):
        job(f"draft:{it['id']}", "drafting", it["id"], lambda: IT.draft(it["id"]))
    return {"id": it["id"]}


def it_draft(b):
    need(b, "id")
    return job(f"draft:{b['id']}", "drafting", b["id"], lambda: IT.draft(b["id"]))


def it_approve(b):
    need(b, "id")
    IT.approve(b["id"])
    if b.get("build"):
        return run_start({"id": b["id"]})
    return {}


def it_answer(b):
    need(b, "id", "question", "text")
    IT.answer(b["id"], b["question"], b["text"])
    run = runner.latest_run(b["id"])
    if run and L.run_state(run) == "waiting":
        it = L.get(b["id"])
        if not [q for q in it.get("questions") or [] if q.get("run") == run and not q.get("answer")]:
            runner.spawn(["run", "exec", "--resume", run])
    return {}


# ---------------------------------------------------------------- Try it: run a build waiting for validation
def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def try_alive(t):
    return t and t["proc"].poll() is None


def try_info(iid, t):
    return {k: t.get(k) for k in ("port", "url", "worktree", "includes", "started", "run", "argv", "commit", "linked")} | {"alive": try_alive(t)}


def try_start(b):
    """Run a build waiting for validation ({"id": IT}) or the product as a version shipped it ({"version": V}), each
    from its own folder, never the project folder, with the kit's try command."""
    if b.get("version"):
        vid = b["version"]
        with LOCK:
            t = TRIES.get(vid)
            if try_alive(t):
                return try_info(vid, t)
            try:
                root, commit = L.version_checkout(vid)
            except ForgeError as e:
                raise ApiError(str(e))
            log_path = os.path.join(os.path.dirname(root), vid + ".try.log")
            return launch_try(vid, root, log_path, {"run": None, "includes": [vid], "commit": commit})
    need(b, "id")
    iid = b["id"]
    with LOCK:
        t = TRIES.get(iid)
        if try_alive(t):
            return try_info(iid, t)
        build = next((x for x in L.pending_builds(L.get(iid).get("version")) if x["iteration"] == iid), None)
        if not build or not build.get("worktree") or not os.path.isdir(build["worktree"]):
            raise ApiError(f"{iid} has no build waiting for validation")
        return launch_try(iid, build["worktree"], os.path.join(L.run_dir(build["run"]), "try.log"),
                          {"run": build["run"], "includes": build["stacked_on"] + [iid]})


def launch_try(key, root, log_path, extra):
    """Start the kit's try command in `root` (call with LOCK held) and wait until its URL answers."""
    extra = {**extra, "linked": L.link_local_files(root)}
    kit = kits.load()
    port = free_port()
    try:
        argv, url = kits.try_plan(kit, root, port)
    except ForgeError as e:
        raise ApiError(str(e))
    log = open(log_path, "w", encoding="utf-8")
    log.write("$ " + " ".join(argv) + "\n")
    log.flush()
    import subprocess
    proc = subprocess.Popen(argv, cwd=root, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                            env={**os.environ, **L.try_env(), "PYTHONDONTWRITEBYTECODE": "1", "PORT": str(port)})
    t = TRIES[key] = {"proc": proc, "port": port, "url": url, "worktree": root, "started": L.now(), "argv": argv,
                      "log": log_path, **extra}
    if url:  # wait until it answers, or report why it did not start
        import socket
        import time
        end = time.time() + 20
        while time.time() < end:
            if proc.poll() is not None:
                TRIES.pop(key, None)
                raise ApiError(f"it stopped at once: {open(log_path, errors='replace').read()[-400:]}")
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.25)
    return try_info(key, t)


def try_env(b):
    """Set (or clear, with an empty value) a variable Try it passes to the build. Values never come back to the page."""
    need(b, "name")
    return {"names": L.set_try_env(b["name"].strip(), b.get("value") or "")}


def try_stop(b):
    need(b, "id")
    stop_try(b["id"])
    return {}


def stop_try(iid):
    import signal
    t = TRIES.pop(iid, None)
    if try_alive(t):
        try:
            os.killpg(t["proc"].pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            t["proc"].wait(timeout=5)
        except Exception:  # noqa: BLE001
            os.killpg(t["proc"].pid, signal.SIGKILL)


def stop_all_tries():
    for iid in list(TRIES):
        stop_try(iid)


def it_test_change(b):
    need(b, "id", "change")
    IT.decide_test_change(b["id"], b["change"], bool(b.get("approve")), b.get("reason"))
    run = runner.latest_run(b["id"])
    if run and L.run_state(run) == "waiting" and not [a for a in L.pending_actions()
                                                      if a.get("ref") == b["id"] and a["kind"] in ("question", "test_change")]:
        runner.spawn(["run", "exec", "--resume", run])
    return {}


def it_validate(b):
    need(b, "id")
    if b.get("ok"):
        stop_try(b["id"])  # its folder goes away once merged
    res = IT.validate(b["id"], ok=bool(b.get("ok")), issue=b.get("issue"), note=b.get("note"), manual=b.get("manual"), gone=b.get("gone"))
    if b.get("ok") and b.get("review", True):
        job(f"review:{b['id']}", "explaining", b["id"], lambda: IT.review(b["id"]))
    return res


def it_review(b):
    need(b, "id")
    return job(f"review:{b['id']}", "explaining", b["id"], lambda: IT.review(b["id"]))


def it_rebuild(b):
    need(b, "id")
    IT.rebuild(b["id"])
    return run_start({"id": b["id"]})


def it_drop(b):
    need(b, "id", "reason")
    IT.drop(b["id"], b["reason"])
    return {}


def run_start(b):
    need(b, "id")
    run = runner.start(b["id"])
    return {"run": run, "pid": runner.spawn(["run", "exec", "--resume", run])}


def run_resume(b):
    need(b, "run")
    st = L.run_state(b["run"])
    if st not in ("waiting", "stopped", "fail"):
        raise ApiError(f"{b['run']} is {st}")
    return {"pid": runner.spawn(["run", "exec", "--resume", b["run"]])}


def decide(b):
    need(b, "id", "choice", "why")
    d = L.get(b["id"])
    keys = [o.get("key") for o in d.get("options") or []]
    if keys and b["choice"] not in keys:
        raise ApiError(f"'{b['choice']}' is not an option")
    if d.get("status") == "decided":
        d.setdefault("history", []).append({k: d.get(k) for k in ("chosen", "rationale", "decided_by", "date")})
    d.update({"status": "decided", "chosen": b["choice"], "rationale": b["why"].strip(), "decided_by": "user",
              "date": L.today()})
    if b.get("expires"):
        d["expires"] = b["expires"]
    L.save(d)
    L.note_decision(d)
    L.ledger_commit(f"{b['id']} decided by the user: {b['choice']}")
    it = L.get(d.get("iteration") or "", {}) if d.get("iteration") else {}
    if d["id"] in (it.get("asked_first") or []) and it.get("step") == "spec" \
            and all(L.get(x, {}).get("status") == "decided" for x in it["asked_first"]):
        job(f"draft:{it['id']}", "drafting", it["id"], lambda: IT.draft(it["id"]))
        return {"drafting": it["id"]}
    return {}


def usage_import(b):
    with LOCK:
        return {"changed": usage.import_sessions()}


def issue_close(b):
    need(b, "id", "reason")
    L.close_issue(b["id"], b["reason"])
    return {}


def issue_confirm(b):
    need(b, "id")
    L.confirm_issue(b["id"])
    return {}


def issue_reopen(b):
    need(b, "id", "text")
    L.reopen_issue(b["id"], b["text"])
    return {}


def withdraw(b):
    need(b, "id", "reason")
    L.withdraw_decision(b["id"], b["reason"])
    return {}


def reopen(b):
    need(b, "id")
    d = L.get(b["id"])
    d.setdefault("history", []).append({**{k: d.get(k) for k in ("chosen", "rationale", "decided_by", "date")},
                                        "reopened": L.today(), "reason": b.get("reason")})
    d.update({"status": "open", "chosen": None, "rationale": None, "decided_by": None})
    if d.get("kind") == "implementation":
        d["kind"] = "user"
    L.save(d)
    L.ledger_commit(f"{b['id']} reopened")
    return {}


EDITABLE_BLOCK = ("model", "effort", "owns", "instructions", "assignee", "max_loops", "name")


def pipeline_block(b):
    need(b, "pipeline", "block")
    path = L.p("pipelines", b["pipeline"] + ".yaml")
    pipe = L.load_yaml(path)
    it = L.get(pipe.get("iteration"), {})
    if it.get("step") != "design":
        raise ApiError("the pipeline can only change before the design is approved")
    blk = next((x for x in (pipe.get("agents") or []) + (pipe.get("checks") or []) if x["id"] == b["block"]), None)
    if not blk:
        raise ApiError(f"no block {b['block']}")
    for k in EDITABLE_BLOCK:
        if k in b:
            blk[k] = b[k]
    L.dump_yaml(path, pipe)
    L.ledger_commit(f"{b['pipeline']}: {b['block']} edited")
    return {}


def req_edit(b):
    need(b, "id")
    r = L.get(b["id"])
    it = L.get(r.get("iteration"), {})
    if it.get("step") not in ("spec", "design"):
        raise ApiError("a requirement can only change before the design is approved")
    if "title" in b:
        r["title"] = b["title"][:80]
    if "description" in b:
        r["description"] = b["description"]
    if "acceptance" in b:
        import string
        letters = iter(string.ascii_lowercase)
        r["acceptance"] = [{"id": f"{r['id']}.{next(letters)}", "text": c["text"].strip(), "check": c.get("check", "test")}
                           for c in b["acceptance"] if (c.get("text") or "").strip()]
    L.save(r)
    if it.get("pipeline"):  # keep the checks' criteria in step with the edited requirement
        path = L.p("pipelines", it["pipeline"] + ".yaml")
        pipe = L.load_yaml(path)
        agents = {a["id"]: a for a in pipe.get("agents") or []}
        for c in pipe.get("checks") or []:
            crit = [(x["id"], x.get("check")) for rid in agents.get(c.get("feeds"), {}).get("requirements") or []
                    for x in L.get(rid).get("acceptance") or []]
            want = "test" if c.get("kind") == "script" else "review"
            c["criteria"] = [i for i, ch in crit if ch == want]
        L.dump_yaml(path, pipe)
    L.ledger_commit(f"{b['id']} edited by the user")
    return {}


def chat_ask(b):
    need(b, "text")
    key = f"chat:{b.get('consult') or 'new'}"
    return job(key, "answering", b.get("ref") or b.get("consult") or "project",
               lambda: chat.ask(b["text"], b.get("ref"), b.get("consult")))


def chat_close(b):
    need(b, "consult")
    n = chat.close(b["consult"], b.get("summary"))
    return {"note": n and n["id"]}


def chat_action(kind, params):
    """What a proposed chat action does: exactly what the matching board button does."""
    p = dict(params or {})
    if kind == "new_version":
        return version_new({"label": str(p.get("label") or ""), "name": p.get("name"), "goal": p.get("goal")})
    if kind == "new_iteration":
        return it_new({"description": p.get("description") or p.get("title") or "", "title": p.get("title"),
                       "fix": p.get("fixes") or None, "draft": bool(p.get("draft", False))})
    if kind == "edit_requirement":
        return req_edit({k: v for k, v in p.items() if k in ("id", "title", "description", "acceptance")})
    if kind == "withdraw_decision":
        return withdraw({"id": p.get("id"), "reason": p.get("reason") or "no longer applies (from the chat)"})
    if kind == "reopen_decision":
        return reopen({"id": p.get("id"), "reason": p.get("reason") or "reopened from the chat"})
    if kind == "set_budget":
        return budget({k: v for k, v in p.items() if k in ("usd_per_iteration", "usd_per_version", "usd_block_cap")})
    if kind == "resume_run":
        return run_resume({"run": p.get("run")})
    if kind == "drop_iteration":
        return it_drop({"id": p.get("id"), "reason": p.get("reason") or "dropped from the chat"})
    raise ApiError(f"unknown action {kind}")


def chat_apply(b):
    need(b, "consult", "turn", "index")
    return chat.apply_action(b["consult"], b["turn"], b["index"], chat_action)


def chat_discard(b):
    need(b, "consult", "turn", "index")
    return chat.discard_action(b["consult"], b["turn"], b["index"])


def knowledge_edit(b):
    need(b, "id")
    return chat.edit_knowledge(b["id"], b.get("title"), b.get("body"), b.get("topic"))


def knowledge_delete(b):
    need(b, "id")
    chat.delete_knowledge(b["id"])
    return {}


def note_edit(b):
    need(b, "id")
    chat.edit_note(b["id"], b.get("summary"), b.get("effect"))
    return {}


def version_new(b):
    need(b, "label")
    cfg = L.config()
    vid = L.next_id("version")
    L.save({"id": vid, "label": b["label"], "name": b.get("name") or "", "goal": b.get("goal") or "",
            "status": "planning", "iterations": [], "out_of_scope": [], "budget": None,
            "dates": {"created": L.today(), "closed": None}})
    cfg["current_version"] = vid
    L.save_config(cfg)
    L.ledger_commit(f"{vid} {b['label']} created")
    return {"id": vid}


def version_close(b):
    vid = b.get("id") or L.config().get("current_version")
    v = L.get(vid)
    busy = [i for i in v.get("iterations") or [] if L.get(i, {}).get("step") not in ("done", "dropped")]
    if busy and not b.get("force"):
        raise ApiError(f"{vid} still has iterations in progress: {', '.join(busy)}")
    v["status"] = "closed"
    v.setdefault("dates", {})["closed"] = L.today()
    v["product_commit"] = L.product_head()
    L.save(v)
    L.ledger_commit(f"{vid} {v.get('label')} closed")
    tag = f"v{v.get('label') or vid}"
    L.git("tag", "-f", tag, cwd=L.F)
    return {"tag": tag}


def budget(b):
    """Dollars at API prices (usd_per_iteration, usd_per_version, usd_block_cap per loop) and loops per builder."""
    L.convert_budget_to_usd()
    cfg = L.config()
    num = lambda x: None if x in (None, "") else float(x)
    for k in ("usd_per_iteration", "usd_per_version"):
        if k in b:
            cfg.setdefault("budget", {})[k] = num(b[k])
    if "usd_block_cap" in b:
        cfg.setdefault("runner", {})["usd_block_cap"] = num(b["usd_block_cap"])
    if "max_loops" in b and b["max_loops"] not in (None, ""):
        cfg.setdefault("budget", {})["max_loops"] = int(b["max_loops"])
    L.save_config(cfg)
    L.ledger_commit("Budget changed")
    return {}


def kit_upgrade(b):
    info = kits.upgrade_info()
    if not info or not info.get("changed"):
        raise ApiError("the kit is up to date")
    kits.use(info["name"])
    L.ledger_commit(f"Kit {info['name']} upgraded {info['pinned']} → {info['available']}")
    return {}


def kit_settings(b):
    cfg = L.config()
    cfg.setdefault("kit", {}).setdefault("settings", {}).update(b.get("settings") or {})
    L.save_config(cfg)
    L.ledger_commit("Kit settings changed")
    return {}


def profile_detail(b):
    if b.get("detail") not in L.DEPTHS + (None,):
        raise ApiError("detail must be basic, intermediate or expert")
    path = L.p("profile.yaml")
    prof = L.load_yaml(path) if os.path.exists(path) else {}
    if b.get("detail"):
        prof["detail"] = b["detail"]
    else:
        prof.pop("detail", None)
    L.dump_yaml(path, prof)
    L.ledger_commit("Detail level changed")
    return {}


POSTS = {
    "/api/it/new": it_new, "/api/it/draft": it_draft, "/api/it/approve": it_approve, "/api/it/answer": it_answer,
    "/api/it/validate": it_validate, "/api/it/review": it_review, "/api/it/drop": it_drop,
    "/api/run/start": run_start, "/api/run/resume": run_resume, "/api/it/rebuild": it_rebuild, "/api/it/test_change": it_test_change,
    "/api/try/start": try_start, "/api/try/stop": try_stop, "/api/withdraw": withdraw, "/api/issue/close": issue_close,
    "/api/issue/confirm": issue_confirm, "/api/issue/reopen": issue_reopen, "/api/try/env": try_env, "/api/usage/import": usage_import,
    "/api/chat/apply": chat_apply, "/api/chat/discard": chat_discard,
    "/api/knowledge/edit": knowledge_edit, "/api/knowledge/delete": knowledge_delete,
    "/api/decide": decide, "/api/reopen": reopen,
    "/api/pipeline/block": pipeline_block, "/api/req/edit": req_edit,
    "/api/chat/ask": chat_ask, "/api/chat/close": chat_close, "/api/note/edit": note_edit,
    "/api/version/new": version_new, "/api/version/close": version_close, "/api/budget": budget,
    "/api/kit/upgrade": kit_upgrade, "/api/kit/settings": kit_settings, "/api/profile/detail": profile_detail,
    "/api/job/clear": clear_job,
}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "ForgeBoard/2"

    def log_message(self, fmt, *args):
        if os.environ.get("FORGE_BOARD_LOG"):
            super().log_message(fmt, *args)

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (
            json.dumps(body, ensure_ascii=False, default=str).encode() if ctype == "application/json" else body.encode())
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self):
        """Only this machine, by its loopback names (guards against DNS rebinding)."""
        return (self.headers.get("Host") or "").lower() in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.host_ok():
            return self.send(403, {"error": "unknown host"})
        u = urlparse(self.path)
        parts = [x for x in u.path.split("/") if x]
        q = parse_qs(u.query)
        try:
            if u.path == "/api/state":
                tag, st = state()
                if q.get("since", [None])[0] == tag:
                    self.send_response(304)
                    self.end_headers()
                    return
                return self.send(200, {"etag": tag, **st})
            if len(parts) == 3 and parts[:2] == ["api", "run"]:
                return self.send(200, run_detail(parts[2]))
            if len(parts) >= 5 and parts[:2] == ["api", "run"] and parts[3] == "media":
                data, ctype = run_media(parts[2], "/".join(parts[4:]))
                return self.send(200, data, ctype)
            if len(parts) == 5 and parts[:2] == ["api", "run"]:
                return self.send(200, run_file(parts[2], parts[3], parts[4]), "text/plain; charset=utf-8")
            if len(parts) == 3 and parts[:2] == ["api", "doc"]:
                return self.send(200, doc_text(parts[2], q.get("tag", [None])[0]), "text/plain; charset=utf-8")
            if len(parts) == 3 and parts[:2] == ["api", "at"]:
                return self.send(200, at_tag(parts[2]))
            if len(parts) == 3 and parts[:2] == ["api", "context"]:
                ref = None if parts[2] == "project" else parts[2].replace("~", "/")
                return self.send(200, chat.context_pack(ref), "text/plain; charset=utf-8")
            if parts and parts[0] == "api":
                return self.send(404, {"error": "unknown endpoint"})
            name = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            fp = os.path.realpath(os.path.join(STATIC, name))
            if not fp.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(fp):
                return self.send(404, "not found", "text/plain")
            with open(fp, "rb") as fh:
                return self.send(200, fh.read(), MIME.get(os.path.splitext(fp)[1], "application/octet-stream"))
        except (ApiError, ForgeError) as e:
            return self.send(getattr(e, "code", 400), {"error": str(e)})

    def do_POST(self):
        if not self.host_ok():
            return self.send(403, {"error": "unknown host"})
        u = urlparse(self.path)
        fn = POSTS.get(u.path)
        if not fn:
            return self.send(404, {"error": "unknown endpoint"})
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return self.send(403, {"error": "cross-origin write refused"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            with LOCK:
                result = fn(body) or {}
                _cache["etag"] = None
            return self.send(200, {"ok": True, **result})
        except (ApiError, ForgeError) as e:
            return self.send(getattr(e, "code", 400), {"error": str(e)})
        except Exception as e:  # keep the board alive; show the error in the page
            traceback.print_exc()
            return self.send(500, {"error": f"{e.__class__.__name__}: {e}"})


def make_server(port, demo=False):
    global DEMO, PORT
    DEMO, PORT = demo, port
    L.need_ledger()
    if not demo:
        L.convert_budget_to_usd()  # older ledgers kept budgets in cost-weighted tokens
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(port, demo=False):
    srv = make_server(port, demo)
    print(f"Forge board for {os.path.abspath('.')} → http://127.0.0.1:{port}  (Ctrl+C to stop)", flush=True)
    import atexit
    import signal
    atexit.register(stop_all_tries)  # builds started with Try it end with the board

    def read_sessions():  # planning done in Claude Code sessions in this folder, read from their transcripts
        import time
        while True:
            try:
                with LOCK:
                    usage.import_sessions()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            time.sleep(60)
    threading.Thread(target=read_sessions, daemon=True).start()

    def on_term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_all_tries()
