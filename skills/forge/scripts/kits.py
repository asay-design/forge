"""Kits: what Forge knows about one kind of project (web, FPGA, Unity, Blender, …).

A kit is a folder with kit.yaml plus the scripts that run its checks and read their
results. Forge looks for kits in ~/.forge/kits/ (yours) and then in the skill's kits/,
and copies the chosen one into .forge/kit/<name>/ (pinned), which is the only copy
runs use. Checks run without any model: they cost no tokens.
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import ledger as L
from ledger import ForgeError

SKILL_KITS = os.path.join(L.SKILL_DIR, "kits")
LIB = "_lib"


def user_kits():
    return os.path.join(L.forge_home(), "kits")


def project_kits():
    return L.p("kit")


def sources():
    """Kits available to copy: {name: folder}, user kits first."""
    out = {}
    for base in (SKILL_KITS, user_kits()):
        for d in sorted(glob.glob(os.path.join(base, "*", "kit.yaml"))):
            name = os.path.basename(os.path.dirname(d))
            if name != LIB:
                out[name] = os.path.dirname(d)
    return out


def dir_sha(folder):
    h = hashlib.sha256()
    for f in sorted(glob.glob(os.path.join(folder, "**", "*"), recursive=True)):
        if os.path.isfile(f) and "__pycache__" not in f:
            h.update(os.path.relpath(f, folder).encode())
            with open(f, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()[:16]


def _lib_source(src):
    for cand in (os.path.join(os.path.dirname(src), LIB), os.path.join(SKILL_KITS, LIB)):
        if os.path.isdir(cand):
            return cand
    return None


def use(name):
    """Copy a kit into the project and pin it."""
    src = sources().get(name)
    if not src:
        raise ForgeError(f"no kit '{name}' (available: {', '.join(sorted(sources())) or 'none'})")
    dst = os.path.join(project_kits(), name)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    lib = _lib_source(src)
    if lib:
        if os.path.isdir(os.path.join(project_kits(), LIB)):
            shutil.rmtree(os.path.join(project_kits(), LIB))
        shutil.copytree(lib, os.path.join(project_kits(), LIB), ignore=shutil.ignore_patterns("__pycache__"))
    meta = L.load_yaml(os.path.join(dst, "kit.yaml"))
    cfg = L.config()
    old = cfg.get("kit") or {}
    cfg["kit"] = {"name": name, "version": str(meta.get("version")), "sha": dir_sha(src), "area": meta.get("area"),
                  "settings": old.get("settings") or {} if old.get("name") == name else {}}
    L.save_config(cfg)
    return cfg["kit"]


def pinned():
    k = (L.config().get("kit") or {})
    return k if k.get("name") else None


def kit_dir():
    k = pinned()
    if not k:
        raise ForgeError("this project has no kit yet: `forge.py kit use <name>` (see `forge.py kit list`)")
    d = os.path.join(project_kits(), k["name"])
    if not os.path.isdir(d):
        raise ForgeError(f"kit {k['name']} is pinned but .forge/kit/{k['name']}/ is missing: `forge.py kit use {k['name']}`")
    return d


def load():
    """The pinned kit, with the project's settings merged over the kit's defaults."""
    d = kit_dir()
    kit = L.load_yaml(os.path.join(d, "kit.yaml"))
    settings = dict(kit.get("settings") or {})
    settings.update((pinned() or {}).get("settings") or {})
    kit["settings"] = settings
    kit["dir"] = os.path.abspath(d)
    return kit


def check_names():
    try:
        return set((load().get("checks") or {}).keys())
    except ForgeError:
        return None


def upgrade_info():
    k = pinned()
    if not k:
        return None
    src = sources().get(k["name"])
    if not src:
        return {"name": k["name"], "pinned": k.get("version"), "available": None, "changed": False}
    meta = L.load_yaml(os.path.join(src, "kit.yaml"))
    sha = dir_sha(src)
    return {"name": k["name"], "pinned": k.get("version"), "available": str(meta.get("version")),
            "changed": sha != k.get("sha"), "source": src}


def diff_files(a, b):
    def files(root):
        return {os.path.relpath(f, root): f for f in glob.glob(os.path.join(root, "**", "*"), recursive=True)
                if os.path.isfile(f) and "__pycache__" not in f}
    fa, fb = files(a), files(b)
    out = []
    for rel in sorted(set(fa) | set(fb)):
        if rel not in fa:
            out.append(f"+ {rel}")
        elif rel not in fb:
            out.append(f"- {rel}")
        elif open(fa[rel], "rb").read() != open(fb[rel], "rb").read():
            out.append(f"~ {rel}")
    return out


# ---------------------------------------------------------------- tools and commands
def tool(name, kit, root):
    """Resolve a tool the kit names: project override, then the kit's candidates (relative, absolute glob, PATH)."""
    cands = list(((L.config().get("tools") or {}).get(name) or []))
    cands += list((kit.get("tools") or {}).get(name) or [])
    for c in cands:
        c = os.path.expanduser(str(c))
        if os.path.isabs(c):
            hits = sorted(glob.glob(c), reverse=True)
            if hits and os.access(hits[0], os.X_OK):
                return hits[0]
        elif "/" in c:
            # an agent's worktree has no untracked environment (.venv): fall back to the project folder's
            for base in (root, os.path.dirname(os.path.abspath(L.F))):
                path = os.path.join(base, c)
                if os.path.exists(path):
                    return os.path.abspath(path)
        else:
            w = shutil.which(c)
            if w:
                return w
    return None


def expand(argv, ctx, kit, root):
    """Fill {root} {out} {kit} {python} {settings.x} and {<tool>} placeholders."""
    out = []
    for arg in argv:
        arg = str(arg)
        if arg.startswith("{settings.") and arg.endswith("}") and arg.count("{") == 1:
            v = kit["settings"].get(arg[10:-1])
            out.extend([str(x) for x in v] if isinstance(v, list) else ([] if v in (None, "") else [str(v)]))
            continue
        for k, v in ctx.items():
            arg = arg.replace("{" + k + "}", str(v))
        for k, v in kit["settings"].items():
            if not isinstance(v, (list, dict)):
                arg = arg.replace("{settings." + k + "}", str(v))
        while "{" in arg and "}" in arg[arg.index("{"):]:
            name = arg[arg.index("{") + 1:arg.index("}", arg.index("{"))]
            if not name.replace("_", "").replace("-", "").isalnum():
                break
            t = tool(name, kit, root)
            if not t:
                raise ForgeError(f"kit {kit['name']}: tool '{name}' not found (set tools.{name} in .forge/forge.yaml)")
            arg = arg.replace("{" + name + "}", t)
        out.append(arg)
    return out


def try_plan(kit, root, port):
    """How Try it starts the build in `root`: (argv, url or None). The first `try.commands` entry that applies wins:
    `setting` (a non-empty kit setting holding the project's own command), `file` (exists in the build)."""
    import shlex
    t = kit.get("try") or {}
    ctx = {"root": os.path.abspath(root), "port": port, "kit": kit.get("dir", "")}
    for c in t.get("commands") or []:
        if c.get("file") and not os.path.exists(os.path.join(root, c["file"])):
            continue
        cmd = c.get("command")
        if c.get("setting"):
            val = (kit.get("settings") or {}).get(c["setting"])
            if val in (None, ""):
                continue
            if not cmd:
                cmd = shlex.split(str(val))
        if not cmd:
            continue
        argv = expand(cmd if isinstance(cmd, list) else shlex.split(cmd), ctx, kit, root)
        url = t.get("url")
        return argv, (url.replace("{port}", str(port)) if url else None)
    raise ForgeError(f"kit {kit['name']} does not know how to start this build"
                     + (f" (set kit setting `serve`, e.g. \"python app.py {{port}}\")" if kit.get("name") == "web" else ""))


def run_check(name, root, out_dir, kit=None, timeout=None, log_cb=None):
    """Run one kit check on a folder. Returns the normalised result plus run facts. No tokens."""
    kit = kit or load()
    spec = (kit.get("checks") or {}).get(name)
    if not spec:
        raise ForgeError(f"kit {kit['name']} has no check '{name}'")
    root = os.path.abspath(root)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    declared = "python" in (kit.get("tools") or {}) or "python" in ((L.config().get("tools") or {}))
    ctx = {"root": root, "out": out_dir, "kit": kit["dir"], "lib": os.path.join(os.path.dirname(kit["dir"]), LIB),
           # the project's Python when the kit names one (web: its .venv), else the one running Forge
           "python": (tool("python", kit, root) if declared else None) or sys.executable}
    settings_file = os.path.join(out_dir, "settings.json")
    with open(settings_file, "w", encoding="utf-8") as fh:
        json.dump(kit["settings"], fh)
    ctx["settings_file"] = settings_file
    log_path = os.path.join(out_dir, f"{name}.log")
    media_dir = os.path.join(out_dir, "media")  # checks may save screenshots or renders here for the user to see
    os.makedirs(media_dir, exist_ok=True)
    t0 = time.time()
    res = None
    exit_code = None
    try:
        argv = expand(spec["command"], ctx, kit, root)
        with open(log_path, "w", encoding="utf-8") as log:
            log.write("$ " + " ".join(argv) + "\n")
            log.flush()
            proc = subprocess.run(argv, cwd=root, stdout=log, stderr=subprocess.STDOUT, text=True,
                                  timeout=timeout or spec.get("timeout") or 1800,
                                  env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "FORGE_MEDIA_DIR": media_dir,
                                       **{k: str(v) for k, v in (spec.get("env") or {}).items()}})
            exit_code = proc.returncode
    except subprocess.TimeoutExpired:
        res = {"tests": [], "metrics": {}, "warnings": [], "media": [],
               "errors": [f"{name}: timed out after {timeout or spec.get('timeout') or 1800}s"]}
    except ForgeError as e:
        res = {"tests": [], "metrics": {}, "warnings": [], "media": [], "errors": [str(e)]}
    except OSError as e:
        res = {"tests": [], "metrics": {}, "warnings": [], "media": [], "errors": [f"{name}: could not start ({e})"]}
    if res is None:
        reader = spec.get("reader")
        if reader:
            rpath = os.path.join(kit["dir"], reader) if not reader.startswith(LIB + "/") else \
                os.path.join(os.path.dirname(kit["dir"]), reader)
            settings = dict(kit["settings"])
            settings.update(spec.get("reader_settings") or {})
            r = subprocess.run([sys.executable, rpath, "--out", out_dir, "--root", root, "--log", log_path,
                                "--settings", json.dumps(settings)], capture_output=True, text=True, cwd=root)
            try:
                res = json.loads(r.stdout)
            except ValueError:
                res = {"tests": [], "metrics": {}, "warnings": [], "media": [],
                       "errors": [f"{name}: reader {reader} failed: {(r.stderr or r.stdout).strip()[-400:]}"]}
        else:
            res = {"tests": [], "metrics": {}, "warnings": [], "media": [], "errors": []}
        ok_exit = spec.get("ok_exit", [0])
        if exit_code not in ok_exit and not res.get("tests"):
            res.setdefault("errors", []).append(f"{name}: exited with {exit_code} (see {os.path.basename(log_path)})")
    shots = sorted(f for f in os.listdir(media_dir) if f.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")))[:MAX_MEDIA]
    res["media"] = list(dict.fromkeys((res.get("media") or []) + [f"media/{f}" for f in shots]))
    for t in res.get("tests") or []:
        t["criterion"] = t.get("criterion") or _criterion(t.get("id"))
        t["check"] = name
    for w in res.get("warnings") or []:
        w["check"] = name
    failed = [t for t in res.get("tests") or [] if t["status"] in ("failed", "error")]
    res["check"] = {"name": name, "exit": exit_code, "duration_s": round(time.time() - t0, 1),
                    "ok": not failed and not res.get("errors"), "log": os.path.relpath(log_path, out_dir)}
    return res


MAX_MEDIA = 12


def _criterion(test_id):
    sys.path.insert(0, os.path.join(SKILL_KITS, LIB))
    import result as R
    return R.criterion_of(test_id)


def run_checks(names, root, out_dir, kit=None):
    """Run several checks and merge them: tests, metrics, warnings, media, per-criterion verdicts."""
    kit = kit or load()
    merged = {"checks": [], "tests": [], "metrics": {}, "warnings": [], "media": [], "errors": []}
    for n in names:
        r = run_check(n, root, os.path.join(out_dir, n), kit)
        merged["checks"].append(r["check"])
        merged["tests"] += r.get("tests") or []
        merged["metrics"].update({f"{n}.{k}" if k in merged["metrics"] else k: v
                                  for k, v in (r.get("metrics") or {}).items()})
        merged["warnings"] += r.get("warnings") or []
        merged["media"] += [os.path.join(n, m) for m in r.get("media") or []]
        merged["errors"] += r.get("errors") or []
    merged["criteria"] = criteria_verdicts(merged["tests"])
    return merged


def criteria_verdicts(tests):
    out = {}
    for t in tests:
        c = t.get("criterion")
        if not c:
            continue
        bad = t["status"] in ("failed", "error")
        if bad:
            out[c] = "failed"
        elif out.get(c) != "failed" and t["status"] == "passed":
            out[c] = "passed"
    return out


def new_warnings(warnings):
    """Warnings that are not covered by a decision the user already made (accepted, not expired)."""
    accepted = {L.warning_key(a) for a in L.accepted_warnings()}
    seen, out = set(), []
    for w in warnings or []:
        k = L.warning_key(w)
        if k in accepted or k in seen:
            continue
        seen.add(k)
        out.append(w)
    return out


# ---------------------------------------------------------------- CLI
def cmd_kit(a):
    L.need_ledger()
    if a.sub == "list":
        cur = pinned()
        for name, src in sorted(sources().items()):
            meta = L.load_yaml(os.path.join(src, "kit.yaml"))
            mark = " (this project)" if cur and cur["name"] == name else ""
            print(f"{name} {meta.get('version')}{mark} · {meta.get('description', '')}")
        return
    if a.sub == "use":
        k = use(a.name)
        L.ledger_commit(f"Kit {a.name} {k['version']} pinned")
        print(f"kit {a.name} {k['version']} copied to .forge/kit/{a.name}/ and pinned ({k['sha']})")
        return
    if a.sub == "show":
        kit = load()
        if a.json:
            print(json.dumps(kit, indent=1, ensure_ascii=False, default=str))
            return
        print(f"{kit['name']} {kit.get('version')} · {kit.get('description', '')}")
        for n, c in (kit.get("checks") or {}).items():
            print(f"- check {n}: {c.get('description', '')}")
        for n in (kit.get("pipelines") or {}):
            print(f"- pipeline template {n}: {kit['pipelines'][n].get('description', '')}")
        print("- always yours to decide: " + "; ".join(kit.get("user_decisions") or []))
        print("- needs your OK first: " + "; ".join(kit.get("needs_approval") or []))
        return
    if a.sub == "upgrade":
        info = upgrade_info()
        if not info or not info.get("source"):
            raise ForgeError("no source for the pinned kit")
        if not info["changed"]:
            print(f"kit {info['name']} is up to date ({info['pinned']})")
            return
        changes = diff_files(kit_dir(), info["source"])
        print(f"kit {info['name']}: pinned {info['pinned']}, available {info['available']}")
        for c in changes:
            print(f"  {c}")
        if a.apply:
            use(info["name"])
            L.ledger_commit(f"Kit {info['name']} upgraded {info['pinned']} → {info['available']}")
            print("upgraded")
        else:
            print("dry run; add --apply to upgrade")
        return
    if a.sub == "check":
        names = a.names or list((load().get("checks") or {}).keys())
        res = run_checks(names, a.root, a.out or os.path.join(L.p("runs", "_manual"), L.now().replace(":", "")))
        if a.json:
            print(json.dumps(res, indent=1, ensure_ascii=False))
            return
        for c in res["checks"]:
            print(f"{'🟢' if c['ok'] else '🔴'} {c['name']} · {c['duration_s']}s · exit {c['exit']}")
        for t in res["tests"]:
            if t["status"] != "passed":
                print(f"  ✗ {t['id']}: {t['message'][:120]}")
        print(f"tests {sum(t['status'] == 'passed' for t in res['tests'])}/{len(res['tests'])} passed · "
              f"{len(res['warnings'])} warning(s) ({len(new_warnings(res['warnings']))} new) · "
              f"criteria {json.dumps(res['criteria'])}")
        for e in res["errors"]:
            print(f"  ! {e}")


def register(sub):
    k = sub.add_parser("kit", help="project kits: list, use, show, upgrade, check").add_subparsers(dest="sub", required=True)
    s = k.add_parser("list")
    s.set_defaults(fn=cmd_kit)
    s = k.add_parser("use")
    s.add_argument("name")
    s.set_defaults(fn=cmd_kit)
    s = k.add_parser("show")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_kit)
    s = k.add_parser("upgrade")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_kit)
    s = k.add_parser("check", help="run kit checks on a folder now (no tokens)")
    s.add_argument("names", nargs="*")
    s.add_argument("--root", default=".")
    s.add_argument("--out")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_kit)
