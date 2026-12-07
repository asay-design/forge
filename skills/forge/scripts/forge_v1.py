#!/usr/bin/env python3
"""Forge ledger tool: IDs, validation, runs, events, flags, status.

Run from the project root (the folder that contains .forge/).
Everything that must be exact goes through here so runs are repeatable
and statistics don't depend on a model counting correctly.
"""
import argparse
import datetime as dt
import fnmatch
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

try:
    import yaml
except ImportError:
    sys.exit("forge: PyYAML is required (pip install pyyaml)")

SCHEMA = "0.1"
F = ".forge"
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE_HOME = os.environ.get("FORGE_HOME", os.path.expanduser("~/.forge"))

MODELS = ("haiku", "sonnet", "opus", "fable")
DEFAULT_MODEL_IDS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5",
                     "opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
STAGES = ("strategy", "prerequisites", "implementing", "validation")
V_STATUS = ("planning", "frozen", "implementing", "validating", "released", "abandoned")
R_STATUS = ("draft", "reviewed", "approved", "building", "passing", "failing", "dropped")
D_STATUS = ("open", "decided", "superseded")
PRIORITY = ("must", "should", "could")
CHECKS = ("test", "manual", "review")
REVIEW_KINDS = ("question", "risk", "suggestion")
V_KINDS = ("unit", "integration", "e2e", "lint", "review")
HAZARD_LEVELS = ("warning", "critical")
ICON = {"idle": "⚪", "active": "🔵", "pass": "🟢", "warn": "🟡", "fail": "🔴"}

KINDS = {  # kind -> (prefix, width, folder or None)
    "version": ("V-", 2, "versions"),
    "req": ("REQ-", 3, "requirements"),
    "dec": ("DEC-", 3, "decisions"),
    "run": ("RUN-", 4, "runs"),
    "flag": ("FLAG-", 4, None),
}


# ---------------------------------------------------------------- helpers
def die(msg, code=1):
    print(f"forge: {msg}", file=sys.stderr)
    sys.exit(code)


def p(*parts):
    return os.path.join(F, *parts)


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_yaml(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def dump_yaml(path, data):
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, sort_keys=False, allow_unicode=True, width=100)


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def append_jsonl(path, obj):
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


def need_ledger():
    if not os.path.isdir(F):
        die("no .forge/ here — run `forge.py init` from the project root")


def config():
    return load_yaml(p("forge.yaml"))


def entities(folder):
    out = {}
    for f in sorted(glob.glob(p(folder, "*.yaml"))):
        if f.endswith(".layout.yaml"):
            continue
        d = load_yaml(f)
        out[d.get("id", os.path.basename(f)[:-5])] = d
    return out


def requirements():
    return entities("requirements")


def criteria_index(reqs):
    return {c["id"]: (rid, c) for rid, r in reqs.items() for c in r.get("acceptance") or []}


def next_id(kind):
    prefix, width, folder = KINDS[kind]
    nums = []
    if kind == "flag":
        nums = [int(e["id"][5:]) for e in read_jsonl(p("flags.jsonl"))]
    else:
        for d in (p(folder), p("trash", folder)):  # deleted items keep their ID: it is never given out again
            for name in os.listdir(d) if os.path.isdir(d) else []:
                m = re.match(re.escape(prefix) + r"(\d+)", name)
                if m:
                    nums.append(int(m.group(1)))
    return f"{prefix}{(max(nums) + 1 if nums else 1):0{width}d}"


def git(*args, cwd="."):
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    except FileNotFoundError:
        return None


def glob_prefix(g):
    return re.split(r"[*?\[]", g, 1)[0]


def globs_overlap(a, b):
    pa, pb = glob_prefix(a), glob_prefix(b)
    if fnmatch.fnmatch(pb, a) or fnmatch.fnmatch(pa, b):
        return True
    return pa.startswith(pb) or pb.startswith(pa)


def any_overlap(xs, ys):
    return sorted({f"{x} ↔ {y}" for x in xs or [] for y in ys or [] if globs_overlap(x, y)})


def profile():
    prof = {}
    g = os.path.join(FORGE_HOME, "profile.yaml")
    if os.path.exists(g):
        prof.update(load_yaml(g))
    if os.path.exists(p("profile.yaml")):
        prof.update(load_yaml(p("profile.yaml")))
    return prof


# ---------------------------------------------------------------- flags
def flag_state(run=None):
    """Latest state of every flag, merged from its events."""
    state = {}
    for e in read_jsonl(p("flags.jsonl")):
        cur = state.setdefault(e["id"], {})
        cur.update({k: v for k, v in e.items() if k not in ("event", "ts")})
        cur["status"] = {"opened": "open", "reopened": "open", "carried": "open"}.get(e["event"], e["event"])
        cur.setdefault("opened_ts", e["ts"])
    if run:
        state = {k: v for k, v in state.items() if v.get("run") == run}
    return state


def open_flags(run=None, agent=None):
    return {k: v for k, v in flag_state(run).items()
            if v["status"] == "open" and (agent is None or v.get("agent") == agent)}


# ---------------------------------------------------------------- check
class Report:
    def __init__(self):
        self.errors, self.warnings, self.passed = [], [], []

    def err(self, m): self.errors.append(m)
    def warn(self, m): self.warnings.append(m)
    def ok(self, m): self.passed.append(m)

    def need(self, cond, m, level="err"):
        (self.ok if cond else getattr(self, level))(m)
        return cond


def check_enum(rep, where, field, value, allowed):
    if value not in allowed:
        rep.err(f"{where}: {field} '{value}' not in {'/'.join(allowed)}")


def check_len(rep, where, field, value, limit):
    if value and len(str(value)) > limit:
        rep.err(f"{where}: {field} longer than {limit} chars")


def check_ledger(rep):
    for f in glob.glob(p("**", "*.yaml"), recursive=True) + glob.glob(p("*.yaml")):
        try:
            load_yaml(f)
        except yaml.YAMLError as e:
            rep.err(f"{f}: invalid YAML ({e.__class__.__name__})")
    for f in glob.glob(p("**", "*.jsonl"), recursive=True) + glob.glob(p("*.jsonl")):
        try:
            read_jsonl(f)
        except json.JSONDecodeError as e:
            rep.err(f"{f}: invalid JSON line ({e})")
    if rep.errors:
        return
    cfg = config()
    for k in ("schema", "project", "current_version", "defaults", "budget", "peer"):
        if k not in cfg:
            rep.err(f"forge.yaml: missing {k}")
    versions, reqs, decs = entities("versions"), requirements(), entities("decisions")
    if cfg.get("current_version") not in versions:
        rep.err(f"forge.yaml: current_version {cfg.get('current_version')} has no file")
    for vid, v in versions.items():
        w = f"{vid}"
        check_enum(rep, w, "status", v.get("status"), V_STATUS)
        check_len(rep, w, "name", v.get("name"), 40)
        check_len(rep, w, "goal", v.get("goal"), 120)
        for r in v.get("requirements") or []:
            if r not in reqs:
                rep.err(f"{w}: lists {r}, which has no file")
            elif reqs[r].get("version") != vid:
                rep.err(f"{w}: lists {r}, but {r}.version is {reqs[r].get('version')}")
        for d in v.get("decisions") or []:
            if d not in decs:
                rep.err(f"{w}: lists {d}, which has no file")
        if v.get("status") not in ("planning", "abandoned"):
            for r in v.get("requirements") or []:
                if r in reqs and reqs[r].get("status") in ("draft", "reviewed"):
                    rep.err(f"{w}: is {v['status']} but {r} is still {reqs[r]['status']}")
    for rid, r in reqs.items():
        w = rid
        for k in ("title", "description", "acceptance", "priority", "status", "version"):
            if k not in r:
                rep.err(f"{w}: missing {k}")
        check_len(rep, w, "title", r.get("title"), 60)
        check_enum(rep, w, "status", r.get("status"), R_STATUS)
        check_enum(rep, w, "priority", r.get("priority"), PRIORITY)
        for c in r.get("acceptance") or []:
            if not str(c.get("id", "")).startswith(rid + "."):
                rep.err(f"{w}: criterion id {c.get('id')} should start with {rid}.")
            check_enum(rep, w, f"{c.get('id')}.check", c.get("check"), CHECKS)
        for i, rv in enumerate(r.get("review") or []):
            check_enum(rep, w, f"review[{i}].kind", rv.get("kind"), REVIEW_KINDS)
        unresolved = [rv for rv in r.get("review") or [] if not rv.get("resolution")]
        if r.get("status") in ("approved", "building", "passing", "failing") and unresolved:
            rep.err(f"{w}: is {r['status']} with {len(unresolved)} unresolved review note(s)")
        for d in r.get("depends_on") or []:
            if d not in reqs:
                rep.err(f"{w}: depends_on {d}, which has no file")
        check_len(rep, w, "group", r.get("group"), 30)
        mh = r.get("model_hint")
        if mh is not None:
            if not isinstance(mh, dict):
                rep.err(f"{w}: model_hint must be {{model, effort?, reason}}")
            else:
                check_enum(rep, w, "model_hint.model", mh.get("model"), MODELS)
                if mh.get("effort") is not None:
                    check_enum(rep, w, "model_hint.effort", mh.get("effort"), EFFORTS)
        for i, hz in enumerate(r.get("hazards") or []):
            check_enum(rep, w, f"hazards[{i}].level", hz.get("level"), HAZARD_LEVELS)
            for o in hz.get("with") or []:
                if o not in reqs:
                    rep.err(f"{w}: hazards[{i}] names {o}, which has no file")
            if not hz.get("summary"):
                rep.err(f"{w}: hazards[{i}] needs a summary")
        open_crit = [hz for hz in r.get("hazards") or [] if hz.get("level") == "critical" and not hz.get("resolution")]
        if r.get("status") in ("approved", "building", "passing", "failing") and open_crit:
            rep.err(f"{w}: is {r['status']} with {len(open_crit)} open critical hazard(s)")
    for did, d in decs.items():
        w = did
        check_enum(rep, w, "status", d.get("status"), D_STATUS)
        check_enum(rep, w, "stage", d.get("stage"), STAGES)
        check_len(rep, w, "title", d.get("title"), 60)
        keys = [o.get("key") for o in d.get("options") or []]
        if d.get("status") == "decided":
            if d.get("chosen") not in keys:
                rep.err(f"{w}: decided, but chosen '{d.get('chosen')}' is not an option key")
            if not d.get("rationale"):
                rep.err(f"{w}: decided without the user's rationale")
        if d.get("recommendation") and not cfg.get("peer", {}).get("recommend"):
            rep.warn(f"{w}: has a recommendation but peer.recommend is false")
    for vid, v in versions.items():
        b = v.get("budget")
        if b is not None and (not isinstance(b, dict) or not isinstance(b.get("max_tokens"), (int, type(None)))):
            rep.err(f"{vid}: budget must be {{max_tokens: <integer>}}")
    for eid, thread in discussions().items():
        if eid not in reqs and eid not in decs:
            rep.warn(f"discussions/{eid}.jsonl: {eid} has no file")
        for i, m in enumerate(thread):
            if m.get("by") not in ("user", "claude") or not m.get("text"):
                rep.err(f"discussions/{eid}.jsonl line {i + 1}: needs by (user|claude) and text")
    if not rep.errors:
        rep.ok(f"ledger: {len(versions)} versions · {len(reqs)} requirements · {len(decs)} decisions")


def check_pipeline(rep, pid):
    path = p("pipelines", pid + ".yaml")
    if not os.path.exists(path):
        rep.err(f"{pid}: no file at {path}")
        return None
    pipe = load_yaml(path)
    reqs, versions = requirements(), entities("versions")
    crit = criteria_index(reqs)
    v = versions.get(pipe.get("version"))
    if not v:
        rep.err(f"{pid}: version {pipe.get('version')} has no file")
        return pipe
    agents = {a["id"]: a for a in pipe.get("agents") or []}
    vals = {x["id"]: x for x in pipe.get("validators") or []}
    writers = {a: ag for a, ag in agents.items() if ag.get("role") == "tests"}
    check_enum(rep, pid, "tests_review", pipe.get("tests_review", "user"), ("user", "auto"))
    for a in agents.values():
        check_enum(rep, a["id"], "model", a.get("model"), MODELS)
        check_enum(rep, a["id"], "effort", a.get("effort"), EFFORTS)
        check_enum(rep, a["id"], "role", a.get("role", "build"), ("build", "tests"))
        check_enum(rep, a["id"], "isolation", a.get("isolation", "worktree"), ("worktree", "shared"))
        check_len(rep, a["id"], "name", a.get("name"), 30)
        check_len(rep, a["id"], "instructions", a.get("instructions"), 1500)
    for w, ag in writers.items():
        if not ag.get("owns"):
            rep.err(f"{w}: a test writer needs the test files it may write (owns), so they can be locked")
    for x in vals.values():
        check_enum(rep, x["id"], "model", x.get("model"), MODELS)
        check_enum(rep, x["id"], "effort", x.get("effort"), EFFORTS)
        check_enum(rep, x["id"], "kind", x.get("kind"), V_KINDS)
        check_len(rep, x["id"], "instructions", x.get("instructions"), 1500)
        if x.get("kind") != "review" and not x.get("command"):
            rep.err(f"{x['id']}: kind {x.get('kind')} needs a command")
        for w in x.get("tests_by") or []:
            if w not in writers:
                rep.err(f"{x['id']}: runs tests by {w}, which is not a test writer")
        if x.get("kind") == "review" and x.get("tests_by"):
            rep.err(f"{x['id']}: a review checker reads the diff; it has no tests to take from a test writer")
        for a in x.get("feeds") or []:
            if a in writers:
                rep.err(f"{x['id']}: checks {a}, a test writer. Checkers judge builders; tests change only when you reopen them")
        for c in x.get("checks") or []:
            if c not in crit:
                rep.err(f"{x['id']}: checks {c}, which is not a criterion")
        feeds = x.get("feeds") or []
        for a in feeds:
            if a not in agents:
                rep.err(f"{x['id']}: feeds {a}, which is not an agent")
        if len(feeds) != 1:
            rep.err(f"{x['id']}: must feed exactly one agent in v0.1 (feeds {len(feeds)})")

    active = [r for r in v.get("requirements") or [] if reqs.get(r, {}).get("status") != "dropped"]
    built = {r for a in agents.values() if a.get("role", "build") == "build" for r in a.get("requirements") or []}
    missing = [r for r in active if r not in built]
    rep.need(not missing, "every requirement of the version is assigned to a builder"
             + (f" (missing {', '.join(missing)})" if missing else ""))
    covered = {c for x in vals.values() for c in x.get("checks") or []}
    test_crit = [c["id"] for r in active for c in reqs[r].get("acceptance") or [] if c.get("check") == "test"]
    uncovered = [c for c in test_crit if c not in covered]
    rep.need(not uncovered, "every test criterion is covered by a validator"
             + (f" (missing {', '.join(uncovered)})" if uncovered else ""))

    ids = list(agents)
    clash = False
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            A, B = agents[a], agents[b]
            ov = any_overlap(A.get("owns"), B.get("owns"))
            if not ov:
                continue
            clash = True
            if "shared" in (A.get("isolation", "worktree"), B.get("isolation", "worktree")):
                rep.err(f"{a} and {b} own overlapping files in a shared checkout: {'; '.join(ov)}")
            else:
                rep.warn(f"{a} and {b} own overlapping files (worktrees will need a merge): {'; '.join(ov)}")
    if not clash:
        rep.ok("no two agents own the same files")

    tests_globs = [g for x in vals.values() for g in locked_globs(pipe, x)]
    tests_globs += [g for ag in writers.values() for g in ag.get("owns") or []]
    leaks = [f"{a['id']}: {o}" for a in agents.values() if a.get("role", "build") == "build"
             for o in any_overlap(a.get("owns"), tests_globs)]
    rep.need(not leaks, "builders can't edit the tests that judge them"
             + (f" ({'; '.join(leaks)})" if leaks else ""))
    if not tests_globs:
        rep.warn("no checker lists test files and no test writer is wired, so test protection can't be checked")
    unused = [w for w in writers if not any(w in (x.get("tests_by") or []) for x in vals.values())]
    rep.need(not unused, "every test writer's tests are run by a checker"
             + (f" ({', '.join(unused)} is not wired to one)" if unused else ""), level="warn")
    crit_tests = {c for r in active for c in [a["id"] for a in reqs[r].get("acceptance") or [] if a.get("check") == "test"]}
    unwritten = [x["id"] for x in vals.values() if x.get("kind") != "review" and not x.get("tests_by")
                 and set(x.get("checks") or []) & crit_tests]
    rep.need(not unwritten, "every checker runs tests from a test writer"
             + (f" ({', '.join(unwritten)}: tests nobody in this pipeline writes; they must already exist, "
                "reviewed by you)" if unwritten else ""), level="warn")

    free = [a for a, ag in agents.items() if ag.get("role", "build") == "build" and not ag.get("owns")]
    rep.need(not free, "every builder has a list of files it may change"
             + (f" ({', '.join(free)} may change any file)" if free else ""), level="warn")
    builder_of = {r: a for a, ag in agents.items() if ag.get("role", "build") == "build"
                  for r in ag.get("requirements") or []}
    mism = []
    for r, a in sorted(builder_of.items()):
        mh = reqs.get(r, {}).get("model_hint") or {}
        if mh.get("model") and mh["model"] != agents[a].get("model"):
            stronger = MODELS.index(agents[a].get("model", "sonnet")) > MODELS.index(mh["model"]) if agents[a].get("model") in MODELS else False
            mism.append(f"{r} suggests {mh['model']}, {a} uses {agents[a].get('model')}"
                        + (" (costs more)" if stronger else " (may struggle)")
                        + (f": {mh['reason']}" if mh.get("reason") else ""))
    rep.need(not mism, "every agent uses the model its requirements suggest"
             + (f" ({'; '.join(mism)})" if mism else ""), level="warn")
    hz = hazard_map(pipe.get("version"))
    split = []
    for d in hz["detected"]:
        a, b = d["reqs"]
        if builder_of.get(a) and builder_of.get(b) and builder_of[a] != builder_of[b]:
            split.append(f"{a} ({builder_of[a]}) and {b} ({builder_of[b]}) touch {', '.join(d['files'])}"
                         + ("" if d["ordered"] else ", with no order between them"))
    rep.need(not split, "requirements that touch the same files are built by the same agent"
             + (f" ({'; '.join(split)})" if split else ""), level="warn")
    crit_open = [f"{h['req']}: {h['summary']}" for h in hz["recorded"] if h["level"] == "critical" and not h.get("resolution")]
    rep.need(not crit_open, "no open critical hazards" + (f" ({'; '.join(crit_open)})" if crit_open else ""))
    fed = {a for x in vals.values() for a in x.get("feeds") or []}
    lonely = [a for a, ag in agents.items() if a not in fed and ag.get("role", "build") == "build"]
    rep.need(not lonely, "every builder is fed by a validator"
             + (f" (none for {', '.join(lonely)})" if lonely else ""), level="warn")
    return pipe


def print_report(rep, title):
    print(f"{title}: {ICON['pass']} {len(rep.passed)} passed · {ICON['warn']} {len(rep.warnings)} "
          f"warning(s) · {ICON['fail']} {len(rep.errors)} error(s)")
    for m in rep.errors:
        print(f"  {ICON['fail']} {m}")
    for m in rep.warnings:
        print(f"  {ICON['warn']} {m}")
    for m in rep.passed:
        print(f"  {ICON['pass']} {m}")


def cmd_check(a):
    need_ledger()
    rep = Report()
    check_ledger(rep)
    if a.pipeline and not rep.errors:
        check_pipeline(rep, a.pipeline)
    print_report(rep, f"check {a.pipeline or 'ledger'}")
    sys.exit(1 if rep.errors else 0)


# ---------------------------------------------------------------- init / ids
def cmd_init(a):
    if os.path.exists(p("forge.yaml")):
        die(".forge/forge.yaml already exists")
    for d in ("versions", "requirements", "decisions", "pipelines", "runs"):
        os.makedirs(p(d), exist_ok=True)
    dump_yaml(p("forge.yaml"), {
        "schema": SCHEMA, "project": a.name or os.path.basename(os.getcwd()),
        "current_version": "V-01",
        "defaults": {"agent": {"model": "sonnet", "effort": "medium"},
                     "validator": {"model": "haiku", "effort": "low"},
                     "orchestrator": {"model": "sonnet", "effort": "low"}},
        "budget": {"max_loops": 3, "max_tokens": 400000},
        "peer": {"recommend": False},
        "models": DEFAULT_MODEL_IDS,
    })
    today = dt.date.today().isoformat()
    dump_yaml(p("versions", "V-01.yaml"), {
        "id": "V-01", "name": "", "goal": "", "status": "planning", "requirements": [],
        "decisions": [], "pipeline": None, "out_of_scope": [],
        "dates": {"created": today, "frozen": None, "released": None}})
    open(p("flags.jsonl"), "a").close()
    print(f"created {F}/ with forge.yaml and V-01 (planning)")


def cmd_next_id(a):
    need_ledger()
    print(next_id(a.kind))


# ---------------------------------------------------------------- status
def stage_of(v, decs):
    s = v.get("status")
    if s == "planning":
        open_strat = [d for d in decs.values() if d.get("stage") == "strategy" and d.get("status") == "open"]
        if not profile() or not v.get("goal") or open_strat:
            return 0, "strategy"
        return 1, "prerequisites"
    if s == "frozen":
        return 2, "pipeline"
    if s in ("implementing", "validating"):
        return 3, "run"
    return None, s


def latest_run():
    runs = sorted(glob.glob(p("runs", "RUN-*")))
    return os.path.basename(runs[-1]) if runs else None


def human_dur(s):
    s = int(s or 0)
    return f"{s // 60}m{s % 60:02d}s"


def human_tok(t):
    return "–" if t is None else (f"{t / 1000:.0f}k" if t >= 1000 else str(t))


# ---------------------------------------------------------------- hazards
HUB_FILES = ("package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "pyproject.toml",
             "requirements.txt", "Cargo.toml", "go.mod", "*.lock", "**/index.*", "**/routes.*", "**/config.*")


def _reach(reqs, start):
    seen, stack = set(), list(reqs.get(start, {}).get("depends_on") or [])
    while stack:
        x = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        stack.extend(reqs.get(x, {}).get("depends_on") or [])
    return seen


def hazard_map(vid):
    """Mechanical hazards for one version's requirements, plus what Claude recorded.

    detected: pairs whose `touches` overlap. Critical when nothing orders them
    (parallel agents would edit the same files), warning when depends_on does.
    """
    reqs = requirements()
    v = entities("versions").get(vid, {})
    active = [r for r in v.get("requirements") or [] if r in reqs and reqs[r].get("status") != "dropped"]
    reach = {r: _reach(reqs, r) for r in active}
    detected, deps = [], []
    for i, a in enumerate(active):
        for b in active[i + 1:]:
            ov = any_overlap(reqs[a].get("touches"), reqs[b].get("touches"))
            if not ov:
                continue
            ordered = b in reach[a] or a in reach[b]
            hub = any(fnmatch.fnmatch(x.split(" ↔ ")[0], h) or x.split(" ↔ ")[0].endswith(h)
                      for x in ov for h in HUB_FILES)
            detected.append({"reqs": [a, b], "files": sorted({x.split(" ↔ ")[0] for x in ov}),
                             "ordered": ordered, "hub": hub,
                             "level": "warning" if ordered else "critical"})
    for r in active:
        for d in reqs[r].get("depends_on") or []:
            if d not in reqs:
                deps.append({"req": r, "level": "critical", "summary": f"depends on {d}, which doesn't exist"})
            elif reqs[d].get("status") == "dropped":
                deps.append({"req": r, "level": "critical", "summary": f"depends on {d}, which was dropped"})
            elif reqs[d].get("version") != vid:
                dv = entities("versions").get(reqs[d].get("version"), {})
                if dv.get("status") != "released":
                    deps.append({"req": r, "level": "warning",
                                 "summary": f"depends on {d} in {reqs[d].get('version')}, not released yet"})
        if r in reach[r]:
            deps.append({"req": r, "level": "critical", "summary": "is part of a depends_on cycle"})
    missing = [r for r in active if not reqs[r].get("touches")]
    recorded = []
    for r in active:
        for i, hz in enumerate(reqs[r].get("hazards") or []):
            recorded.append({"req": r, "index": i, **hz})
    # a detected pair counts as analyzed once Claude recorded a hazard naming both
    pairs = {frozenset([h["req"], o]) for h in recorded for o in h.get("with") or []}
    for d in detected:
        d["analyzed"] = frozenset(d["reqs"]) in pairs
    # clusters: requirements linked by shared files, i.e. candidates for one agent
    parent = {r: r for r in active}

    def find(x):
        while parent[x] != x:
            x = parent[x]
        return x
    for d in detected:
        parent[find(d["reqs"][0])] = find(d["reqs"][1])
    groups = {}
    for r in active:
        groups.setdefault(find(r), []).append(r)
    clusters = [sorted(g) for g in groups.values() if len(g) > 1]
    files = {}
    for r in active:
        for g in reqs[r].get("touches") or []:
            files.setdefault(g, []).append(r)
    open_rec = [h for h in recorded if not h.get("resolution")]
    return {"version": vid, "detected": detected, "dependencies": deps, "missing_touches": missing,
            "recorded": recorded, "clusters": clusters, "files": files,
            "open_critical": sum(1 for h in open_rec if h.get("level") == "critical")
            + sum(1 for d in detected if d["level"] == "critical" and not d["analyzed"])
            + sum(1 for d in deps if d["level"] == "critical"),
            "open_warning": sum(1 for h in open_rec if h.get("level") == "warning"),
            "unanalyzed": sum(1 for d in detected if not d["analyzed"])}


def cmd_hazards(a):
    need_ledger()
    vid = a.version or config().get("current_version")
    hz = hazard_map(vid)
    if a.json:
        print(json.dumps(hz, indent=1, default=str))
        return
    print(f"**Hazards in {vid}** · {hz['open_critical']} critical open · {hz['open_warning']} warning(s) open"
          f" · {hz['unanalyzed']} detected overlap(s) not analyzed yet")
    if hz["detected"]:
        print("\n| Requirements | Shared files | Order | Level | Analyzed |\n|---|---|---|---|---|")
        for d in hz["detected"]:
            print(f"| {' + '.join(d['reqs'])} | {', '.join(d['files'])}{' (hub)' if d['hub'] else ''} | "
                  f"{'depends_on' if d['ordered'] else 'none'} | {ICON['fail'] if d['level'] == 'critical' else ICON['warn']} "
                  f"{d['level']} | {'yes' if d['analyzed'] else 'no'} |")
    for d in hz["dependencies"]:
        print(f"- {ICON['fail'] if d['level'] == 'critical' else ICON['warn']} {d['req']} {d['summary']}")
    if hz["missing_touches"]:
        print(f"- {ICON['warn']} no expected files (touches), so overlaps can't be checked: {', '.join(hz['missing_touches'])}")
    if hz["clusters"]:
        print("- Share files, candidates for one agent: " + " · ".join("{" + ", ".join(c) + "}" for c in hz["clusters"]))
    if hz["recorded"]:
        print("\nRecorded:")
        for h in hz["recorded"]:
            st = f"resolved: {h['resolution']}" if h.get("resolution") else "open"
            print(f"- {h['req']}[{h['index']}] {h['level']}: {h['summary']} → fix: {h.get('fix', '–')} ({st})")

# ---------------------------------------------------------------- discussions
DISCUSSABLE = ("REQ-", "DEC-")


def discussion(eid):
    return read_jsonl(p("discussions", eid + ".jsonl"))


def discussions():
    out = {}
    for f in sorted(glob.glob(p("discussions", "*.jsonl"))):
        out[os.path.basename(f)[:-6]] = read_jsonl(f)
    return out


def waiting_for_claude(threads=None):
    """Threads whose last message is the user's: Claude owes an answer."""
    threads = discussions() if threads is None else threads
    return sorted(k for k, t in threads.items() if t and t[-1].get("by") == "user" and t[-1].get("kind") != "settled")


def entity_version(eid):
    if eid.startswith("REQ-"):
        return requirements().get(eid, {}).get("version")
    for vid, v in entities("versions").items():
        if eid in (v.get("decisions") or []):
            return vid
    return None


def add_message(eid, by, text, kind="message", model=None, tokens=None):
    if not eid.startswith(DISCUSSABLE):
        die("only requirements (REQ-…) and decisions (DEC-…) have discussions")
    known = requirements() if eid.startswith("REQ-") else entities("decisions")
    if eid not in known:
        die(f"{eid} not found")
    text = (text or "").strip()
    if not text:
        die("the message is empty")
    if by not in ("user", "claude"):
        die("by must be user or claude")
    msg = {"ts": now(), "by": by, "kind": kind, "text": text}
    if model:
        msg["model"] = model
    if tokens:
        msg["tokens"] = int(tokens)
    os.makedirs(p("discussions"), exist_ok=True)
    append_jsonl(p("discussions", eid + ".jsonl"), msg)
    return msg


def cmd_discuss(a):
    need_ledger()
    if not a.id:
        waiting = waiting_for_claude()
        print("Waiting for Claude: " + (", ".join(waiting) if waiting else "none"))
        return
    if a.text is not None:
        text = sys.stdin.read() if a.text == "-" else a.text
        add_message(a.id, a.by, text, "settled" if a.settle else "message", a.model, a.tokens)
        print(f"{a.id}: message from {a.by} recorded")
        return
    thread = discussion(a.id)
    if not thread:
        print(f"{a.id}: no discussion yet")
    for m in thread:
        who = "You" if m["by"] == "user" else "Claude"
        tag = " (settled)" if m.get("kind") == "settled" else ""
        print(f"--- {who}{tag} · {m['ts']}")
        print(m["text"])


def token_usage(vid):
    """Tokens spent on a version: each run, plus discussion replies on its requirements and decisions."""
    runs = []
    for rdir in sorted(glob.glob(p("runs", "RUN-*"))):
        ry = os.path.join(rdir, "run.yaml")
        if not os.path.exists(ry):
            continue
        r = load_yaml(ry)
        if r.get("version") != vid:
            continue
        total = (r.get("tokens") or {}).get("total")
        if total is None:  # still running: count what the agents reported so far
            total = tokens_used(events(r["id"]))
        runs.append({"id": r["id"], "result": r.get("result"), "started": r.get("started"),
                     "tokens": total, "by_model": (r.get("tokens") or {}).get("by_model") or {}})
    disc = 0
    replies = 0
    for eid, t in discussions().items():
        if entity_version(eid) == vid:
            for m in t:
                if m.get("tokens"):
                    disc += m["tokens"]
                    replies += 1
    v = entities("versions").get(vid, {})
    budget = (v.get("budget") or {}).get("max_tokens")
    total = sum(r["tokens"] or 0 for r in runs) + disc
    return {"runs": runs, "discussion_tokens": disc, "discussion_replies": replies,
            "total": total, "budget": budget}


def status_info(vid=None):
    """Everything the status card and the board's overview need, for one version."""
    cfg = config()
    versions, reqs, decs = entities("versions"), requirements(), entities("decisions")
    vid = vid or cfg.get("current_version")
    v = versions.get(vid, {})
    n, stage = stage_of(v, decs)
    vreqs = [reqs[r] for r in v.get("requirements") or [] if r in reqs]
    count = {"pass": 0, "fail": 0, "active": 0, "idle": 0}
    for r in vreqs:
        st = r.get("status")
        count["pass" if st == "passing" else "fail" if st == "failing"
              else "active" if st in ("building", "approved") else "idle"] += 1
    linked = {d for x in versions.values() for d in x.get("decisions") or []}
    open_decs = [d for d, x in decs.items() if x.get("status") == "open"
                 and (d in (v.get("decisions") or []) or d not in linked)]
    unresolved = [rid for rid, r in reqs.items() if r.get("version") == vid
                  and any(not rv.get("resolution") for rv in r.get("review") or [])]
    vcrit = {c["id"] for r in vreqs for c in r.get("acceptance") or []}
    run_meta, vruns = None, set()
    for rdir in sorted(glob.glob(p("runs", "RUN-*")), reverse=True):
        ry = os.path.join(rdir, "run.yaml")
        if os.path.exists(ry) and load_yaml(ry).get("version") == vid:
            vruns.add(os.path.basename(rdir))
            run_meta = run_meta or load_yaml(ry)
    flags = {k: x for k, x in open_flags().items() if x.get("criterion") in vcrit or x.get("run") in vruns}
    disputes = [k for k, x in flags.items() if x.get("severity") == "dispute"]

    vwaiting = [k for k in waiting_for_claude() if entity_version(k) == vid]
    hazards = hazard_map(vid) if vid in versions else {"open_critical": 0, "open_warning": 0, "unanalyzed": 0}
    usage = token_usage(vid)
    nxt = "nothing waiting on you"
    if n == 0 and not profile():
        nxt = "answer the profile interview"
    elif open_decs:
        nxt = f"choose an option for {', '.join(open_decs)}"
    elif unresolved:
        nxt = f"resolve review notes on {', '.join(unresolved)}"
    elif n == 1 and hazards["unanalyzed"]:
        nxt = f"ask Claude to analyze {hazards['unanalyzed']} file overlap(s) between requirements"
    elif n == 1 and hazards["open_critical"]:
        nxt = f"resolve {hazards['open_critical']} critical hazard(s) before freezing {vid}"
    elif n == 1:
        nxt = "write, review and approve requirements, then freeze " + vid
    elif n == 2:
        nxt = "design the pipeline and run pre-flight checks"
    elif disputes:
        nxt = (f"rule on {len(disputes)} test dispute(s) ({', '.join(disputes)}): "
               "is the test right, or should the tests be reopened?")
    elif run_meta and run_meta.get("result") == "running":
        nxt = f"{run_meta['id']} is running"
    elif flags:
        nxt = f"decide what to do with {len(flags)} open flag(s)"
    elif v.get("status") == "validating" and run_meta and run_meta.get("result") == "pass":
        nxt = f"review the work on the agent branches, then release {vid}"
    elif v.get("status") == "released":
        nxt = f"{vid} is released; plan the next version"
    return {"project": cfg.get("project"), "version": vid, "version_name": v.get("name"),
            "version_status": v.get("status"), "stage": n, "stage_name": stage, "req_count": count,
            "req_total": len(vreqs), "decided": sum(1 for x in decs.values() if x.get("status") == "decided"),
            "open_decisions": open_decs, "unresolved_reviews": unresolved,
            "open_flags": [{"id": k, **x} for k, x in flags.items()], "disputes": disputes,
            "last_run": run_meta, "next": nxt,
            "waiting_discussions": vwaiting, "usage": usage,
            "hazards": {k: hazards[k] for k in ("open_critical", "open_warning", "unanalyzed")}}


def cmd_status(a):
    need_ledger()
    s = status_info()
    c = s["req_count"]
    print(f"**FORGE** · {s['project']} · {s['version']} {s['version_name'] or '(unnamed)'} ({s['version_status']})")
    print("```")
    print(f"Stage  {s['stage'] if s['stage'] is not None else '-'} · {s['stage_name']}")
    print(f"REQ    {ICON['pass']} {c['pass']}  {ICON['fail']} {c['fail']}  "
          f"{ICON['active']} {c['active']}  {ICON['idle']} {c['idle']}   (of {s['req_total']})")
    print(f"DEC    {s['decided']} decided · {len(s['open_decisions'])} open")
    fl = ", ".join(f"{x['id']} {x.get('criterion')}" for x in s["open_flags"][:3])
    print(f"FLAGS  {ICON['fail'] if s['open_flags'] else ICON['pass']} {len(s['open_flags'])} open"
          + (f"  ({fl})" if fl else ""))
    r = s["last_run"]
    if r:
        res = r.get("result")
        icon = ICON["pass"] if res == "pass" else ICON["active"] if res == "running" else ICON["fail"]
        tok = (r.get("tokens") or {}).get("total")
        print(f"RUN    {r['id']} {icon} {res} · {human_dur(r.get('duration_s'))} · {human_tok(tok)} tok")
    hz = s["hazards"]
    if s["version_status"] in ("planning", "frozen") and (hz["open_critical"] or hz["open_warning"] or hz["unanalyzed"]):
        print(f"HAZARD {ICON['fail'] if hz['open_critical'] else ICON['warn']} {hz['open_critical']} critical · "
              f"{hz['open_warning']} warning · {hz['unanalyzed']} not analyzed   (forge.py hazards)")
    u = s["usage"]
    if u["total"] or u["budget"]:
        cap = f" of {human_tok(u['budget'])} budget ({100 * u['total'] // u['budget']}%)" if u["budget"] else ""
        print(f"TOKENS {human_tok(u['total'])}{cap} · {len(u['runs'])} run(s)"
              + (f" + {human_tok(u['discussion_tokens'])} discussing" if u["discussion_tokens"] else ""))
    print("```")
    waiting = waiting_for_claude()  # every version: the user may be discussing the next one
    if waiting:
        print(f"**Waiting for your answer, Claude:** {', '.join(waiting)} "
              "(read with `forge.py discuss ID`)")
    print(f"**Next:** {s['next']}")


# ---------------------------------------------------------------- runs
def run_dir(run):
    d = p("runs", run)
    if not os.path.isdir(d):
        die(f"no run {run}")
    return d


def events(run):
    return read_jsonl(os.path.join(run_dir(run), "events.jsonl"))


def emit(run, kind, **kw):
    e = {"ts": now(), "kind": kind, **{k: v for k, v in kw.items() if v is not None}}
    append_jsonl(os.path.join(run_dir(run), "events.jsonl"), e)
    return e


def snapshot(run):
    return load_yaml(os.path.join(run_dir(run), "pipeline.snapshot.yaml"))


def block(pipe, bid):
    for b in (pipe.get("agents") or []) + (pipe.get("validators") or []):
        if b["id"] == bid:
            return b
    die(f"{bid} is not in this pipeline")


def max_loops(pipe, agent):
    return agent.get("max_loops") or (pipe.get("budget") or {}).get("max_loops") \
        or config().get("budget", {}).get("max_loops", 3)


def worktree_of(run, agent_id):
    meta = load_yaml(os.path.join(run_dir(run), "run.yaml"))
    return os.path.abspath((meta.get("worktrees") or {}).get(agent_id, "."))


# ---------------------------------------------------------------- locked tests (the "contract")
# A test writer turns criteria into tests before anything is built. `tests lock` hashes them and copies
# them into every builder they judge. Each checker result first verifies the hashes in the builder's
# worktree: a changed, deleted or added test file voids the result and opens a flag. Only the user can
# change locked tests (`tests reopen`, with a reason that goes to the writer), so the goal posts move
# only in the open.
SKIP_DIRS = {".git", ".forge", ".forge-worktrees", "node_modules", "__pycache__", ".venv", "venv"}


def glob_re(g):
    g = g.rstrip("/") + "/**" if g.endswith("/") else g
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            out += "(?:.*/)?"; i += 3
        elif g.startswith("**", i):
            out += ".*"; i += 2
        elif g[i] == "*":
            out += "[^/]*"; i += 1
        elif g[i] == "?":
            out += "[^/]"; i += 1
        else:
            out += re.escape(g[i]); i += 1
    return re.compile(out + r"\Z")


def files_matching(root, globs):
    pats = [glob_re(g) for g in globs or []]
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(d, name), root).replace(os.sep, "/")
            if any(pt.match(rel) for pt in pats):
                out.append(rel)
    return out


def sha_file(path):
    with open(path, "rb") as fh:
        return "sha256:" + hashlib.sha256(fh.read()).hexdigest()


def locked_globs(pipe, x):
    """Test files a checker relies on: its own `tests` plus whatever its test writers own."""
    ags = {a["id"]: a for a in pipe.get("agents") or []}
    return list(dict.fromkeys((x.get("tests") or []) + [g for w in x.get("tests_by") or [] for g in ags.get(w, {}).get("owns") or []]))


def contract_path(run):
    return os.path.join(run_dir(run), "tests.lock.json")


def load_contract(run):
    f = contract_path(run)
    return json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}


def save_contract(run, c):
    with open(contract_path(run), "w", encoding="utf-8") as fh:
        json.dump(c, fh, indent=1, ensure_ascii=False)


def writer_criteria(pipe, wid, reqs):
    """The test criteria a writer turns into tests: everything its checkers check (or, unwired, its requirements')."""
    crit = criteria_index(reqs)
    users = [x for x in pipe.get("validators") or [] if wid in (x.get("tests_by") or [])]
    ids = [c for x in users for c in x.get("checks") or [] if c in crit and crit[c][1].get("check", "test") == "test"]
    if not ids:
        w = block(pipe, wid)
        ids = [c["id"] for r in w.get("requirements") or [] if r in reqs
               for c in reqs[r].get("acceptance") or [] if c.get("check") == "test"]
    return list(dict.fromkeys(ids)), users


def lock_tests(run, wid):
    pipe = snapshot(run)
    w = block(pipe, wid)
    if w.get("role") != "tests":
        die(f"{wid} is not a test writer")
    wroot = worktree_of(run, wid)
    if wroot != os.path.abspath(".") and git("status", "--porcelain", cwd=wroot):
        git("add", "-A", cwd=wroot)
        git("commit", "-qm", f"forge: tests written by {wid}", cwd=wroot)
    files = files_matching(wroot, w.get("owns"))
    if not files:
        die(f"{wid} wrote no files matching {', '.join(w.get('owns') or [])}; nothing to lock")
    c = load_contract(run)
    prev = c.get(wid) or {}
    n = (prev.get("version") or 0) + 1
    entry = {"version": n, "locked": now(), "globs": w.get("owns"), "commit": git("rev-parse", "HEAD", cwd=wroot),
             "files": {f: sha_file(os.path.join(wroot, f)) for f in files},
             "history": (prev.get("history") or []) + [{"version": n, "locked": now(), "files": len(files),
                                                         "reason": (prev.get("reopen") or {}).get("reason")}],
             "upheld": prev.get("upheld") or [], "copies": {}}
    # every builder a checker of these tests judges gets exactly these files, committed in its worktree
    for x in pipe.get("validators") or []:
        if wid not in (x.get("tests_by") or []):
            continue
        for b in x.get("feeds") or []:
            broot = worktree_of(run, b)
            if broot == wroot:
                continue
            for stale in set(files_matching(broot, w.get("owns"))) - set(files):
                os.remove(os.path.join(broot, stale))
            for f in files:
                dst = os.path.join(broot, f)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(wroot, f), dst)
            if broot != os.path.abspath(".") and git("status", "--porcelain", cwd=broot):
                git("add", "-A", "--", *[g for g in w.get("owns") or []], cwd=broot)
                git("commit", "-qm", f"forge: locked tests v{n} from {wid}", cwd=broot)
            entry["copies"][b] = git("rev-parse", "HEAD", cwd=broot) if broot != os.path.abspath(".") else None
    c[wid] = entry
    save_contract(run, c)
    emit(run, "tests_locked", agent=wid, version=n, files=len(files))
    return entry


def contract_breaks(run, pipe, x, agent):
    """Locked test files that differ in the agent's worktree, as 'changed|deleted|added path'."""
    c = load_contract(run)
    root = worktree_of(run, agent)
    out = []
    for wid in x.get("tests_by") or []:
        e = c.get(wid)
        if not e:
            die(f"{wid}'s tests aren't locked yet: run `forge.py tests lock {run} {wid}` before {x['id']}")
        now_files = set(files_matching(root, e["globs"]))
        for f, h in e["files"].items():
            if f not in now_files:
                out.append(f"deleted {f}")
            elif sha_file(os.path.join(root, f)) != h:
                out.append(f"changed {f}")
        out += [f"added {f}" for f in sorted(now_files - set(e["files"]))]
    return out


def cmd_tests(a):
    need_ledger()
    run = a.run
    pipe = snapshot(run)
    if a.action == "lock":
        if not a.agent:
            die("which test writer? forge.py tests lock RUN AG-N")
        e = lock_tests(run, a.agent)
        print(f"{a.agent}: tests locked · v{e['version']} · {len(e['files'])} file(s)")
        for f in e["files"]:
            print(f"  {f}")
        if e["copies"]:
            print("Copied to: " + ", ".join(e["copies"]))
        return
    if a.action == "reopen":
        if not a.agent or not a.reason:
            die("forge.py tests reopen RUN AG-N --reason \"the user's words\" [--flags FLAG-…]")
        reopen_tests(run, a.agent, a.reason, a.flags)
        print(f"{a.agent}: tests reopened. Render its prompt (forge.py prompt {run} {a.agent}), run it, then lock again.")
        return
    if a.action == "uphold":
        if not a.flags:
            die("forge.py tests uphold RUN --flags FLAG-… [--reason …]")
        for fid in a.flags:
            uphold_dispute(run, fid, a.reason)
        print(f"Upheld: {', '.join(a.flags)}. The builder must now satisfy those tests.")
        return
    c = load_contract(run)
    writers = [x for x in pipe.get("agents") or [] if x.get("role") == "tests"]
    if not writers:
        print("No test writers in this pipeline.")
    for w in writers:
        e = c.get(w["id"])
        state = "reopened: " + e["reopen"]["reason"] if e and e.get("reopen") else \
            f"locked v{e['version']} · {len(e['files'])} file(s)" if e else "not locked yet"
        print(f"{w['id']} {w.get('name', '')}: {state}")
    disputes = {k: v for k, v in open_flags(run).items() if v.get("severity") == "dispute"}
    for k, v in disputes.items():
        print(f"  {ICON['warn']} {k} dispute on {v.get('criterion')}: {v.get('summary')}")


def reopen_tests(run, wid, reason, flags=None):
    c = load_contract(run)
    e = c.setdefault(wid, {"version": 0, "history": [], "files": {}, "upheld": []})
    e["reopen"] = {"ts": now(), "reason": reason, "flags": flags or []}
    save_contract(run, c)
    for fid in flags or []:
        append_jsonl(p("flags.jsonl"), {"id": fid, "event": "resolved", "run": run, "note": "tests reopened: " + reason, "ts": now()})
        emit(run, "flag_resolved", flag=fid)
    emit(run, "tests_reopened", agent=wid, reason=reason)


def uphold_dispute(run, fid, reason=None):
    st = flag_state().get(fid)
    if not st or st.get("severity") != "dispute":
        die(f"{fid} is not a test dispute")
    c = load_contract(run)
    e = c.get(st.get("agent")) or next(iter(c.values()), None)
    if e is None:
        die(f"{run} has no locked tests")
    e.setdefault("upheld", []).append({"criterion": st.get("criterion"), "reason": reason, "flag": fid})
    save_contract(run, c)
    append_jsonl(p("flags.jsonl"), {"id": fid, "event": "resolved", "run": run, "note": "upheld: the test stands"
                                    + (f" ({reason})" if reason else ""), "ts": now()})
    emit(run, "dispute_upheld", flag=fid, criterion=st.get("criterion"))


def cmd_run_start(a):
    need_ledger()
    rep = Report()
    check_ledger(rep)
    if not rep.errors:
        check_pipeline(rep, a.pipeline)
    if rep.errors:
        print_report(rep, f"check {a.pipeline}")
        die("pre-flight failed; fix the errors before starting a run")
    src = p("pipelines", a.pipeline + ".yaml")
    pipe = load_yaml(src)
    run = next_id("run")
    d = p("runs", run)
    os.makedirs(os.path.join(d, "logs"))
    os.makedirs(os.path.join(d, "prompts"))
    os.makedirs(os.path.join(d, "results"))
    shutil.copy(src, os.path.join(d, "pipeline.snapshot.yaml"))
    with open(src, "rb") as fh:
        h = "sha256:" + hashlib.sha256(fh.read()).hexdigest()
    base = git("rev-parse", "HEAD")
    worktrees = {}
    for ag in pipe.get("agents") or []:
        if ag.get("isolation", "worktree") == "shared" or not base or a.no_worktrees:
            worktrees[ag["id"]] = "."
            continue
        path = os.path.join(".forge-worktrees", run, ag["id"])
        branch = f"forge/{run}/{ag['id']}"
        if git("worktree", "add", "-b", branch, path, "HEAD") is None:
            die(f"could not create worktree {path}")
        worktrees[ag["id"]] = path
    used = {b.get("model") for b in (pipe.get("agents") or []) + (pipe.get("validators") or [])}
    ids = {**DEFAULT_MODEL_IDS, **(config().get("models") or {})}
    dump_yaml(os.path.join(d, "run.yaml"), {
        "id": run, "version": pipe.get("version"), "pipeline": a.pipeline, "pipeline_hash": h,
        "commits": {"base": base, "end": None}, "models": {m: ids.get(m) for m in sorted(used)},
        "started": now(), "ended": None, "result": "running", "worktrees": worktrees})
    vf = p("versions", pipe["version"] + ".yaml")
    _set_field(vf, "status", "implementing")
    for ag in pipe.get("agents") or []:
        for r in ag.get("requirements") or []:
            _set_field(p("requirements", r + ".yaml"), "status", "building")
    emit(run, "run_started", pipeline=a.pipeline)
    if not os.path.exists(".gitignore") or ".forge-worktrees" not in open(".gitignore").read():
        print("note: add `.forge-worktrees/` to .gitignore")
    print(run)


def _set_field(path, field, value):
    """Change one top-level scalar without reformatting the rest of the file."""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    new, n = re.subn(rf"(?m)^{field}:.*$", f"{field}: {value}", text, count=1)
    if n == 0:
        new = text.rstrip("\n") + f"\n{field}: {value}\n"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)


def render(template, values):
    with open(os.path.join(SKILL_DIR, "assets", template), encoding="utf-8") as fh:
        text = fh.read()
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", str(v))
    text = re.sub(r"\n{3,}", "\n\n", text)
    left = re.findall(r"\{\{(\w+)\}\}", text)
    if left:
        die(f"template {template}: unfilled {', '.join(left)}")
    return text


def fmt_req(r, only=None):
    lines = [f"### {r['id']} · {r['title']} ({r.get('priority')})", "", r.get("description", "").strip(), "",
             "Acceptance criteria:"]
    for c in r.get("acceptance") or []:
        if only is None or c["id"] in only:
            lines.append(f"- **{c['id']}** {c['text']} _(checked by {c['check']})_")
    return "\n".join(lines) + "\n"


def instructions_md(b):
    """The user's extra instructions for one block (free text, plus the older `directives` list)."""
    lines = [f"- {x}" for x in b.get("directives") or []]
    txt = (b.get("instructions") or "").strip()
    if not lines and not txt:
        return ""
    return ("\n## Extra instructions from the user\n\nThe user wrote these for this block. Follow them exactly; "
            "they take precedence over the defaults above.\n\n" + ("\n".join(lines) + "\n\n" if lines else "")
            + (txt + "\n" if txt else ""))


def cmd_prompt(a):
    need_ledger()
    pipe = snapshot(a.run)
    b = block(pipe, a.block)
    ev = events(a.run)
    reqs = requirements()
    d = run_dir(a.run)
    crit = criteria_index(reqs)
    contract = load_contract(a.run)
    if b["id"].startswith("AG-"):
        loop = 1 + sum(1 for e in ev if e["kind"] == "agent_started" and e.get("agent") == b["id"])
        ml = max_loops(pipe, b)
        if loop > ml:
            die(f"{b['id']} already used {ml}/{ml} loops")
        role = b.get("role", "build")
        common = {"agent_id": b["id"], "agent_name": b.get("name", ""), "run_id": a.run, "loop": loop,
                  "max_loops": ml, "worktree": worktree_of(a.run, b["id"]),
                  "owns": ", ".join(f"`{g}`" for g in b.get("owns") or ["(anything)"]),
                  "instructions": instructions_md(b)}
        if role == "tests":
            ids, users = writer_criteria(pipe, b["id"], reqs)
            by_req = {}
            for c in ids:
                by_req.setdefault(crit[c][0], []).append(c)
            e = contract.get(b["id"]) or {}
            change = ""
            if e.get("reopen"):
                change = ("\n## The user reopened your tests\n\nYour tests are locked at version "
                          f"{e.get('version')}. The user asked for this change, in their words:\n\n> {e['reopen']['reason']}\n\n"
                          "Change only what this asks for. Everything else stays exactly as locked.\n")
            cmds = sorted({x.get("command") for x in users if x.get("command")})
            text = render("tests-prompt.md", {**common,
                "requirements": "\n".join(fmt_req(reqs[r], only=set(cs)) for r, cs in by_req.items()),
                "commands": "\n".join(f"- `{c}`" for c in cmds) or "- (no command yet: name the tests so any runner finds them)",
                "change": change})
        else:
            held = disputed_criteria(a.run)
            flags = {k: x for k, x in open_flags(a.run, b["id"]).items()
                     if x.get("severity") != "dispute" and x.get("criterion") not in held}
            flag_txt = ""
            if flags:
                flag_txt = "\n## Fix these first (from the previous loop)\n\n" + "\n".join(
                    f"- **{k}** {x.get('criterion')}: {x.get('summary')} — log: `{x.get('log')}`"
                    for k, x in flags.items()) + "\n\nThe work from earlier loops is already in your worktree; " \
                    "read `git log` and the diff before changing anything.\n"
            mine = [x for x in pipe.get("validators") or [] if b["id"] in (x.get("feeds") or [])]
            tg = [g for x in mine for g in locked_globs(pipe, x)]
            tests_note = ""
            if tg:
                tests_note = (f"\n- Tests ({', '.join(f'`{g}`' for g in dict.fromkeys(tg))}) are **locked**: Forge hashed them "
                              "before you started. Changing, deleting or adding a file there voids the check and sends you back "
                              "with a flag. If you think a test is wrong, explain it in `questions`; only the user can change it.")
                locked = sorted({f for x in mine for w in x.get("tests_by") or [] for f in (contract.get(w) or {}).get("files", {})})
                if locked:
                    tests_note += "\n- Run them yourself before you finish: they are already in your worktree (" + \
                                  ", ".join(f"`{f}`" for f in locked[:8]) + (" …" if len(locked) > 8 else "") + ")."
            text = render("agent-prompt.md", {**common, "role_label": "builder", "tests_note": tests_note,
                "requirements": "\n".join(fmt_req(reqs[r]) for r in b.get("requirements") or [] if r in reqs),
                "flags": flag_txt})
        out = os.path.join(d, "prompts", f"{b['id']}-loop{loop}.md")
        emit(a.run, "agent_started", agent=b["id"], loop=loop)
    else:
        n = 1 + sum(1 for e in ev if e["kind"] == "validator_started" and e.get("validator") == b["id"])
        agent = (b.get("feeds") or ["."])[0]
        lines = [f"- **{c}** {crit[c][1]['text']}" for c in b.get("checks") or [] if c in crit]
        log_rel = f"runs/{a.run}/logs/{b['id']}-{n}.txt"
        how = (f"Run this command in the worktree:\n\n```bash\n{b['command']}\n```"
               if b.get("command") else
               "Read the diff of the worktree's branch against its base commit and judge each criterion.")
        locked = ""
        if b.get("tests_by"):
            upheld = [u.get("criterion") for w in b["tests_by"] for u in (contract.get(w) or {}).get("upheld") or []]
            locked = ("\n## The tests are locked\n\nThey were written from the criteria by "
                      + ", ".join(b["tests_by"]) + " before anything was built, and Forge checks their hashes. "
                      "Don't edit them, and don't judge the code by anything they don't test.\n\n"
                      "If a test does **not** match its criterion (it asks for more, less or something else than the "
                      "criterion says), don't fail the builder for it: put it in `disputes`. The user decides.\n"
                      + (f"\nThe user already ruled these tests are right; don't dispute them again: {', '.join(upheld)}\n" if upheld else ""))
        text = render("validator-prompt.md", {
            "validator_id": b["id"], "validator_name": b.get("name", ""),
            "kind": ("an " if b.get("kind") in ("e2e", "integration") else "a ") + str(b.get("kind")),
            "run_id": a.run, "worktree": worktree_of(a.run, agent),
            "log_path": os.path.abspath(p(log_rel)), "log_rel": log_rel,
            "criteria": "\n".join(lines), "how": how, "locked": locked,
            "instructions": instructions_md(b)})
        out = os.path.join(d, "prompts", f"{b['id']}-{n}.md")
        emit(a.run, "validator_started", validator=b["id"])
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"{out}  model={b.get('model')} effort={b.get('effort')}")


def parse_kv(pairs):
    out = {}
    for kv in pairs:
        k, _, v = kv.partition("=")
        if v.isdigit():
            v = int(v)
        elif v.startswith("["):
            v = json.loads(v)
        out[k] = v
    return out


def cmd_event(a):
    need_ledger()
    print(json.dumps(emit(a.run, a.kind, **parse_kv(a.fields)), ensure_ascii=False))


def tokens_used(ev):
    return sum(e.get("tokens") or 0 for e in ev if e["kind"] in ("agent_finished", "validator_result"))


LOCK_FLAG = "locked-tests"  # criterion of the flag a builder gets for touching locked tests


def disputed_criteria(run):
    return {v.get("criterion") for v in open_flags(run).values() if v.get("severity") == "dispute"}


def cmd_validator_result(a):
    need_ledger()
    pipe = snapshot(a.run)
    x = block(pipe, a.validator)
    with open(a.file, encoding="utf-8") as fh:
        res = json.load(fh)
    agent = (x.get("feeds") or [None])[0]
    ev = events(a.run)
    loop = sum(1 for e in ev if e["kind"] == "agent_started" and e.get("agent") == agent)
    breaks = contract_breaks(a.run, pipe, x, agent) if x.get("tests_by") else []
    disputes = []
    if breaks:
        # results from tests that were changed say nothing about the criteria: keep none of them
        restore = (load_contract(a.run).get((x.get("tests_by") or [""])[0]) or {}).get("copies", {}).get(agent)
        emit(a.run, "tests_tampered", validator=x["id"], agent=agent, files=breaks)
        failed = [{"criterion": LOCK_FLAG, "severity": "error",
                   "summary": ("Locked tests changed: " + ", ".join(breaks))[:100]
                   + (f" · restore: git checkout {restore[:10]} -- <files>" if restore else "")}]
        warned, passed = [], []
    else:
        failed = [f for f in res.get("failed") or [] if f.get("severity", "error") == "error"]
        warned = [f for f in res.get("failed") or [] if f.get("severity") == "warning"]
        passed = list(res.get("passed") or [])
        if x.get("tests_by"):
            disputes = [d for d in res.get("disputes") or [] if d.get("criterion")]
        # a disputed test doesn't send the builder after it: the user rules first
        held = {d["criterion"] for d in disputes} | disputed_criteria(a.run)
        failed = [f for f in failed if f["criterion"] not in held]
        warned = [f for f in warned if f["criterion"] not in held]
    emit(a.run, "validator_result", validator=x["id"], passed=passed,
         failed=[f["criterion"] for f in failed], warned=[f["criterion"] for f in warned],
         disputed=[d["criterion"] for d in disputes] or None, void=True if breaks else None, log=res.get("log"),
         tokens=a.tokens)
    # An open flag on the same criterion is the same problem, even if an earlier run raised it:
    # carry it into this run instead of opening a duplicate, so its history stays in one place.
    checked = set(x.get("checks") or []) | {x["id"]}
    current = {v.get("criterion"): k for k, v in open_flags().items() if v.get("severity") != "dispute"
               and (v.get("criterion") in checked
                    or (v.get("criterion") == LOCK_FLAG and v.get("agent") == agent and v.get("run") == a.run))}
    reported = {f["criterion"] for f in failed + warned}
    for crit_id, fid in current.items():
        st = flag_state()[fid]
        if st.get("run") != a.run and crit_id in reported:
            append_jsonl(p("flags.jsonl"), {"id": fid, "event": "carried", "run": a.run, "loop": loop,
                                            "validator": x["id"], "agent": agent, "ts": now()})
            emit(a.run, "flag_carried", flag=fid)
    for f in failed + warned:
        if f["criterion"] in current:
            continue
        fid = next_id("flag")
        append_jsonl(p("flags.jsonl"), {
            "id": fid, "event": "opened", "run": a.run, "loop": loop, "validator": x["id"], "agent": agent,
            "criterion": f["criterion"], "severity": f.get("severity", "error"),
            "summary": f.get("summary", "")[:160], "log": res.get("log"), "ts": now()})
        emit(a.run, "flag_opened", flag=fid)
    open_disputes = disputed_criteria(a.run)
    for d in disputes:
        if d["criterion"] in open_disputes:
            continue
        fid = next_id("flag")
        append_jsonl(p("flags.jsonl"), {
            "id": fid, "event": "opened", "run": a.run, "loop": loop, "validator": x["id"],
            "agent": (x.get("tests_by") or [None])[0], "criterion": d["criterion"], "severity": "dispute",
            "test": d.get("test"), "summary": (d.get("reason") or "")[:160], "log": res.get("log"), "ts": now()})
        emit(a.run, "flag_opened", flag=fid)
        emit(a.run, "test_disputed", flag=fid, criterion=d["criterion"], validator=x["id"])
    for crit_id, fid in current.items():
        fixed = crit_id in passed if crit_id not in (LOCK_FLAG, x["id"]) else (not breaks and crit_id not in reported)
        if fixed:
            append_jsonl(p("flags.jsonl"), {"id": fid, "event": "resolved", "run": a.run, "loop": loop, "ts": now()})
            emit(a.run, "flag_resolved", flag=fid)

    held = disputed_criteria(a.run)
    remaining = {k: v for k, v in open_flags(a.run, agent).items()
                 if v.get("severity") == "error" and v.get("criterion") not in held}
    ml = max_loops(pipe, block(pipe, agent))
    max_tok = (pipe.get("budget") or {}).get("max_tokens") or config().get("budget", {}).get("max_tokens")
    used = tokens_used(events(a.run))
    mine = held & set(x.get("checks") or [])
    if not remaining:
        verdict = "WAIT" if mine else "DONE"
    elif max_tok and used >= max_tok:
        verdict = "BUDGET"
        emit(a.run, "budget_hit", limit="tokens", agent=agent)
    elif loop >= ml:
        verdict = "BUDGET"
        emit(a.run, "budget_hit", limit="loops", agent=agent)
    else:
        verdict = "LOOP"
        emit(a.run, "loop", agent=agent, loop=loop + 1, reason=sorted(remaining))
    print(f"{agent}: {verdict} · loop {loop}/{ml} · passed {len(passed)} · failed {len(failed)}"
          + (f" · warnings {len(warned)}" if warned else "")
          + (f" · open {', '.join(sorted(remaining))}" if remaining else ""))
    if breaks:
        print(f"{ICON['fail']} {agent} changed locked tests ({', '.join(breaks)}): this result is void.")
    if mine:
        print(f"{ICON['warn']} Test dispute(s) on {', '.join(sorted(mine))}: ask the user whether the test is right "
              f"(forge.py tests uphold) or the tests must change (forge.py tests reopen). Don't loop on those criteria.")


def cmd_run_finish(a):
    need_ledger()
    d = run_dir(a.run)
    pipe = snapshot(a.run)
    meta = load_yaml(os.path.join(d, "run.yaml"))
    ev = events(a.run)
    reqs = requirements()
    last_result = {}
    agents = []
    for ag in pipe.get("agents") or []:
        loops = sum(1 for e in ev if e["kind"] == "agent_started" and e.get("agent") == ag["id"])
        tok = [e.get("tokens") for e in ev if e["kind"] == "agent_finished" and e.get("agent") == ag["id"]]
        still = {k: v for k, v in open_flags(a.run, ag["id"]).items() if v.get("severity") == "error"}
        res = "fail" if still else ("pass" if loops else "skipped")
        agents.append({"id": ag["id"], "loops": loops,
                       "tokens": sum(t for t in tok if t) if any(tok) else None, "result": res})
    vals = []
    for x in pipe.get("validators") or []:
        rs = [e for e in ev if e["kind"] == "validator_result" and e.get("validator") == x["id"]]
        vtok = [e.get("tokens") for e in rs if e.get("tokens")]
        vals.append({"id": x["id"], "executions": len(rs), "tokens": sum(vtok) if vtok else None,
                     "passed": sum(len(e.get("passed") or []) for e in rs),
                     "failed": sum(len(e.get("failed") or []) for e in rs)})
        for e in rs:
            for c in e.get("passed") or []:
                last_result[c] = True
            for c in e.get("failed") or []:
                last_result[c] = False
    fs = flag_state(a.run)
    opened = sorted(fs)
    resolved = sorted(k for k, v in fs.items() if v["status"] == "resolved")
    still_open = sorted(k for k, v in fs.items() if v["status"] == "open")
    disputes_open = [k for k in still_open if fs[k].get("severity") == "dispute"]
    if any(e["kind"] == "budget_hit" for e in ev) and any(x["result"] == "fail" for x in agents):
        result = "budget"
    elif any(x["result"] == "fail" for x in agents) or disputes_open:
        result = "fail"
    else:
        result = "pass"
    start = dt.datetime.strptime(meta["started"], "%Y-%m-%dT%H:%M:%SZ")
    ended = now()
    dur = int((dt.datetime.strptime(ended, "%Y-%m-%dT%H:%M:%SZ") - start).total_seconds())
    by_model = {}
    for blk, spec in [*zip(agents, pipe.get("agents") or []), *zip(vals, pipe.get("validators") or [])]:
        if blk["tokens"]:
            by_model[spec["model"]] = by_model.get(spec["model"], 0) + blk["tokens"]
    total = sum(by_model.values()) if by_model else None
    contract = load_contract(a.run)
    tampered = [e for e in ev if e["kind"] == "tests_tampered"]
    if contract:
        meta["tests"] = {w: {"version": e.get("version"), "files": len(e.get("files") or {}),
                             "reopened": [h["reason"] for h in e.get("history") or [] if h.get("reason")],
                             "upheld": len(e.get("upheld") or [])} for w, e in contract.items()}
        meta["tests_tampered"] = len(tampered)
    meta.update({"ended": ended, "duration_s": dur, "result": result, "agents": agents, "validators": vals,
                 "flags": {"opened": opened, "resolved": resolved, "still_open": still_open},
                 "tokens": {"total": total, "by_model": by_model or None}})
    meta["commits"]["end"] = {ag["id"]: git("rev-parse", "HEAD", cwd=meta["worktrees"][ag["id"]])
                              for ag in pipe.get("agents") or []}
    dump_yaml(os.path.join(d, "run.yaml"), meta)
    emit(a.run, "run_finished", result=result)
    for ag in pipe.get("agents") or []:
        for rid in ag.get("requirements") or []:
            r = reqs.get(rid)
            if not r:
                continue
            tc = [c["id"] for c in r.get("acceptance") or [] if c.get("check") == "test"]
            ok = all(last_result.get(c) for c in tc) if tc else None
            if ok is not None:
                _set_field(p("requirements", rid + ".yaml"), "status", "passing" if ok else "failing")
    if result == "pass":
        _set_field(p("versions", pipe["version"] + ".yaml"), "status", "validating")

    icon = ICON["pass"] if result == "pass" else ICON["fail"]
    print(f"**{a.run}** · {icon} {result} · {human_dur(dur)} · {human_tok(total)} tokens\n")
    print("| Block | Loops | Result |\n|---|---|---|")
    for ag in agents:
        ml = max_loops(pipe, block(pipe, ag["id"]))
        n_open = len([k for k in still_open if fs[k].get("agent") == ag["id"]])
        r = f"{ICON['fail']} {n_open} flag(s) open" if ag["result"] == "fail" else \
            ICON["pass"] if ag["result"] == "pass" else ICON["idle"] + " not run"
        print(f"| {ag['id']} | {ag['loops']}/{ml} | {r} |")
    if still_open:
        print("\n| Open flag | Criterion | Why |\n|---|---|---|")
        for k in still_open:
            print(f"| {k} | {fs[k].get('criterion')} | {fs[k].get('summary')} |")
    for w, e in contract.items():
        ro = [h["reason"] for h in e.get("history") or [] if h.get("reason")]
        print(f"\nTests by {w}: locked v{e.get('version')} · {len(e.get('files') or {})} file(s)"
              + (f" · reopened {len(ro)}× by you ({'; '.join(ro)})" if ro else " · never changed"))
    if tampered:
        print(f"{ICON['warn']} Locked tests were changed {len(tampered)}× during the run; those results were thrown away.")
    branches = [f"forge/{a.run}/{ag['id']}" for ag in pipe.get("agents") or []
                if meta["worktrees"].get(ag["id"]) not in (".", None)]
    if branches:
        print("\nBranches: " + ", ".join(f"`{b}`" for b in branches))


def cmd_board(a):
    need_ledger()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import board_server
    board_server.serve(a.port, demo=a.demo)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(prog="forge.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init"); s.add_argument("--name"); s.set_defaults(fn=cmd_init)
    s = sub.add_parser("status"); s.set_defaults(fn=cmd_status)
    s = sub.add_parser("next-id"); s.add_argument("kind", choices=list(KINDS)); s.set_defaults(fn=cmd_next_id)
    s = sub.add_parser("check"); s.add_argument("pipeline", nargs="?"); s.set_defaults(fn=cmd_check)
    r = sub.add_parser("run").add_subparsers(dest="sub", required=True)
    s = r.add_parser("start"); s.add_argument("pipeline"); s.add_argument("--no-worktrees", action="store_true")
    s.set_defaults(fn=cmd_run_start)
    s = r.add_parser("finish"); s.add_argument("run"); s.set_defaults(fn=cmd_run_finish)
    s = sub.add_parser("prompt"); s.add_argument("run"); s.add_argument("block"); s.set_defaults(fn=cmd_prompt)
    s = sub.add_parser("event"); s.add_argument("run"); s.add_argument("kind"); s.add_argument("fields", nargs="*")
    s.set_defaults(fn=cmd_event)
    s = sub.add_parser("validator-result"); s.add_argument("run"); s.add_argument("validator")
    s.add_argument("file"); s.add_argument("--tokens", type=int, help="the checker's total_tokens, when known")
    s.set_defaults(fn=cmd_validator_result)
    s = sub.add_parser("tests", help="locked tests of a run: status, lock, reopen, uphold")
    s.add_argument("run"); s.add_argument("action", nargs="?", default="status", choices=("status", "lock", "reopen", "uphold"))
    s.add_argument("agent", nargs="?"); s.add_argument("--reason")
    s.add_argument("--flags", type=lambda v: [x.strip() for x in v.split(",") if x.strip()])
    s.set_defaults(fn=cmd_tests)
    s = sub.add_parser("hazards", help="file overlaps and dependency problems between requirements")
    s.add_argument("version", nargs="?"); s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_hazards)
    s = sub.add_parser("discuss", help="read or add to a discussion on a requirement or decision")
    s.add_argument("id", nargs="?"); s.add_argument("--as", dest="by", default="claude", choices=("user", "claude"))
    s.add_argument("--text", help="message to append ('-' reads stdin)")
    s.add_argument("--settle", action="store_true", help="mark this message as the conclusion")
    s.add_argument("--model"); s.add_argument("--tokens", type=int)
    s.set_defaults(fn=cmd_discuss)
    s = sub.add_parser("board", help="open the visual board")
    s.add_argument("--port", type=int, default=7777)
    s.add_argument("--demo", action="store_true", help="enable the run simulator button")
    s.set_defaults(fn=cmd_board)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
