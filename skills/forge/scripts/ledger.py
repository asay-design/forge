"""Forge ledger (schema 2): files, IDs, validation, storage and status.

Everything that must be exact lives here, so it is the same whether the CLI,
the runner or the board asks. Nothing in this module calls a model.
"""
import datetime as dt
import fnmatch
import glob
import json
import os
import re
import shlex
import subprocess
import uuid

import yaml

SCHEMA = "2"
F = ".forge"
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def forge_home():
    return os.environ.get("FORGE_HOME", os.path.expanduser("~/.forge"))


MODELS = ("haiku", "sonnet", "opus", "fable")
DEFAULT_MODEL_IDS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5",
                     "opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
V_STATUS = ("planning", "active", "closed", "abandoned")
STEPS = ("spec", "design", "build", "validate", "review", "done", "dropped")
R_STATUS = ("draft", "approved", "building", "passing", "failing", "dropped")
D_KINDS = ("user", "implementation", "warning")
D_STATUS = ("open", "decided", "superseded", "withdrawn")
ISS_STATUS = ("open", "planned", "unconfirmed", "fixed", "wontfix")  # unconfirmed: its fix was accepted, the user has not seen it gone
PRIORITY = ("must", "should", "could")
CHECKS = ("test", "manual", "review")
DEPTHS = ("basic", "intermediate", "expert")
LEVEL_DEPTH = {"none": "basic", "basic": "basic", "working": "intermediate", "expert": "expert"}

KINDS = {  # kind -> (prefix, width, folder)
    "version": ("V-", 2, "versions"),
    "req": ("REQ-", 3, "requirements"),
    "dec": ("DEC-", 3, "decisions"),
    "iter": ("IT-", 3, "iterations"),
    "issue": ("ISS-", 3, "issues"),
    "note": ("NC-", 3, "notes"),
    "know": ("KN-", 3, "knowledge"),
    "run": ("RUN-", 4, "runs"),
}
PREFIX_KIND = {v[0]: k for k, v in KINDS.items()}


class ForgeError(Exception):
    """A problem the user can fix; the CLI prints it, the board returns it as a 400."""


# ---------------------------------------------------------------- files
def p(*parts):
    return os.path.join(F, *parts)


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today():
    return dt.date.today().isoformat()


def load_yaml(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def dump_yaml(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, sort_keys=False, allow_unicode=True, width=100)
    os.replace(tmp, path)


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass  # a half-written last line from a crash; the rest is still good
    return out


def append_jsonl(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


def need_ledger():
    if not os.path.isdir(F):
        raise ForgeError("no .forge/ here: run `forge.py init` from the project root")


def config():
    return load_yaml(p("forge.yaml"))


def save_config(cfg):
    dump_yaml(p("forge.yaml"), cfg)


def entities(folder):
    out = {}
    for f in sorted(glob.glob(p(folder, "*.yaml"))):
        if f.endswith(".layout.yaml"):
            continue
        d = load_yaml(f)
        out[d.get("id", os.path.basename(f)[:-5])] = d
    return out


def kind_of(eid):
    for prefix, kind in sorted(PREFIX_KIND.items(), key=lambda x: -len(x[0])):
        if eid.startswith(prefix):
            return kind
    return None


def path_of(eid):
    kind = kind_of(eid)
    if not kind or kind == "run":
        raise ForgeError(f"{eid} is not a ledger entity")
    return p(KINDS[kind][2], eid + ".yaml")


def get(eid, default=None):
    path = path_of(eid)
    if not os.path.exists(path):
        if default is not None:
            return default
        raise ForgeError(f"{eid} not found")
    return load_yaml(path)


def save(entity):
    dump_yaml(path_of(entity["id"]), entity)
    return entity


def requirements():
    return entities("requirements")


def criteria_index(reqs=None):
    reqs = requirements() if reqs is None else reqs
    return {c["id"]: (rid, c) for rid, r in reqs.items() for c in r.get("acceptance") or []}


def next_id(kind):
    prefix, width, folder = KINDS[kind]
    nums = []
    for d in (p(folder), p("trash", folder)):  # deleted items keep their ID: it is never given out again
        for name in os.listdir(d) if os.path.isdir(d) else []:
            m = re.match(re.escape(prefix) + r"(\d+)", name)
            if m:
                nums.append(int(m.group(1)))
    return f"{prefix}{(max(nums) + 1 if nums else 1):0{width}d}"


def profile():
    prof = {}
    g = os.path.join(forge_home(), "profile.yaml")
    if os.path.exists(g):
        prof.update(load_yaml(g))
    if os.path.exists(p("profile.yaml")):
        prof.update(load_yaml(p("profile.yaml")))
    return prof


def depth_for(area=None):
    """How much detail to show for an area: the profile's explicit depth wins, then the area's level."""
    prof = profile()
    if prof.get("detail") in DEPTHS:
        return prof["detail"]
    area = area or (config().get("kit") or {}).get("area")
    for a in prof.get("areas") or []:
        if area and str(a.get("area", "")).lower() == str(area).lower():
            return LEVEL_DEPTH.get(a.get("level"), "intermediate")
    return "intermediate"


# ---------------------------------------------------------------- git and storage
def git(*args, cwd="."):
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    except FileNotFoundError:
        return None


def git_ok(*args, cwd="."):
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except FileNotFoundError:
        return False, "git not found"


def ledger_is_repo():
    return os.path.isdir(p(".git"))


def ledger_commit(message):
    """Commit the whole ledger to its own repository (storage A). Silent when nothing changed."""
    if not ledger_is_repo():
        return None
    git("add", "-A", cwd=F)
    if not git("status", "--porcelain", cwd=F):
        return None
    ok, _ = git_ok("-c", "user.name=Forge", "-c", "user.email=forge@localhost", "commit", "-qm", message, cwd=F)
    return git("rev-parse", "--short", "HEAD", cwd=F) if ok else None


def ledger_head():
    return git("rev-parse", "HEAD", cwd=F) if ledger_is_repo() else None


def product_head():
    return git("rev-parse", "HEAD")


def link_local_files(root):
    """Files the product reads but git ignores (forge.yaml -> try_files, e.g. map-key.txt): linked from the project
    folder into a Try it or Run folder, so a build is tried as the user runs it. Never copied, never committed."""
    out = []
    for rel in config().get("try_files") or []:
        src = os.path.abspath(rel)
        dst = os.path.join(root, rel)
        if not os.path.exists(src) or os.path.lexists(dst) or not src.startswith(os.path.abspath(".") + os.sep):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.symlink(src, dst)
        out.append(rel)
    return out


def version_commit(vid):
    """The product as a version left it: the commit recorded when it closed, or what is accepted now for the open one."""
    v = get(vid)
    if v.get("product_commit"):
        return v["product_commit"]
    if v.get("status") in ("closed", "abandoned"):
        raise ForgeError(f"{vid} closed without recording its product commit")
    return product_head()


def version_checkout(vid):
    """A detached worktree of the product at a version, outside the project folder (kept until that commit changes)."""
    commit = version_commit(vid)
    path = os.path.join(worktrees_root(), "versions", vid)
    if os.path.isdir(path):
        if git("rev-parse", "HEAD", cwd=path) == commit:
            return path, commit
        git("worktree", "remove", "--force", path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ok, out = git_ok("worktree", "add", "--detach", path, commit)
    if not ok:
        raise ForgeError(f"could not check out {vid} at {commit[:10]}: {out[-200:]}")
    return path, commit


def product_toplevel():
    return git("rev-parse", "--show-toplevel")


def exclude_ledger_from_product():
    """Hide .forge/ from the product repository without touching its .gitignore."""
    gitdir = git("rev-parse", "--git-dir")
    if not gitdir:
        return False
    path = os.path.join(gitdir, "info", "exclude")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    have = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    if not re.search(r"(?m)^/?\.forge/?$", have):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(("" if have.endswith("\n") or not have else "\n") + "# Forge ledger: its own repository\n/.forge/\n")
    return True


def product_tracks_ledger():
    return bool(git("ls-files", F))


def init_ledger_repo(message):
    if not ledger_is_repo():
        git("init", "-q", "-b", "main", cwd=F)
    return ledger_commit(message)


def project_id():
    return config().get("project_id") or "default"


def try_env_path():
    """Values the user gives Try it (API keys): outside the product and the ledger repositories, readable only by the user."""
    return os.path.join(forge_home(), "env", project_id() + ".json")


def try_env():
    try:
        return json.load(open(try_env_path(), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_try_env(name, value):
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", name or ""):
        raise ForgeError("the name must be an environment variable name, e.g. NEWS_API_KEY")
    env = try_env()
    if value:
        env[name] = str(value)
    else:
        env.pop(name, None)
    path = try_env_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(env, fh)
    return sorted(env)


def worktrees_root():
    d = (config().get("runner") or {}).get("worktrees_dir")
    return os.path.expanduser(d) if d else os.path.join(forge_home(), "worktrees", project_id())


def cli_command():
    """The `claude` command as a list: FORGE_CLAUDE_CLI, chat.cli, PATH, then the desktop app's bundle."""
    env = os.environ.get("FORGE_CLAUDE_CLI")
    if env:
        return shlex.split(env)
    cfg = config() if os.path.exists(p("forge.yaml")) else {}
    c = (cfg.get("chat") or {}).get("cli")
    if c:
        return shlex.split(os.path.expanduser(c))
    from shutil import which
    w = which("claude")
    if w:
        return [w]
    bundles = sorted(glob.glob(os.path.expanduser("~/.config/Claude/claude-code/*/*/claude")),
                     key=lambda x: os.path.getmtime(x), reverse=True)
    return [bundles[0]] if bundles else None


# ---------------------------------------------------------------- globs
def glob_re(g):
    out, i = "", 0
    while i < len(g):
        c = g[i]
        if g.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
            continue
        if g.startswith("**", i):
            out += ".*"
            i += 2
            continue
        out += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
        i += 1
    return re.compile(out + r"\Z")


def matches(path, globs):
    path = path.replace(os.sep, "/")
    if path.startswith("./"):
        path = path[2:]
    return any(glob_re(g).match(path) for g in globs or [])


def glob_prefix(g):
    return re.split(r"[*?\[]", g, 1)[0]


def globs_overlap(a, b):
    pa, pb = glob_prefix(a), glob_prefix(b)
    if fnmatch.fnmatch(pb, a) or fnmatch.fnmatch(pa, b):
        return True
    return pa.startswith(pb) or pb.startswith(pa)


def any_overlap(xs, ys):
    return sorted({f"{x} ↔ {y}" for x in xs or [] for y in ys or [] if globs_overlap(x, y)})


# ---------------------------------------------------------------- validation
class Report:
    def __init__(self):
        self.errors, self.warnings, self.passed = [], [], []

    def err(self, m): self.errors.append(m)
    def warn(self, m): self.warnings.append(m)
    def ok(self, m): self.passed.append(m)

    def need(self, cond, m, level="err"):
        (self.ok if cond else getattr(self, level))(m)
        return cond

    def as_dict(self):
        return {"errors": self.errors, "warnings": self.warnings, "passed": self.passed}


def check_enum(rep, where, field, value, allowed):
    if value not in allowed:
        rep.err(f"{where}: {field} '{value}' not in {'/'.join(allowed)}")


def check_len(rep, where, field, value, limit):
    if value and len(str(value)) > limit:
        rep.err(f"{where}: {field} longer than {limit} chars")


def check_ledger(rep):
    for f in glob.glob(p("**", "*.yaml"), recursive=True):
        if os.sep + ".git" + os.sep in f:
            continue
        try:
            load_yaml(f)
        except yaml.YAMLError as e:
            rep.err(f"{f}: invalid YAML ({e.__class__.__name__})")
    if rep.errors:
        return
    cfg = config()
    if str(cfg.get("schema")) != SCHEMA:
        rep.err(f"forge.yaml: schema {cfg.get('schema')!r}; this Forge reads schema {SCHEMA} (run `forge.py migrate`)")
        return
    for k in ("project", "current_version", "defaults", "budget"):
        if k not in cfg:
            rep.err(f"forge.yaml: missing {k}")
    versions, reqs, decs = entities("versions"), requirements(), entities("decisions")
    its, issues, notes = entities("iterations"), entities("issues"), entities("notes")
    if cfg.get("current_version") not in versions:
        rep.err(f"forge.yaml: current_version {cfg.get('current_version')} has no file")
    for vid, v in versions.items():
        check_enum(rep, vid, "status", v.get("status"), V_STATUS)
        check_len(rep, vid, "name", v.get("name"), 40)
        check_len(rep, vid, "goal", v.get("goal"), 160)
        for it in v.get("iterations") or []:
            if it not in its:
                rep.err(f"{vid}: lists {it}, which has no file")
            elif its[it].get("version") != vid:
                rep.err(f"{vid}: lists {it}, but {it}.version is {its[it].get('version')}")
    for iid, it in its.items():
        check_enum(rep, iid, "step", it.get("step"), STEPS)
        check_len(rep, iid, "title", it.get("title"), 80)
        if it.get("version") not in versions:
            rep.err(f"{iid}: version {it.get('version')} has no file")
        for r in it.get("requirements") or []:
            if r not in reqs:
                rep.err(f"{iid}: lists {r}, which has no file")
        for d in it.get("decisions") or []:
            if d not in decs:
                rep.err(f"{iid}: lists {d}, which has no file")
        if it.get("step") in ("build", "validate", "review", "done") and not it.get("legacy"):
            drafts = [r for r in it.get("requirements") or [] if reqs.get(r, {}).get("status") == "draft"]
            if drafts:
                rep.err(f"{iid}: is at {it['step']} but {', '.join(drafts)} is still a draft")
    for rid, r in reqs.items():
        for k in ("title", "description", "acceptance", "priority", "status", "version"):
            if k not in r:
                rep.err(f"{rid}: missing {k}")
        check_len(rep, rid, "title", r.get("title"), 80)
        check_enum(rep, rid, "status", r.get("status"), R_STATUS)
        check_enum(rep, rid, "priority", r.get("priority"), PRIORITY)
        for c in r.get("acceptance") or []:
            if not str(c.get("id", "")).startswith(rid + "."):
                rep.err(f"{rid}: criterion id {c.get('id')} should start with {rid}.")
            check_enum(rep, rid, f"{c.get('id')}.check", c.get("check"), CHECKS)
        if r.get("iteration") and r["iteration"] not in its:
            rep.err(f"{rid}: iteration {r['iteration']} has no file")
    for did, d in decs.items():
        check_enum(rep, did, "kind", d.get("kind"), D_KINDS)
        check_enum(rep, did, "status", d.get("status"), D_STATUS)
        check_len(rep, did, "title", d.get("title"), 80)
        keys = [o.get("key") for o in d.get("options") or []]
        if d.get("status") == "decided":
            if keys and d.get("chosen") not in keys:
                rep.err(f"{did}: decided, but chosen '{d.get('chosen')}' is not an option key")
            if not d.get("rationale"):
                rep.err(f"{did}: decided without a rationale")
            if d.get("decided_by") not in ("user", "claude"):
                rep.err(f"{did}: decided_by must be user or claude")
            if d.get("kind") in ("user", "warning") and d.get("decided_by") != "user" and not d.get("legacy"):
                rep.err(f"{did}: a {d['kind']} decision can only be decided by the user")
        if d.get("kind") == "warning" and not (d.get("warning") or {}).get("tool_id"):
            rep.err(f"{did}: a warning decision needs warning.tool_id")
        if d.get("superseded_by") and d["superseded_by"] not in decs:
            rep.err(f"{did}: superseded_by {d['superseded_by']} has no file")
    for xid, x in issues.items():
        check_enum(rep, xid, "status", x.get("status"), ISS_STATUS)
        if x.get("iteration") and x["iteration"] not in its:
            rep.err(f"{xid}: iteration {x['iteration']} has no file")
    for nid, n in notes.items():
        if not n.get("summary"):
            rep.err(f"{nid}: a consultation note needs a summary")
    for vid, v in versions.items():
        b = v.get("budget")
        if b is not None and (not isinstance(b, dict) or not isinstance(b.get("max_tokens"), (int, type(None)))):
            rep.err(f"{vid}: budget must be {{max_tokens: <integer>}}")
    if os.path.exists(p("docs", "index.yaml")):
        idx = load_yaml(p("docs", "index.yaml"))
        ids = {b.get("id") for b in idx.get("blocks") or []}
        for e in idx.get("edges") or []:
            if e.get("from") not in ids or e.get("to") not in ids:
                rep.err(f"docs/index.yaml: edge {e.get('from')} → {e.get('to')} names a missing block")
    if not rep.errors:
        rep.ok(f"ledger: {len(versions)} versions · {len(its)} iterations · {len(reqs)} requirements"
               f" · {len(decs)} decisions")


def pipeline_blocks(pipe):
    return {b["id"]: b for b in (pipe.get("agents") or []) + (pipe.get("checks") or [])}


def check_pipeline(rep, pid, kit_checks=None):
    path = p("pipelines", pid + ".yaml")
    if not os.path.exists(path):
        rep.err(f"{pid}: no file at {path}")
        return None
    pipe = load_yaml(path)
    if pipe.get("legacy"):
        rep.ok(f"{pid}: v1 pipeline kept as history")
        return pipe
    it = get(pipe.get("iteration"), {}) if pipe.get("iteration") else {}
    if not it:
        rep.err(f"{pid}: iteration {pipe.get('iteration')} has no file")
        return pipe
    reqs = requirements()
    crit = criteria_index(reqs)
    agents = {a["id"]: a for a in pipe.get("agents") or []}
    checks = {c["id"]: c for c in pipe.get("checks") or []}
    if len(agents) + len(checks) != len(pipeline_blocks(pipe)):
        rep.err(f"{pid}: block ids must be unique")
    for a in agents.values():
        w = a["id"]
        check_enum(rep, w, "role", a.get("role", "build"), ("build", "tests"))
        check_enum(rep, w, "assignee", a.get("assignee", "claude"), ("claude", "user"))
        if a.get("assignee", "claude") == "claude":
            check_enum(rep, w, "model", a.get("model"), MODELS)
            check_enum(rep, w, "effort", a.get("effort"), EFFORTS)
            if not a.get("owns"):
                rep.warn(f"{w}: no owns list, so it may change any file")
        check_len(rep, w, "name", a.get("name"), 40)
        check_len(rep, w, "instructions", a.get("instructions"), 2000)
        for x in a.get("after") or []:
            if x not in agents:
                rep.err(f"{w}: after {x}, which is not an agent")
        for r in a.get("requirements") or []:
            if r not in reqs:
                rep.err(f"{w}: builds {r}, which has no file")
    for c in checks.values():
        w = c["id"]
        check_enum(rep, w, "kind", c.get("kind"), ("script", "review"))
        if c.get("kind") == "script":
            if not c.get("run"):
                rep.err(f"{w}: a script check needs `run` (kit check names)")
            for name in c.get("run") or []:
                if kit_checks is not None and name not in kit_checks:
                    rep.err(f"{w}: runs '{name}', which the kit doesn't define ({', '.join(sorted(kit_checks))})")
        else:
            check_enum(rep, w, "model", c.get("model"), MODELS)
            check_enum(rep, w, "effort", c.get("effort"), EFFORTS)
        if c.get("feeds") not in agents:
            rep.err(f"{w}: feeds {c.get('feeds')}, which is not an agent")
        elif agents[c["feeds"]].get("role", "build") == "tests":
            rep.err(f"{w}: judges {c['feeds']}, a test writer; checks judge builders")
        for x in c.get("criteria") or []:
            if x not in crit:
                rep.err(f"{w}: checks {x}, which is not a criterion")
    # order: no cycles
    seen, stack = set(), set()

    def visit(a):
        if a in stack:
            return False
        if a in seen:
            return True
        stack.add(a)
        ok = all(visit(x) for x in agents[a].get("after") or [] if x in agents)
        stack.discard(a)
        seen.add(a)
        return ok
    rep.need(all(visit(a) for a in agents), "agents' order has no cycles")
    it_reqs = [r for r in it.get("requirements") or [] if reqs.get(r, {}).get("status") != "dropped"]
    built = {r for a in agents.values() if a.get("role", "build") == "build" for r in a.get("requirements") or []}
    missing = [r for r in it_reqs if r not in built]
    rep.need(not missing, "every requirement of the iteration has a builder"
             + (f" (missing {', '.join(missing)})" if missing else ""))
    covered = {x for c in checks.values() for x in c.get("criteria") or []}
    test_crit = [c["id"] for r in it_reqs for c in reqs[r].get("acceptance") or [] if c.get("check") == "test"]
    uncovered = [c for c in test_crit if c not in covered]
    rep.need(not uncovered, "every test criterion is covered by a check"
             + (f" (missing {', '.join(uncovered)})" if uncovered else ""))

    def ancestors(a):
        out, todo = set(), list(agents[a].get("after") or [])
        while todo:
            x = todo.pop()
            if x in agents and x not in out:
                out.add(x)
                todo.extend(agents[x].get("after") or [])
        return out
    ids = list(agents)
    clash = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if b in ancestors(a) or a in ancestors(b):
                continue
            ov = any_overlap(agents[a].get("owns"), agents[b].get("owns"))
            if ov:
                clash.append(f"{a} and {b} run in parallel and own {'; '.join(ov)}")
    rep.need(not clash, "agents that run in parallel own different files"
             + (f" ({' · '.join(clash)})" if clash else ""))
    fed = {c.get("feeds") for c in checks.values()}
    lonely = [a for a, ag in agents.items() if ag.get("role", "build") == "build" and a not in fed]
    rep.need(not lonely, "every builder is judged by a check"
             + (f" (none for {', '.join(lonely)})" if lonely else ""), level="warn")
    return pipe


# ---------------------------------------------------------------- init
def new_config(name, kit=None):
    return {
        "schema": SCHEMA, "project": name, "project_id": uuid.uuid4().hex[:12],
        "current_version": "V-01",
        "kit": kit or {},
        "defaults": {"agent": {"model": "sonnet", "effort": "medium"},
                     "review": {"model": "haiku", "effort": "low"},
                     "draft": {"model": "sonnet", "effort": "medium"},
                     "chat": {"model": "sonnet", "effort": "low"}},
        "budget": {"usd_per_iteration": 1.5, "usd_per_version": 6.0, "max_loops": 3},
        "chat": {"cli": None},
        "runner": {"worktrees_dir": None, "usd_block_cap": 0.75},
        "peer": {"recommend": False},
        "models": dict(DEFAULT_MODEL_IDS),
    }


def init(name=None, label="1.0", goal=""):
    if os.path.exists(p("forge.yaml")):
        raise ForgeError(".forge/forge.yaml already exists")
    for d in ("versions", "iterations", "requirements", "decisions", "issues", "notes", "pipelines", "runs", "docs"):
        os.makedirs(p(d), exist_ok=True)
    save_config(new_config(name or os.path.basename(os.getcwd())))
    save({"id": "V-01", "label": label, "name": "", "goal": goal, "status": "planning", "iterations": [],
          "out_of_scope": [], "budget": None, "dates": {"created": today(), "closed": None}})
    dump_yaml(p("docs", "index.yaml"), {"blocks": [], "edges": []})
    with open(p(".gitignore"), "w", encoding="utf-8") as fh:
        fh.write("*.tmp\nruns/*/logs/*.partial\n")
    exclude_ledger_from_product()
    init_ledger_repo("Forge ledger created")


# ---------------------------------------------------------------- migrate (schema 0.1 -> 2)
V1_STATUS = {"planning": "planning", "frozen": "active", "implementing": "active", "validating": "active",
             "released": "closed", "abandoned": "abandoned"}
V1_STEP = {"planning": "spec", "frozen": "design", "implementing": "build", "validating": "validate",
           "released": "done", "abandoned": "dropped"}


def migration_plan():
    """What `migrate` would change, as a list of (description, function) pairs."""
    cfg = config()
    if str(cfg.get("schema")) == SCHEMA:
        return []
    steps = []
    versions, reqs, decs = entities("versions"), requirements(), entities("decisions")
    runs = {}
    for ry in glob.glob(p("runs", "RUN-*", "run.yaml")):
        r = load_yaml(ry)
        runs.setdefault(r.get("version"), []).append(r.get("id"))

    def do_config():
        new = new_config(cfg.get("project") or os.path.basename(os.getcwd()))
        new["current_version"] = cfg.get("current_version", "V-01")
        new["models"] = cfg.get("models") or new["models"]
        new["peer"] = cfg.get("peer") or new["peer"]
        old_b = cfg.get("budget") or {}
        new["budget"]["max_loops"] = old_b.get("max_loops", 3)
        if old_b.get("max_tokens"):
            new["budget"]["per_version"] = old_b["max_tokens"]
        if cfg.get("discuss", {}).get("cli"):
            new["chat"]["cli"] = cfg["discuss"]["cli"]
        new["migrated_from"] = str(cfg.get("schema"))
        save_config(new)
    steps.append(("forge.yaml: schema 2, budgets per iteration and version, chat and runner settings", do_config))
    n_it = 0
    for vid, v in sorted(versions.items()):
        n_it += 1
        iid = f"IT-{n_it:03d}"
        num = int(re.sub(r"\D", "", vid) or 1)

        def do_version(vid=vid, v=v, iid=iid, num=num):
            st = v.get("status", "planning")
            it = {"id": iid, "version": vid, "title": (v.get("name") or vid)[:80], "description": v.get("goal") or "",
                  "step": V1_STEP.get(st, "spec"), "legacy": True, "requirements": list(v.get("requirements") or []),
                  "decisions": list(v.get("decisions") or []), "pipeline": v.get("pipeline"),
                  "runs": sorted(runs.get(vid, [])), "design": None, "issues": [], "commits": [],
                  "dates": {"created": (v.get("dates") or {}).get("created") or today()}}
            save(it)
            nv = {"id": vid, "label": v.get("label") or f"{num}.0", "name": v.get("name") or "",
                  "goal": v.get("goal") or "", "status": V1_STATUS.get(st, "planning"), "iterations": [iid],
                  "out_of_scope": v.get("out_of_scope") or [], "budget": v.get("budget"),
                  "dates": {"created": (v.get("dates") or {}).get("created"),
                            "closed": (v.get("dates") or {}).get("released")}}
            save(nv)
            for r in v.get("requirements") or []:
                if r in reqs:
                    req = dict(reqs[r])
                    req["iteration"] = iid
                    if req.get("status") == "reviewed":
                        req["status"] = "draft"
                    save(req)
            for d in v.get("decisions") or []:
                if d in decs:
                    dec = dict(get(d))
                    dec.setdefault("version", vid)
                    dec.setdefault("iteration", iid)
                    save(dec)
        steps.append((f"{vid} ({v.get('status')}) → status {V1_STATUS.get(v.get('status'), 'planning')}, "
                      f"label {v.get('label') or str(num) + '.0'}; its {len(v.get('requirements') or [])} "
                      f"requirement(s) and {len(runs.get(vid, []))} run(s) become history in {iid}", do_version))

    def do_decisions():
        for did in entities("decisions"):
            d = get(did)
            d.setdefault("kind", "user")
            if d.get("status") == "decided":
                d.setdefault("decided_by", "user")
            d["legacy"] = True
            save(d)
    steps.append((f"{len(decs)} decision(s): kind user, decided by the user", do_decisions))

    def do_pipelines():
        for f in glob.glob(p("pipelines", "PIPE-*.yaml")):
            pipe = load_yaml(f)
            if "iteration" not in pipe:
                pipe["legacy"] = True
                dump_yaml(f, pipe)
    steps.append(("v1 pipelines kept, marked as history", do_pipelines))

    def do_folders():
        for d in ("iterations", "issues", "notes", "docs"):
            os.makedirs(p(d), exist_ok=True)
        if not os.path.exists(p("docs", "index.yaml")):
            dump_yaml(p("docs", "index.yaml"), {"blocks": [], "edges": []})
        if not os.path.exists(p(".gitignore")):
            with open(p(".gitignore"), "w", encoding="utf-8") as fh:
                fh.write("*.tmp\nruns/*/logs/*.partial\n")
    steps.append(("new folders: iterations, issues, notes, docs", do_folders))
    steps.append(("storage: .forge/ becomes its own git repository, hidden from the product via .git/info/exclude",
                  lambda: (exclude_ledger_from_product(), init_ledger_repo("Migrated ledger to schema 2"))))
    return steps


def migrate(apply=False):
    steps = migration_plan()
    if apply:
        if ledger_is_repo():
            ledger_commit("Before migration to schema 2")
        for _, fn in steps:
            fn()
        ledger_commit("Migrated ledger to schema 2")
    return [d for d, _ in steps]


# ---------------------------------------------------------------- runs, tokens, status
def run_dir(run):
    d = p("runs", run)
    if not os.path.isdir(d):
        raise ForgeError(f"no run {run}")
    return d


def events(run):
    return read_jsonl(os.path.join(run_dir(run), "events.jsonl"))


def emit(run, kind, **kw):
    e = {"ts": now(), "kind": kind, **{k: v for k, v in kw.items() if v is not None}}
    append_jsonl(os.path.join(run_dir(run), "events.jsonl"), e)
    return e


TOKEN_KEYS = ("input", "output", "cache_read", "cache_write")


def usage_of(u):
    """Normalise a Claude `usage` block into Forge's four counters."""
    u = u or {}
    return {"input": int(u.get("input_tokens") or u.get("input") or 0),
            "output": int(u.get("output_tokens") or u.get("output") or 0),
            "cache_read": int(u.get("cache_read_input_tokens") or u.get("cache_read") or 0),
            "cache_write": int(u.get("cache_creation_input_tokens") or u.get("cache_write") or 0)}


def add_usage(a, b):
    return {k: (a or {}).get(k, 0) + (b or {}).get(k, 0) for k in TOKEN_KEYS}


def total_tokens(u):
    return sum((u or {}).get(k, 0) for k in TOKEN_KEYS)


def weighted_tokens(u):
    """Cost-weighted: cache reads at 0.1×, cache writes at 1.25×, output at 5× (relative to input)."""
    u = u or {}
    return int(u.get("input", 0) + 5 * u.get("output", 0) + 0.1 * u.get("cache_read", 0)
               + 1.25 * u.get("cache_write", 0))


# ---------------------------------------------------------------- dollars
# What the tokens would cost at the API's list prices (USD per million tokens, November 2026). With a Claude
# subscription nothing is charged; the figure makes spend comparable across models. Cache writes at the 5-minute
# rate (1.25x input). A project can override any family in forge.yaml: pricing: {sonnet: {input: 2, ...}}.
PRICES = {
    "fable": {"input": 8.0, "output": 40.0, "cache_read": 0.20, "cache_write": 10.0},
    "mythos": {"input": 8.0, "output": 40.0, "cache_read": 0.20, "cache_write": 10.0},
    "opus": {"input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.0},
    "sonnet": {"input": 2.0, "output": 10.0, "cache_read": 0.10, "cache_write": 2.5},
    "haiku": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}
DEFAULT_ROLE_MODEL = {"agent": "sonnet", "draft": "sonnet", "review": "haiku", "chat": "sonnet"}


def family(model):
    m = str(model or "").lower()
    return next((f for f in PRICES if f in m), None)


def price(model, cfg=None):
    """$ per million tokens for a model alias (sonnet) or id (claude-sonnet-5-5); unknown models count as Sonnet."""
    cfg = cfg if cfg is not None else (config() if os.path.exists(p("forge.yaml")) else {})
    ident = (cfg.get("models") or {}).get(model, model)
    fam = family(ident) or family(model) or "sonnet"
    over = (cfg.get("pricing") or {})
    return {**PRICES[fam], **(over.get(fam) or {}), **(over.get(str(ident)) or {})}


def role_model(role, cfg=None):
    cfg = cfg if cfg is not None else config()
    return ((cfg.get("defaults") or {}).get(role) or {}).get("model") or DEFAULT_ROLE_MODEL.get(role, "sonnet")


def cost_of(u, model, cfg=None):
    """Dollars for one usage block run on `model`."""
    if not u:
        return 0.0
    pr = price(model, cfg)
    return sum((u.get(k) or 0) * pr[k] for k in TOKEN_KEYS) / 1e6


def usd(x):
    return round(x or 0.0, 4)


def run_cost(run, cfg=None):
    """Dollars of one run: each agent loop at its own model, review checks at theirs."""
    cfg = cfg if cfg is not None else config()
    model_of, total = {}, 0.0
    for e in events(run):
        if e["kind"] == "agent_started":
            model_of[e.get("agent")] = e.get("model")
        if e.get("usage"):
            m = e.get("model") or (model_of.get(e.get("agent")) if e["kind"] == "agent_finished" else None) \
                or role_model("review" if e["kind"] == "check_result" else "agent", cfg)
            total += cost_of(e["usage"], m, cfg)
        elif e.get("tokens") and e["kind"] in ("agent_finished", "validator_result"):
            total += cost_of({"input": e["tokens"]}, role_model("agent", cfg), cfg)
    return total


def part_cost(kind, u, cfg=None):
    """An iteration's own calls (it.tokens): the draft runs on the draft model, reviews and explanations on the review one."""
    return cost_of(u, role_model("draft" if kind == "draft" else "review", cfg), cfg)


def note_cost(n, cfg=None):
    return n.get("usd") if n.get("usd") is not None else cost_of(n.get("usage"), n.get("model") or role_model("chat", cfg), cfg)


def iteration_cost(iid, cfg=None):
    cfg = cfg if cfg is not None else config()
    it = get(iid, {})
    total = sum(run_cost(r, cfg) for r in it.get("runs") or [] if os.path.isdir(p("runs", r)))
    total += sum(part_cost(k, u, cfg) for k, u in (it.get("tokens") or {}).items())
    total += sum(note_cost(n, cfg) for n in entities("notes").values() if n.get("iteration") == iid)
    return total


def version_cost(vid, cfg=None):
    cfg = cfg if cfg is not None else config()
    v = get(vid, {})
    total = sum(iteration_cost(i, cfg) for i in v.get("iterations") or [])
    total += sum(note_cost(n, cfg) for n in entities("notes").values() if n.get("version") == vid and not n.get("iteration"))
    return total


def budget_usd(cfg=None):
    """Budgets in dollars. Older ledgers kept them in cost-weighted tokens (input-equivalent): read those at the
    agent model's input price until they are saved again in dollars."""
    cfg = cfg if cfg is not None else config()
    b = cfg.get("budget") or {}
    rate = price(role_model("agent", cfg), cfg)["input"] / 1e6
    conv = lambda new, old: b.get(new) if b.get(new) is not None else (round(b[old] * rate, 2) if b.get(old) else None)
    r = cfg.get("runner") or {}
    return {"per_iteration": conv("usd_per_iteration", "per_iteration"), "per_version": conv("usd_per_version", "per_version"),
            "block_cap": r.get("usd_block_cap") if r.get("usd_block_cap") is not None
            else (round(r["block_token_cap"] * rate, 2) if r.get("block_token_cap") else None)}


def version_budget_usd(v, cfg=None):
    vb = (v or {}).get("budget") or {}
    if vb.get("usd") is not None:
        return vb["usd"]
    if vb.get("max_tokens"):  # v1-era version budget in tokens
        return round(vb["max_tokens"] * price(role_model("agent", cfg), cfg)["input"] / 1e6, 2)
    return budget_usd(cfg)["per_version"]


def convert_budget_to_usd():
    """Write the dollar budgets once, so forge.yaml says what the board shows. Returns True if it changed."""
    cfg = config()
    b, r = cfg.get("budget") or {}, cfg.get("runner") or {}
    if not ({"per_iteration", "per_version"} & set(b) or "block_token_cap" in r):
        return False
    u = budget_usd(cfg)
    for k in ("per_iteration", "per_version"):
        b.pop(k, None)
    b["usd_per_iteration"], b["usd_per_version"] = u["per_iteration"], u["per_version"]
    r.pop("block_token_cap", None)
    r["usd_block_cap"] = u["block_cap"]
    cfg["budget"], cfg["runner"] = b, r
    save_config(cfg)
    if ledger_is_repo():
        ledger_commit(f"Budget in dollars (API prices): iteration ${u['per_iteration']}, version ${u['per_version']}, "
                      f"per loop ${u['block_cap']}")
    return True


def run_usage(run):
    """Tokens of one run, from its events (legacy `tokens` integers count as input)."""
    total = {}
    for e in events(run):
        if e.get("usage"):
            total = add_usage(total, e["usage"])
        elif e.get("tokens") and e["kind"] in ("agent_finished", "validator_result"):
            total = add_usage(total, {"input": e["tokens"]})
    return total


def iteration_usage(iid):
    it = get(iid, {})
    u = {}
    for run in it.get("runs") or []:
        if os.path.isdir(p("runs", run)):
            u = add_usage(u, run_usage(run))
    for part in (it.get("tokens") or {}).values():
        u = add_usage(u, part)
    for n in entities("notes").values():
        if n.get("iteration") == iid:
            u = add_usage(u, n.get("usage"))
    return u


def version_usage(vid):
    v = get(vid, {})
    u = {}
    for iid in v.get("iterations") or []:
        u = add_usage(u, iteration_usage(iid))
    for n in entities("notes").values():
        if n.get("version") == vid and not n.get("iteration"):
            u = add_usage(u, n.get("usage"))
    return u


def runs_meta():
    out = []
    for ry in sorted(glob.glob(p("runs", "RUN-*", "run.yaml")), reverse=True):
        out.append(load_yaml(ry))
    return out


def withdraw_decision(did, reason, by="user"):
    """A decision that no longer applies: kept in the record with why, never deleted, and no longer pending."""
    d = get(did)
    if d.get("status") in ("withdrawn", "superseded"):
        raise ForgeError(f"{did} is already {d['status']}")
    if not (reason or "").strip():
        raise ForgeError("say why it no longer applies")
    d.setdefault("history", []).append({k: d.get(k) for k in ("status", "chosen", "rationale", "decided_by", "date")})
    d.update({"status": "withdrawn", "withdrawn": {"reason": reason.strip(), "by": by, "date": today()}})
    save(d)
    ledger_commit(f"{did} withdrawn: {reason.strip()[:80]}")
    return d


def close_issue(xid, reason, by="user"):
    """An issue that will not be fixed (not a defect, or no longer wanted): kept with why, no longer waiting."""
    x = get(xid)
    if x.get("status") in ("fixed", "wontfix"):
        raise ForgeError(f"{xid} is already {x['status']}")
    if not (reason or "").strip():
        raise ForgeError("say why it is closed")
    x.update({"status": "wontfix", "closed": {"reason": reason.strip(), "by": by, "date": today()}})
    save(x)
    ledger_commit(f"{xid} closed: {reason.strip()[:80]}")
    return x


def note_decision(d):
    """After the user decides: if the iteration's requirements and design were drafted for another option, they are
    out of date until a redraft (which keeps the user's answers). Called by every place that records a decision."""
    if d.get("kind") != "user" or not d.get("assumed") or not d.get("iteration"):
        return
    it = get(d["iteration"], {})
    if it.get("step") not in ("spec", "design"):
        return
    pend = [x for x in it.get("redraft_for") or [] if x != d["id"]]
    if d.get("status") == "decided" and d.get("chosen") != d["assumed"]:
        pend.append(d["id"])
    if pend:
        it["redraft_for"] = pend
    else:
        it.pop("redraft_for", None)
    save(it)


def confirm_issue(xid, by="user"):
    """The user saw it gone in the accepted build."""
    x = get(xid)
    if x.get("status") not in ("unconfirmed", "planned"):
        raise ForgeError(f"{xid} is {x.get('status')}, not waiting for your confirmation")
    x.update({"status": "fixed", "confirmed": {"by": by, "date": today()}})
    save(x)
    ledger_commit(f"{xid} confirmed fixed by the user")
    return x


def reopen_issue(xid, text, by="user"):
    """It still happens after the iteration that was meant to fix it: it waits for a new fix, and that attempt is kept
    so the next draft knows what was already tried."""
    x = get(xid)
    if x.get("status") not in ("fixed", "unconfirmed", "wontfix"):
        raise ForgeError(f"{xid} is {x.get('status')}: it is still waiting for a fix")
    if not (text or "").strip():
        raise ForgeError("say what still happens")
    x.setdefault("attempts", []).append({"iteration": x.get("fixed_by"), "status": x.get("status"),
                                         "still": text.strip(), "date": today(), "by": by})
    x.update({"status": "open", "fixed_by": None})
    x.pop("closed", None)
    x.pop("confirmed", None)
    save(x)
    ledger_commit(f"{xid} reopened: {text.strip()[:80]}")
    return x


def pending_builds(version=None):
    """Iterations built and waiting for the user's validation, oldest first: their code lives only in the
    run's integration branch until accepted. Each new build of the version is stacked on the last one."""
    version = version or config().get("current_version")
    out = []
    for vid in [version]:
        for iid in (get(vid, {}) or {}).get("iterations") or []:
            it = get(iid, {})
            if it.get("step") != "validate" or not it.get("runs"):
                continue
            run = it["runs"][-1]
            ry = os.path.join(run_dir(run), "run.yaml")
            meta = load_yaml(ry) if os.path.exists(ry) else {}
            integ = meta.get("integration") or {}
            if meta.get("result") != "pass" or not integ.get("branch"):
                continue
            out.append({"iteration": iid, "title": it.get("title"), "run": run, "branch": integ["branch"],
                        "worktree": integ.get("worktree"), "commit": (meta.get("commits") or {}).get("end"),
                        "stacked_on": meta.get("stacked_on") or [], "started": meta.get("started") or "",
                        "simulated": simulated_services(meta)})
    return sorted(out, key=lambda x: x["run"])


HOST_RE = re.compile(r"https?://([a-z0-9.-]+\.[a-z]{2,})", re.I)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "example.com", "example.org", "test", "invalid")


def simulated_services(meta):
    """Outside services a build depends on, which its automated tests cannot prove (they run offline or with
    stand-ins): what the test writer reported, plus every outside address in the files the run changed
    (deterministic, so it also works for runs whose writer did not report it)."""
    out = []
    rdir = os.path.join(run_dir(meta["id"]), "results")
    for f in sorted(glob.glob(os.path.join(rdir, "*.report.yaml"))):
        for x in load_yaml(f).get("simulated") or []:
            if str(x).strip() and str(x).strip() not in out:
                out.append(str(x).strip())
    wt = (meta.get("integration") or {}).get("worktree")
    base, end = (meta.get("commits") or {}).get("base"), (meta.get("commits") or {}).get("end")
    if wt and base and end and os.path.isdir(wt):
        hosts = []
        for f in (git("diff", "--name-only", base, end, cwd=wt) or "").splitlines():
            fp = os.path.join(wt, f)
            if not os.path.isfile(fp) or os.path.getsize(fp) > 200_000 or ".min." in f:
                continue  # vendored libraries and data files carry unrelated addresses
            for h in HOST_RE.findall(open(fp, errors="replace").read()):
                h = h.lower()
                if not h.endswith(LOCAL_HOSTS) and not h.endswith((".test", ".invalid", ".local")) and h not in hosts:
                    hosts.append(h)
        known = " ".join(out).lower()
        out += [f"{h} (used by this build)" for h in hosts if h not in known]
    return out


def code_root():
    """Where the latest code is: the newest build waiting for validation (it includes the earlier ones it was
    stacked on), else the product folder. Drafts and the chat read it so they see work not yet accepted."""
    pend = pending_builds()
    wt = pend[-1]["worktree"] if pend else None
    return wt if wt and os.path.isdir(wt) else "."


def accepted_warnings():
    """Warnings the user accepted (and that haven't expired), as tool_id+file keys."""
    out = []
    cur = (get(config().get("current_version"), {}) or {}).get("label")
    for d in entities("decisions").values():
        if d.get("kind") != "warning" or d.get("status") != "decided" or d.get("chosen") != "accept":
            continue
        exp = d.get("expires")
        if exp and cur and _label_key(cur) >= _label_key(str(exp)):
            continue
        w = d.get("warning") or {}
        out.append({"id": d["id"], "tool_id": w.get("tool_id"), "file": w.get("file")})
    return out


def _label_key(label):
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", str(label)))


def warning_key(w):
    return f"{w.get('tool_id')}|{os.path.basename(str(w.get('file') or ''))}"


def current_iteration(vid=None):
    vid = vid or config().get("current_version")
    v = get(vid, {})
    its = [get(i, {}) for i in v.get("iterations") or []]
    for it in its:
        if it.get("step") not in ("done", "dropped"):
            return it
    return its[-1] if its else None


def last_events(run, kinds):
    return [e for e in events(run) if e["kind"] in kinds]


def run_state(run):
    """running / waiting / finished, from run.yaml and its events."""
    meta = load_yaml(os.path.join(run_dir(run), "run.yaml"))
    if meta.get("result") not in (None, "running"):
        return meta.get("result")
    ev = events(run)
    last_wait = max((i for i, e in enumerate(ev) if e["kind"] == "waiting_on_user"), default=-1)
    last_start = max((i for i, e in enumerate(ev) if e["kind"] in ("runner_started", "runner_resumed")), default=-1)
    pid = meta.get("runner_pid")
    if last_wait > last_start and not (pid and _alive(pid)):
        return "waiting"
    if pid and _alive(pid):
        return "running"
    return "stopped"


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def pending_actions():
    """Everything waiting on the user, derived from the ledger (never stored)."""
    out = []
    cfg = config()
    vid = cfg.get("current_version")
    for did, d in entities("decisions").items():
        if d.get("status") == "open" and d.get("kind") in ("user", "warning"):
            out.append({"kind": "decision" if d["kind"] == "user" else "warning", "ref": did,
                        "text": d.get("title"), "action": "decide"})
    for iid, it in entities("iterations").items():
        if it.get("version") != vid or it.get("legacy"):
            continue
        step = it.get("step")
        if step == "design" and it.get("design"):
            out.append({"kind": "approval", "ref": iid, "text": f"Review and approve the design of {iid}: {it.get('title')}",
                        "action": "approve"})
        elif step == "validate":
            out.append({"kind": "validation", "ref": iid, "text": f"Try {iid} ({it.get('title')}) and accept it or report a problem",
                        "action": "validate"})
        for x in it.get("test_changes") or []:
            if x.get("status") == "pending":
                out.append({"kind": "test_change", "ref": iid, "id": x["id"], "agent": x.get("agent"), "file": x.get("file"),
                            "test": x.get("test"), "why": x.get("why"), "old": x.get("old"), "new": x.get("new"),
                            "text": f"{x.get('agent')} asks to change {x.get('test') or x.get('file')}: {x.get('why')}",
                            "action": "test_change"})
        for q in it.get("questions") or []:
            if not q.get("answer"):
                out.append({"kind": "question", "ref": iid, "id": q.get("id"), "text": f"{q.get('agent')}: {q.get('text')}",
                            "action": "answer"})
        for run in it.get("runs") or []:
            if os.path.isdir(p("runs", run)) and run_state(run) == "waiting":
                w = [e for e in events(run) if e["kind"] == "waiting_on_user"][-1]
                if w.get("reason") not in ("question", "warning"):
                    out.append({"kind": w.get("reason", "run"), "ref": run, "text": w.get("message", "The run is waiting"),
                                "action": "resume"})
    for iid, it in entities("iterations").items():
        asked = [get(x, {}) for x in it.get("asked_first") or []]
        if asked and it.get("step") == "spec" and all(x.get("status") == "decided" for x in asked):
            out.append({"kind": "draft", "ref": iid, "action": "draft",
                        "text": f"You answered {', '.join(x['id'] for x in asked)}: Claude can draft {iid} now"})
        if it.get("redraft_for") and it.get("step") in ("spec", "design"):
            out.append({"kind": "redraft", "ref": iid, "decisions": it["redraft_for"], "action": "redraft",
                        "text": f"The requirements and design were drafted before you decided {', '.join(it['redraft_for'])} "
                                f"differently: redraft (your decisions are kept)"})
    for xid, x in entities("issues").items():
        if x.get("status") == "open":
            out.append({"kind": "issue", "ref": xid, "text": x.get("text"), "action": "plan"})
        elif x.get("status") == "unconfirmed":
            out.append({"kind": "confirm_issue", "ref": xid, "text": x.get("text"), "fixed_by": x.get("fixed_by"),
                        "action": "confirm"})
    return out


def status_info(vid=None):
    cfg = config()
    vid = vid or cfg.get("current_version")
    v = get(vid, {})
    its = [get(i, {}) for i in v.get("iterations") or []]
    cur = current_iteration(vid)
    steps = {}
    for it in its:
        steps[it.get("step")] = steps.get(it.get("step"), 0) + 1
    u_v = version_usage(vid)
    u_i = iteration_usage(cur["id"]) if cur else {}
    budget = cfg.get("budget") or {}
    last_run = None
    for r in runs_meta():
        if r.get("version") == vid or (cur and r.get("iteration") == cur.get("id")):
            last_run = r
            break
    actions = pending_actions()
    if actions:
        nxt = actions[0]["text"]
    elif not cur:
        nxt = "describe the first feature: `forge.py it new \"…\"`"
    elif cur.get("step") == "spec":
        nxt = f"draft {cur['id']}: `forge.py it draft {cur['id']}`"
    elif cur.get("step") == "build":
        nxt = f"{cur['id']} is being built"
    elif cur.get("step") == "review":
        nxt = f"technical review of {cur['id']}: `forge.py it review {cur['id']}`"
    else:
        nxt = "nothing waiting on you"
    return {"project": cfg.get("project"), "kit": (cfg.get("kit") or {}).get("name"),
            "version": vid, "label": v.get("label"), "version_name": v.get("name"), "version_status": v.get("status"),
            "iterations": len(its), "steps": steps, "current": cur and {k: cur.get(k) for k in ("id", "title", "step")},
            "usage": {"iteration": u_i, "version": u_v, "iteration_total": total_tokens(u_i),
                      "version_total": total_tokens(u_v), "iteration_weighted": weighted_tokens(u_i),
                      "version_weighted": weighted_tokens(u_v),
                      "iteration_usd": usd(iteration_cost(cur["id"], cfg)) if cur else 0.0,
                      "version_usd": usd(version_cost(vid, cfg)),
                      "usd_per_iteration": budget_usd(cfg)["per_iteration"], "usd_per_version": version_budget_usd(v, cfg),
                      "usd_block_cap": budget_usd(cfg)["block_cap"]},
            "last_run": last_run, "actions": actions, "next": nxt, "depth": depth_for()}
