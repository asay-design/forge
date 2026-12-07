"""The deterministic runner: builds an iteration by walking its pipeline.

No chat session is involved. The runner starts each agent as a headless `claude -p`
in its own worktree, runs the kit's checks itself (no tokens), loops a builder with only
the tests that failed, and stops cleanly whenever the user has to decide something.
Everything it does is an event in runs/RUN-NNNN/events.jsonl, which is also all it
needs to resume after a crash.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

import ledger as L
from ledger import ForgeError

FORGE_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "forge.py")
ASSETS = os.path.join(L.SKILL_DIR, "assets")
JUNK = ("**/__pycache__/**", "**/*.pyc", ".pytest_cache/**", "**/.DS_Store")  # never committed from a worktree
LOCK = threading.RLock()


# ---------------------------------------------------------------- small helpers
def run_git(*args, cwd="."):
    ok, outp = L.git_ok(*args, cwd=cwd)
    if not ok:
        raise ForgeError(f"git {' '.join(args)} failed in {cwd}: {outp[-300:]}")
    return outp


def render(template, values):
    with open(os.path.join(ASSETS, template), encoding="utf-8") as fh:
        text = fh.read()
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", str(v if v is not None else ""))
    text = re.sub(r"\n{3,}", "\n\n", text)
    left = re.findall(r"\{\{(\w+)\}\}", text)
    if left:
        raise ForgeError(f"template {template}: unfilled {', '.join(left)}")
    return text


def last_json(text):
    """The agent's report: the last ```json block, or the last balanced {...} in the text."""
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", text or "", re.S)
    for b in reversed(blocks):
        try:
            return json.loads(b)
        except ValueError:
            continue
    depth, start, cands = 0, None, []
    for i, ch in enumerate(text or ""):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                cands.append(text[start:i + 1])
    for c in reversed(cands):
        try:
            return json.loads(c)
        except ValueError:
            continue
    return {}


def model_id(alias):
    return (L.config().get("models") or {}).get(alias, alias)


# ---------------------------------------------------------------- claude calls
def claude_once(prompt, model, effort, schema=None, system=None, tools="Read,Grep,Glob", cwd=".", session=None,
                resume=None, timeout=900):
    """One headless call that returns JSON. Used for drafts, reviews, explanations and chat answers."""
    cli = L.cli_command()
    if not cli:
        raise ForgeError("no `claude` command found (set FORGE_CLAUDE_CLI or chat.cli in .forge/forge.yaml)")
    args = cli + ["-p", "--model", model_id(model), "--effort", effort, "--output-format", "json",
                  "--strict-mcp-config", "--tools", tools]
    if schema:
        args += ["--json-schema", json.dumps(schema)]
    if system:
        args += ["--system-prompt", system]
    if resume:
        args += ["--resume", resume]
    elif session:
        args += ["--session-id", session]
    else:
        args += ["--no-session-persistence"]
    r = subprocess.run(args, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    try:
        res = json.loads(r.stdout or "{}")
    except ValueError:
        raise ForgeError(f"claude returned something unreadable: {(r.stdout or r.stderr)[-300:]}")
    if res.get("is_error") or r.returncode != 0:
        msg = res.get("result") or r.stderr.strip()[-300:] or "error"
        if "Not logged in" in str(msg):
            raise ForgeError("the claude command is not logged in: run `claude /login` once in a terminal")
        raise ForgeError(f"claude failed: {str(msg)[:300]}")
    data = res.get("structured_output")
    if data is None:
        data = last_json(res.get("result", ""))
    return data, L.usage_of(res.get("usage")), res.get("session_id")


def existing_tests(path, kit, limit=7000):
    """What tests exist already, so the test writer doesn't spend turns exploring: names, fixtures, conftest."""
    tdir = str((kit.get("settings") or {}).get("tests_path") or "tests")
    files = [f for f in (L.git("ls-files", "--", tdir, cwd=path) or "").splitlines() if f]
    if not files:
        return "(none yet)"
    out = []
    for f in files:
        fp = os.path.join(path, f)
        if not os.path.isfile(fp):
            continue
        text = open(fp, encoding="utf-8", errors="replace").read()
        if os.path.basename(f).startswith("conftest") and len(text) < 4000:
            out.append(f"{f}:\n```\n{text.strip()}\n```")
            continue
        names = re.findall(r"^\s*(?:async\s+)?(?:def|function)\s+(test_\w+|\w+Test\w*)", text, re.M)
        fixtures = re.findall(r"@pytest\.fixture[^\n]*\n\s*def\s+(\w+)", text)
        out.append(f"- {f} ({text.count(chr(10))} lines)" + (f"; fixtures: {', '.join(fixtures)}" if fixtures else "")
                   + (f"; tests: {', '.join(names)}" if names else ""))
    s = "\n".join(out)
    return s[:limit] + ("\n…" if len(s) > limit else "")


def describe_tool(name, inp):
    path = inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or ""
    if name == "Read":
        return f"read {path}"
    if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return f"edited {path}"
    if name == "Bash":
        return "ran " + str(inp.get("command", ""))[:90]
    if name in ("Grep", "Glob"):
        return f"searched {inp.get('pattern', '')}"[:90]
    return name


# ---------------------------------------------------------------- the run
class Run:
    def __init__(self, run_id):
        self.id = run_id
        self.dir = L.run_dir(run_id)
        self.meta = L.load_yaml(os.path.join(self.dir, "run.yaml"))
        self.pipe = L.load_yaml(os.path.join(self.dir, "pipeline.snapshot.yaml"))
        self.it = L.get(self.meta["iteration"])
        import kits
        self.kits = kits
        self.kit = kits.load()
        self.cfg = L.config()
        self.agents = {a["id"]: a for a in self.pipe.get("agents") or []}
        self.checks = [c for c in self.pipe.get("checks") or []]
        self.base = self.meta["commits"]["base"]
        self.wt_root = os.path.join(L.worktrees_root(), run_id)
        self.repo = os.path.abspath(".")
        self.stop_launching = False

    # -- events
    def emit(self, kind, **kw):
        with LOCK:
            return L.emit(self.id, kind, **kw)

    def events(self):
        return L.events(self.id)

    # -- state from events (so a resumed runner knows where it was)
    def agent_state(self):
        st = {a: {"state": "pending", "loops": 0, "session": None, "feedback": None, "failures": 0} for a in self.agents}
        for e in self.events():
            a = e.get("agent")
            if a not in st:
                continue
            k = e["kind"]
            if k == "agent_started":
                st[a]["loops"] = e.get("loop", st[a]["loops"])
                st[a]["session"] = e.get("session") or st[a]["session"]
                st[a]["state"] = "running"
            elif k == "agent_finished":
                st[a]["state"] = "checking"
            elif k == "agent_feedback":
                st[a]["feedback"] = e.get("feedback")
                st[a]["state"] = "pending"
                st[a]["failures"] += 1  # only loops judged failing count against max_loops, not questions
            elif k == "agent_done":
                st[a]["state"] = "done"
            elif k == "agent_failed":
                st[a]["state"] = "failed"
                st[a]["failure"] = e.get("reason")
            elif k == "agent_retry":
                st[a]["state"] = "pending"
                st[a]["feedback"] = e.get("feedback")
            elif k in ("agent_question", "test_change_requested"):
                st[a]["state"] = "blocked"
            elif k == "agent_unblocked":
                st[a]["state"] = "pending"
        for a, s in st.items():
            if s["state"] in ("running", "checking"):
                s["state"] = "pending"  # interrupted: run that loop again
                s["loops"] = max(0, s["loops"] - 1)
        return st

    # -- budget
    def budget_ok(self, role, model=None):
        """In dollars at API prices. Kit estimates are cost-weighted tokens (input-equivalent) of the block's model."""
        est_tok = int((self.kit.get("estimates") or {}).get(role, 50000))
        est = est_tok * L.price(model or L.role_model("agent", self.cfg), self.cfg)["input"] / 1e6
        bu = L.budget_usd(self.cfg)
        used_it = L.iteration_cost(self.it["id"], self.cfg)
        if bu["per_iteration"] and used_it + est > bu["per_iteration"]:
            return False, f"the next block ({role}, ~${est:.2f}) would take this iteration over its budget " \
                          f"(${used_it:.2f} of ${bu['per_iteration']:.2f} at API prices)"
        v = L.get(self.it["version"])
        cap = L.version_budget_usd(v, self.cfg)
        used_v = L.version_cost(self.it["version"], self.cfg)
        if cap and used_v + est > cap:
            return False, f"the next block (~${est:.2f}) would take version {v.get('label')} over its budget " \
                          f"(${used_v:.2f} of ${cap:.2f} at API prices)"
        return True, ""

    # -- worktrees
    def branch(self, aid):
        return f"forge/{self.id}/{aid}"

    def worktree(self, aid):
        path = os.path.join(self.wt_root, aid)
        if os.path.isdir(path):
            return path
        os.makedirs(self.wt_root, exist_ok=True)
        after = [x for x in self.agents[aid].get("after") or [] if x in self.agents]
        start = self.branch(after[0]) if after else self.base
        with LOCK:
            run_git("worktree", "add", "-q", "-b", self.branch(aid), path, start)
        for x in after[1:]:
            ok, outp = L.git_ok("-c", "user.name=Forge", "-c", "user.email=forge@localhost", "merge", "--no-edit",
                                "-q", self.branch(x), cwd=path)
            if not ok:
                L.git_ok("merge", "--abort", cwd=path)
                raise ForgeError(f"{aid}: could not combine the work of {', '.join(after)}: {outp[-200:]}")
        return path

    def junk(self):
        return list(JUNK) + list(self.kit.get("ignore") or [])

    def commit_all(self, path, message):
        """Commit the agent's work, leaving out generated files (caches, build folders) the kit lists."""
        L.git("add", "-A", "--", ".", *[f":(exclude,glob){g}" for g in self.junk()], cwd=path)
        if L.git("status", "--porcelain", cwd=path):
            L.git_ok("-c", "user.name=Forge", "-c", "user.email=forge@localhost", "commit", "-qm", message, cwd=path)
        return L.git("rev-parse", "HEAD", cwd=path)

    def forbidden(self, aid):
        """Builders may not touch what test writers own."""
        a = self.agents[aid]
        if a.get("role", "build") == "tests":
            return []
        return [g for b in self.agents.values() if b.get("role") == "tests" for g in b.get("owns") or []]

    def enforce_owns(self, aid, path, start):
        a = self.agents[aid]
        allow, deny = a.get("owns") or [], self.forbidden(aid)
        changed = [x for x in (L.git("diff", "--name-only", start, "HEAD", cwd=path) or "").splitlines()
                   if x and not L.matches(x, self.junk())]
        bad = [f for f in changed if (allow and not L.matches(f, allow)) or L.matches(f, deny)]
        if not bad:
            return []
        for f in bad:
            if L.git("cat-file", "-e", f"{start}:{f}", cwd=path) is not None:
                L.git("checkout", start, "--", f, cwd=path)
            else:
                L.git("rm", "-q", "-f", "--", f, cwd=path)
        self.commit_all(path, "Forge: undo changes outside this agent's files")
        self.emit("owns_violation", agent=aid, files=bad)
        return bad

    # -- prompts
    def guard_settings(self, aid, path):
        a = self.agents[aid]
        cmd = [sys.executable, FORGE_PY, "guard", "--root", path]
        for g in a.get("owns") or []:
            cmd += ["--allow", g]
        for g in self.forbidden(aid):
            cmd += ["--deny", g]
        quoted = " ".join("'" + c.replace("'", "'\\''") + "'" for c in cmd)
        return json.dumps({"hooks": {"PreToolUse": [{"matcher": "Write|Edit|MultiEdit|NotebookEdit",
                                                     "hooks": [{"type": "command", "command": quoted}]}]}})

    def prompt(self, aid, loop, feedback, answers):
        import iterations
        a = self.agents[aid]
        reqs = [L.get(r) for r in a.get("requirements") or self.it.get("requirements") or []]
        values = {
            "project": iterations.project_brief(self.kit),
            "agent_id": aid, "agent_name": a.get("name", aid), "run_id": self.id, "loop": loop,
            "max_loops": a.get("max_loops") or (self.cfg.get("budget") or {}).get("max_loops", 3),
            "owns": ", ".join(f"`{g}`" for g in a.get("owns") or []) or "any file the task needs",
            "forbidden": ", ".join(f"`{g}`" for g in self.forbidden(aid)) or "none",
            "requirements": "\n".join(iterations.fmt_req(r) for r in reqs),
            "design": iterations.fmt_design(self.it),
            "instructions": ("\n## Extra instructions from the user\n\n" + a["instructions"].strip() + "\n")
            if (a.get("instructions") or "").strip() else "",
            "checks": iterations.fmt_checks(self.kit, [c for c in self.checks if c.get("feeds") == aid]),
            "feedback": feedback or "",
            "answers": answers or "",
            "test_rules": "\n".join(f"- {x}" for x in self.kit.get("test_rules") or []),
            "baseline": self.baseline_note(a.get("role") == "tests"),
            "existing_tests": existing_tests(self.worktree(aid), self.kit) if a.get("role") == "tests" else "",
        }
        tpl = "tests-prompt.md" if a.get("role") == "tests" else "agent-prompt.md"
        if loop > 1 and feedback:
            tpl = "loop-prompt.md"
        return render(tpl, values)

    # -- one agent loop
    def launch(self, aid, loop, prompt, session, resume):
        a = self.agents[aid]
        path = self.worktree(aid)
        cli = L.cli_command()
        if not cli:
            raise ForgeError("no `claude` command found (set FORGE_CLAUDE_CLI or chat.cli)")
        tools = "Read,Edit,Write,Grep,Glob,Bash"
        import iterations
        allowed = [f"Bash({c}:*)" for c in list(self.kit.get("agent_commands") or []) + iterations.agent_tools(self.kit)]
        args = cli + ["-p", "--model", model_id(a.get("model", "sonnet")), "--effort", a.get("effort", "medium"),
                      "--output-format", "stream-json", "--verbose", "--strict-mcp-config", "--tools", tools,
                      "--permission-mode", "acceptEdits", "--settings", self.guard_settings(aid, path)]
        if allowed:
            args += ["--allowedTools", ",".join(allowed)]
        args += ["--resume", resume] if resume else ["--session-id", session]
        with open(os.path.join(self.dir, "prompts", f"{aid}-loop{loop}.md"), "w", encoding="utf-8") as fh:
            fh.write(prompt)
        raw = open(os.path.join(self.dir, "logs", f"{aid}-loop{loop}.jsonl"), "w", encoding="utf-8")
        err = open(os.path.join(self.dir, "logs", f"{aid}-loop{loop}.stderr"), "w", encoding="utf-8")
        proc = subprocess.Popen(args, cwd=path, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True)
        proc.stdin.write(prompt)
        proc.stdin.close()
        per_msg = {}
        live = {}
        final, killed = None, None
        cap = L.budget_usd(self.cfg)["block_cap"]  # dollars per loop at API prices
        model = a.get("model", "sonnet")
        for line in proc.stdout:
            raw.write(line)
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "assistant":
                msg = ev.get("message") or {}
                per_msg[msg.get("id") or len(per_msg)] = L.usage_of(msg.get("usage"))
                live = {}
                for u in per_msg.values():
                    live = L.add_usage(live, u)
                for c in msg.get("content") or []:
                    if c.get("type") == "tool_use":
                        self.emit("agent_activity", agent=aid, loop=loop, text=describe_tool(c.get("name"), c.get("input") or {}),
                                  live_tokens=L.total_tokens(live), live_usd=L.usd(L.cost_of(live, model, self.cfg)))
                if cap and L.cost_of(live, model, self.cfg) > cap:
                    killed = f"passed its cap of ${cap:.2f} per loop (API prices)"
                    proc.kill()
                    break
            elif ev.get("type") == "result":
                final = ev
        proc.wait()
        raw.close()
        err.close()
        usage = L.usage_of((final or {}).get("usage")) if final and final.get("usage") else live
        return path, final, usage, killed, proc.returncode

    def run_agent(self, aid):
        a = self.agents[aid]
        st = self.agent_state()[aid]
        max_loops = a.get("max_loops") or (self.cfg.get("budget") or {}).get("max_loops", 3)
        loop = st["loops"] + 1
        session = st["session"]
        feedback = st["feedback"]
        if feedback and loop > 1:
            # resuming after a stop: the environment or the tests may have been fixed meanwhile; checks cost 0 tokens
            verdict, again = self.judge(aid, self.worktree(aid), loop - 1)
            if verdict is True:
                self.emit("agent_done", agent=aid, loop=loop - 1, note="passed when re-checked on resume")
                return "done"
            feedback = again or feedback
        failures = st["failures"]
        if failures >= max_loops:
            self.emit("agent_failed", agent=aid, reason=f"still failing after {max_loops} loop(s)")
            return "failed"
        while True:
            ok, why = self.budget_ok(a.get("role", "build"), a.get("model"))
            if not ok:
                self.emit("budget_hit", agent=aid, message=why)
                self.stop_launching = True
                return "budget"
            answers = self.answers_for(aid)
            new_session = session is None
            session = session or str(uuid.uuid4())
            prompt = self.prompt(aid, loop, feedback, answers)
            self.emit("agent_started", agent=aid, loop=loop, model=a.get("model"), session=session)
            path = self.worktree(aid)
            start = L.git("rev-parse", "HEAD", cwd=path)
            try:
                path, final, usage, killed, code = self.launch(aid, loop, prompt, session,
                                                               None if new_session else session)
            except ForgeError as e:
                self.emit("agent_failed", agent=aid, reason=str(e))
                return "failed"
            report = last_json((final or {}).get("result", "")) if final else {}
            head = self.commit_all(path, f"{a.get('name', aid)}: loop {loop}")
            self.emit("agent_finished", agent=aid, loop=loop, usage=usage, model=a.get("model"),
                      usd=L.usd(L.cost_of(usage, a.get("model"), self.cfg)), commit=head,
                      notes=(report.get("notes") or "")[:300] or None,
                      error=killed or ((final or {}).get("result") if (final or {}).get("is_error") else None)
                      or (f"exit {code}" if code not in (0, None) and not final else None))
            self.save_report(aid, loop, report)
            self.record_needs(aid, report.get("needs"))
            if killed:
                self.emit("agent_failed", agent=aid, reason=killed)
                return "failed"
            bad = self.enforce_owns(aid, path, start)
            changes = [x for x in report.get("test_changes") or [] if isinstance(x, dict) and x.get("file")
                       and isinstance(x.get("old"), str) and isinstance(x.get("new"), str) and x["old"] != x["new"]]
            qs = [q for q in report.get("questions") or [] if str(q).strip()]
            if changes:
                self.request_test_changes(aid, changes)
            if qs:
                self.ask_user(aid, qs)
            if changes or qs:
                return "blocked"
            verdict, feedback = self.judge(aid, path, loop)
            if bad:
                feedback = (feedback or "") + "\nForge undid your changes to files you may not change: " + \
                           ", ".join(bad) + ". Keep to your files.\n"
                verdict = False if verdict is True else verdict
            if verdict is True:
                self.emit("agent_done", agent=aid, loop=loop)
                return "done"
            failures += 1
            if failures >= max_loops:
                self.emit("agent_failed", agent=aid, reason=f"still failing after {failures} loop(s)")
                return "failed"
            self.emit("agent_feedback", agent=aid, loop=loop, feedback=feedback)
            loop += 1

    def save_report(self, aid, loop, report):
        os.makedirs(os.path.join(self.dir, "results"), exist_ok=True)
        L.dump_yaml(os.path.join(self.dir, "results", f"{aid}-loop{loop}.report.yaml"), report or {})

    def latest_report(self, aid):
        files = sorted([f for f in os.listdir(os.path.join(self.dir, "results"))
                        if f.startswith(aid + "-loop") and f.endswith(".report.yaml")],
                       key=lambda f: int(re.search(r"loop(\d+)", f).group(1))) \
            if os.path.isdir(os.path.join(self.dir, "results")) else []
        return L.load_yaml(os.path.join(self.dir, "results", files[-1])) if files else {}

    # -- questions
    def ask_user(self, aid, questions):
        with LOCK:
            it = L.get(self.it["id"])
            qs = it.setdefault("questions", [])
            for q in questions:
                qid = f"Q-{len(qs) + 1}"
                qs.append({"id": qid, "agent": aid, "run": self.id, "text": str(q)[:600], "answer": None})
                self.emit("agent_question", agent=aid, question=qid)
            L.save(it)

    def record_needs(self, aid, needs):
        """What the user must provide for the build to work outside the tests (a key, an account, a service running).
        Shown when they try it, so a build that passes its tests with stand-ins is not taken for a working one."""
        items = [x for x in needs or [] if isinstance(x, dict) and str(x.get("what") or "").strip()]
        if not items:
            return
        with LOCK:
            it = L.get(self.it["id"])
            have = it.setdefault("needs", [])
            for x in items:
                row = {"what": str(x["what"])[:200], "why": str(x.get("why") or "")[:400], "agent": aid, "run": self.id}
                if x.get("env") and re.fullmatch(r"[A-Z_][A-Z0-9_]*", str(x["env"])):
                    row["env"] = str(x["env"])
                if not any(h.get("what") == row["what"] for h in have):
                    have.append(row)
            L.save(it)
        self.emit("agent_needs", agent=aid, needs=[x.get("env") or x["what"] for x in items])

    def request_test_changes(self, aid, changes):
        """A builder found an existing test that contradicts what was approved: the user decides, Forge edits."""
        with LOCK:
            it = L.get(self.it["id"])
            tcs = it.setdefault("test_changes", [])
            for x in changes:
                tid = f"TC-{len(tcs) + 1}"
                tcs.append({"id": tid, "agent": aid, "run": self.id, "file": str(x["file"]), "test": str(x.get("test") or ""),
                            "why": str(x.get("why") or "")[:800], "old": x["old"], "new": x["new"], "status": "pending"})
                self.emit("test_change_requested", agent=aid, change=tid, file=x["file"], test=x.get("test"))
            L.save(it)

    def answers_for(self, aid):
        it = L.get(self.it["id"])
        done = [q for q in it.get("questions") or [] if q.get("agent") == aid and q.get("answer")]
        tcs = [x for x in it.get("test_changes") or [] if x.get("agent") == aid and x.get("run") == self.id
               and x.get("status") in ("approved", "rejected")]
        out = ""
        if done:
            out += "\n## Answers from the user\n\n" + "\n".join(f"- **{q['text']}** → {q['answer']}" for q in done) + "\n"
        if tcs:
            out += "\n## The test changes you asked for\n\n" + "\n".join(
                f"- {x['file']} {x.get('test') or ''}: " + ("approved; Forge made the change in your worktree."
                if x["status"] == "approved" else f"kept as it is ({x.get('reason') or 'the user says the test is right'}); "
                "make the code satisfy it.") for x in tcs) + "\n"
        return out

    # -- baseline: the existing tests on the starting point, before any agent works (0 tokens)
    def baseline(self):
        ev = [e for e in self.events() if e["kind"] == "baseline"]
        if ev:
            return ev[-1]
        names = sorted({n for c in self.checks for n in c.get("run") or []})
        if not names:
            return None
        path = os.path.join(self.wt_root, "baseline")
        with LOCK:
            if not os.path.isdir(path):
                os.makedirs(self.wt_root, exist_ok=True)
                run_git("worktree", "add", "-q", "--detach", path, self.base)
        self.emit("check_started", check="baseline", agent=None)
        res = self.kits.run_checks(names, path, os.path.join(self.dir, "results", "baseline"), self.kit)
        tests = {t["id"]: t["status"] for t in res.get("tests") or []}
        failed = sorted(t for t, st in tests.items() if st in ("failed", "error"))
        L.dump_yaml(os.path.join(self.dir, "results", "baseline.yaml"), {"tests": tests, "errors": res.get("errors") or []})
        L.git("worktree", "remove", "--force", path)
        return self.emit("baseline", failed=failed[:60], passed=sum(1 for v in tests.values() if v == "passed"),
                         total=len(tests))

    def baseline_status(self):
        f = os.path.join(self.dir, "results", "baseline.yaml")
        return (L.load_yaml(f).get("tests") or {}) if os.path.exists(f) else {}

    def baseline_note(self, for_tests):
        failed = [t for t, st in self.baseline_status().items() if st in ("failed", "error")]
        if not failed:
            return ""
        head = "\n## Existing tests that already fail\n\nBefore this iteration changed anything, these fail:\n\n"
        lst = "\n".join(f"- `{t}`" for t in failed[:30]) + "\n\n"
        if for_tests:
            return head + lst + ("If one checks behaviour that a later requirement or decision changed, update it to the "
                                 "current behaviour and list it in `updated_tests` with why. If you think the product is "
                                 "wrong instead, say so in `questions`.\n")
        return head + lst + ("They don't count against you. If one contradicts what you were asked to build, propose the "
                             "exact edit in `test_changes`.\n")

    # -- checks
    def judge(self, aid, path, loop):
        """True when everything that judges this agent passes; otherwise (False, feedback with failing tests only)."""
        a = self.agents[aid]
        if a.get("role") == "tests":
            return self.judge_tests(aid, path)
        failing, lines = [], []
        for c in [c for c in self.checks if c.get("feeds") == aid]:
            self.emit("check_started", check=c["id"], agent=aid, loop=loop)
            out = os.path.join(self.dir, "results", f"{c['id']}-loop{loop}")
            if c.get("kind") == "review":
                res = self.review_check(c, path)
            else:
                res = self.kits.run_checks(c.get("run") or [], path, out, self.kit)
            crit = {k: v for k, v in (res.get("criteria") or {}).items() if k in (c.get("criteria") or [])}
            missing = [x for x in c.get("criteria") or [] if x not in crit and self.is_test_criterion(x)]
            base = self.baseline_status()
            mine = c.get("criteria") or []
            # blocking: this check's criteria, and regressions (passed before this iteration); a test that already
            # failed on the starting point and is not about this iteration is reported to the user, not blocking
            bad_tests = [t for t in res.get("tests") or [] if t["status"] in ("failed", "error")
                         and (t.get("criterion") in mine or base.get(t["id"]) == "passed"
                              or (not t.get("criterion") and base.get(t["id"]) not in ("failed", "error")))]
            new_w = self.kits.new_warnings(res.get("warnings"))
            ok = not bad_tests and not res.get("errors") and not missing
            self.emit("check_result", check=c["id"], agent=aid, loop=loop, ok=ok, criteria=crit,
                      failed=[t["id"] for t in bad_tests][:30], missing=missing or None, errors=res.get("errors") or None,
                      metrics=res.get("metrics") or None, warnings=len(res.get("warnings") or []),
                      new_warnings=len(new_w), usage=res.get("usage"),
                      media=[f"{c['id']}-loop{loop}/{m}" for m in res.get("media") or []][:24] or None,
                      model=c.get("model") if res.get("usage") else None,
                      usd=L.usd(L.cost_of(res["usage"], c.get("model") or L.role_model("review", self.cfg), self.cfg)) if res.get("usage") else None)
            L.dump_yaml(out + ".yaml", {k: v for k, v in res.items() if k != "usage"})
            self.record_warnings(new_w)
            if not ok:
                failing.append(c["id"])
                for t in bad_tests[:15]:
                    lines.append(f"- `{t['id']}`" + (f" ({t['criterion']})" if t.get("criterion") else "")
                                 + (" — passed before this iteration: a regression" if base.get(t["id"]) == "passed"
                                    and t.get("criterion") not in mine else "")
                                 + f": {t.get('message', '')[:400]}")
                for m in missing:
                    lines.append(f"- {m}: no test ran for this criterion (name a test `test_{m.replace('-', '_').replace('.', '_')}_…`)")
                for e in res.get("errors") or []:
                    lines.append(f"- the check could not run: {e[:300]}")
        if not failing:
            return True, None
        return False, "## What still fails\n\nForge ran " + ", ".join(failing) + ". Fix only these:\n\n" + "\n".join(lines) + "\n"

    def is_test_criterion(self, cid):
        rid = cid.split(".")[0]
        r = L.get(rid, {})
        return any(c.get("id") == cid and c.get("check") == "test" for c in r.get("acceptance") or [])

    def judge_tests(self, aid, path):
        """A test writer is done when every test criterion it covers has at least one test that runs (and fails now)."""
        names = sorted({n for c in self.checks for n in c.get("run") or []})
        if not names:
            return True, None
        out = os.path.join(self.dir, "results", f"{aid}-tests")
        res = self.kits.run_checks(names, path, out, self.kit)
        reqs = self.agents[aid].get("requirements") or self.it.get("requirements") or []
        want = [c["id"] for r in reqs for c in L.get(r).get("acceptance") or [] if c.get("check") == "test"]
        seen = {t.get("criterion") for t in res.get("tests") or []}
        missing = [c for c in want if c not in seen]
        self.emit("check_result", check="tests-exist", agent=aid, ok=not missing, missing=missing or None,
                  criteria={c: ("present" if c in seen else "missing") for c in want})
        if not missing:
            return True, None
        return False, ("## Tests still missing\n\nForge ran the tests and found none for: " + ", ".join(missing)
                       + ". Name each test after its criterion (`test_REQ_NNN_x_…`).\n")

    def review_check(self, c, path):
        diff = L.git("diff", "--stat", self.base, "HEAD", cwd=path) or ""
        crit = []
        for cid in c.get("criteria") or []:
            rid = cid.split(".")[0]
            for x in L.get(rid).get("acceptance") or []:
                if x["id"] == cid:
                    crit.append(f"- {cid}: {x['text']}")
        prompt = render("review-prompt.md", {"criteria": "\n".join(crit), "diffstat": diff[-3000:],
                                             "instructions": c.get("instructions") or ""})
        schema = {"type": "object", "properties": {
            "passed": {"type": "array", "items": {"type": "string"}},
            "failed": {"type": "array", "items": {"type": "object", "properties": {
                "criterion": {"type": "string"}, "reason": {"type": "string"}}}}}, "required": ["passed", "failed"]}
        try:
            data, usage, _ = claude_once(prompt, c.get("model", "haiku"), c.get("effort", "low"), schema=schema, cwd=path)
        except ForgeError as e:
            return {"tests": [], "warnings": [], "errors": [str(e)], "criteria": {}}
        tests = [{"id": f"review_{x}", "criterion": x, "status": "passed", "message": ""} for x in data.get("passed") or []]
        tests += [{"id": f"review_{f.get('criterion')}", "criterion": f.get("criterion"), "status": "failed",
                   "message": f.get("reason", "")} for f in data.get("failed") or []]
        return {"tests": tests, "warnings": [], "errors": [], "criteria": self.kits.criteria_verdicts(tests), "usage": usage}

    def record_warnings(self, warnings):
        """Each new warning becomes an open decision for the user: accept (with a reason) or fix."""
        if not warnings:
            return
        with LOCK:
            have = {L.warning_key(d.get("warning") or {}) for d in L.entities("decisions").values()
                    if d.get("kind") == "warning" and d.get("status") in ("open", "decided")}
            it = L.get(self.it["id"])
            for w in warnings:
                if L.warning_key(w) in have:
                    continue
                did = L.next_id("dec")
                where = f"{w.get('file')}:{w.get('line')}" if w.get("file") else "the design"
                L.save({"id": did, "title": f"Warning {w.get('tool_id')} in {os.path.basename(str(w.get('file') or 'design'))}"[:80],
                        "kind": "warning", "status": "open", "version": it["version"], "iteration": it["id"],
                        "context": f"{w.get('text')} ({where})",
                        "warning": {k: w.get(k) for k in ("tool_id", "file", "line", "text", "severity")},
                        "options": [{"key": "accept", "name": "Accept it", "summary": "Keep the design as it is; say why"},
                                    {"key": "fix", "name": "Fix it", "summary": "A fix iteration removes the cause"}],
                        "date": L.today()})
                it.setdefault("decisions", []).append(did)
                have.add(L.warning_key(w))
                self.emit("warning_new", decision=did, tool_id=w.get("tool_id"))
            L.save(it)

    # -- integration
    def integrate(self):
        builders = self.topo()
        path = os.path.join(self.wt_root, "integration")
        if not os.path.isdir(path):
            with LOCK:
                run_git("worktree", "add", "-q", "-b", self.branch("integration"), path, self.base)
        for aid in builders:
            ok, outp = L.git_ok("-c", "user.name=Forge", "-c", "user.email=forge@localhost", "merge", "--no-edit",
                                "-q", self.branch(aid), cwd=path)
            if not ok:
                L.git_ok("merge", "--abort", cwd=path)
                raise ForgeError(f"the work of {aid} conflicts with the others: {outp[-200:]}")
        head = L.git("rev-parse", "HEAD", cwd=path)
        self.emit("merged", branch=self.branch("integration"), commit=head, worktree=path)
        return head, path

    def topo(self):
        order, seen = [], set()

        def visit(a):
            if a in seen:
                return
            seen.add(a)
            for x in self.agents[a].get("after") or []:
                if x in self.agents:
                    visit(x)
            order.append(a)
        for a in self.agents:
            visit(a)
        return order

    # -- main loop
    def execute(self):
        meta = L.load_yaml(os.path.join(self.dir, "run.yaml"))
        meta["runner_pid"] = os.getpid()
        meta["result"] = "running"
        L.dump_yaml(os.path.join(self.dir, "run.yaml"), meta)
        self.emit("runner_resumed" if any(e["kind"] == "agent_started" for e in self.events()) else "runner_started",
                  pid=os.getpid())
        try:
            self.baseline()
        except ForgeError as e:  # no tests yet, or the kit cannot run on the base: nothing to compare with
            self.emit("baseline", failed=[], passed=0, total=0, error=str(e)[:300])
        for aid, s in self.agent_state().items():
            if s["state"] == "failed":  # resuming is the user's "try again": the agent continues in its own session
                self.emit("agent_retry", agent=aid, feedback=f"Forge stopped you earlier ({s.get('failure')}). "
                          "Your work so far is in your worktree; continue from there.")
        threads = {}
        results = {}
        while True:
            st = self.agent_state()
            for aid, th in list(threads.items()):
                if not th.is_alive():
                    del threads[aid]
            if not self.stop_launching:
                for aid, s in st.items():
                    if s["state"] != "pending" or aid in threads:
                        continue
                    deps = self.agents[aid].get("after") or []
                    if all(st.get(d, {}).get("state") == "done" for d in deps if d in self.agents):
                        th = threading.Thread(target=lambda a=aid: results.__setitem__(a, self.safe_run(a)), daemon=True)
                        threads[aid] = th
                        th.start()
            if not threads:
                break
            time.sleep(0.2)
        st = self.agent_state()
        states = {a: s["state"] for a, s in st.items()}
        return self.finish(states)

    def safe_run(self, aid):
        try:
            return self.run_agent(aid)
        except Exception as e:  # anything unexpected becomes a visible failure, never a silent hang
            self.emit("agent_failed", agent=aid, reason=f"{e.__class__.__name__}: {e}"[:400])
            return "failed"

    def finish(self, states):
        meta = L.load_yaml(os.path.join(self.dir, "run.yaml"))
        if all(s == "done" for s in states.values()):
            try:
                head, path = self.integrate()
            except ForgeError as e:
                return self.close(meta, "fail", str(e))
            meta["commits"]["end"] = head
            meta["integration"] = {"branch": self.branch("integration"), "worktree": path}
            L.dump_yaml(os.path.join(self.dir, "run.yaml"), meta)
            with LOCK:
                it = L.get(self.it["id"])
                it["step"] = "validate"
                for r in it.get("requirements") or []:
                    req = L.get(r)
                    req["status"] = "passing"
                    L.save(req)
                L.save(it)
            return self.close(meta, "pass", None)
        waiting = [a for a, s in states.items() if s in ("blocked",)]
        if any(s == "failed" for s in states.values()):
            failed = [a for a, s in states.items() if s == "failed"]
            with LOCK:
                for r in L.get(self.it["id"]).get("requirements") or []:
                    req = L.get(r)
                    req["status"] = "failing"
                    L.save(req)
            return self.close(meta, "fail", f"{', '.join(failed)} did not pass")
        if waiting:
            asks = {e.get("agent") for e in self.events() if e["kind"] == "test_change_requested"}
            self.emit("waiting_on_user", reason="question", message=f"{', '.join(waiting)} " + (
                "asks to change a test" if set(waiting) & asks else "asked you something"))
            return self.close(meta, "waiting", None)
        if self.stop_launching:
            ev = [e for e in self.events() if e["kind"] == "budget_hit"]
            self.emit("waiting_on_user", reason="budget", message=ev[-1]["message"] if ev else "budget")
            return self.close(meta, "waiting", None)
        return self.close(meta, "fail", "nothing left to run")

    def close(self, meta, result, why):
        meta = L.load_yaml(os.path.join(self.dir, "run.yaml"))
        meta["runner_pid"] = None
        if result == "waiting":
            meta["result"] = "running"
            self.emit("runner_exited", waiting=True)
        else:
            meta["result"] = result
            meta["ended"] = L.now()
            meta["tokens"] = L.run_usage(self.id)
            self.emit("run_finished", result=result, reason=why)
        L.dump_yaml(os.path.join(self.dir, "run.yaml"), meta)
        L.ledger_commit(f"{self.id} {result}" + (f": {why}" if why else ""))
        return result


# ---------------------------------------------------------------- starting runs
def start(iid):
    it = L.get(iid)
    if it.get("step") not in ("build",):
        raise ForgeError(f"{iid} is at step {it.get('step')}; approve its design first (`forge.py it approve {iid}`)")
    if not it.get("pipeline"):
        raise ForgeError(f"{iid} has no pipeline")
    rep = L.Report()
    import kits
    L.check_pipeline(rep, it["pipeline"], kits.check_names())
    if rep.errors:
        raise ForgeError("the pipeline has errors: " + "; ".join(rep.errors))
    base = L.product_head()
    if not base:
        raise ForgeError("the product folder needs a git repository with at least one commit")
    # one build at a time per version, each on top of the work still waiting for validation, so what the user
    # tries includes everything before it and acceptance merges cleanly in order
    for r in L.runs_meta():
        other = r.get("iteration")
        try:
            busy = other != iid and r.get("version") == it["version"] and L.run_state(r["id"]) in ("running", "waiting", "stopped")
        except ForgeError:
            busy = False
        if busy:
            raise ForgeError(f"{other} is still building ({r['id']}, {L.run_state(r['id'])}); build {iid} once "
                             f"{other} waits for your validation, so it is built on top of it")
    pend = [x for x in L.pending_builds(it["version"]) if x["iteration"] != iid]
    stacked = []
    if pend:
        top = pend[-1]
        base = top["commit"] or L.git("rev-parse", top["branch"]) or base
        stacked = list(dict.fromkeys(top["stacked_on"] + [top["iteration"]]))
    run = L.next_id("run")
    d = L.p("runs", run)
    for sub in ("logs", "prompts", "results"):
        os.makedirs(os.path.join(d, sub))
    shutil.copy(L.p("pipelines", it["pipeline"] + ".yaml"), os.path.join(d, "pipeline.snapshot.yaml"))
    L.dump_yaml(os.path.join(d, "run.yaml"), {
        "id": run, "iteration": iid, "version": it["version"], "pipeline": it["pipeline"],
        "kit": (L.config().get("kit") or {}), "commits": {"base": base, "end": None}, "stacked_on": stacked,
        "started": L.now(), "ended": None, "result": "running", "runner_pid": None})
    it.setdefault("runs", []).append(run)
    L.save(it)
    L.emit(run, "run_started", iteration=iid, base=base, stacked_on=stacked)
    L.ledger_commit(f"{run} started for {iid}")
    return run


def latest_run(iid):
    runs = L.get(iid).get("runs") or []
    return runs[-1] if runs else None


def execute(run):
    return Run(run).execute()


def spawn(args):
    """Start the runner in the background (the board uses this); its output goes to the run's log."""
    log = open(os.path.join(L.F, "runner.log"), "a")
    p = subprocess.Popen([sys.executable, FORGE_PY, *args], stdout=log, stderr=subprocess.STDOUT,
                         start_new_session=True, cwd=os.getcwd())
    return p.pid


# ---------------------------------------------------------------- guard hook
def cmd_guard(a):
    """PreToolUse hook: refuse writes outside the agent's files (exit 2 tells Claude why)."""
    try:
        data = json.load(sys.stdin)
    except ValueError:
        sys.exit(0)
    inp = data.get("tool_input") or {}
    path = inp.get("file_path") or inp.get("notebook_path")
    if not path:
        sys.exit(0)
    root = os.path.realpath(a.root)
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    if not (full + os.sep).startswith(root + os.sep):
        print(f"Forge: {path} is outside your worktree; work only inside {root}", file=sys.stderr)
        sys.exit(2)
    rel = os.path.relpath(full, root)
    if a.deny and L.matches(rel, a.deny):
        print(f"Forge: {rel} belongs to the test writer; builders can't change tests. "
              "If a test looks wrong, say so in `questions`.", file=sys.stderr)
        sys.exit(2)
    if a.allow and not L.matches(rel, a.allow):
        print(f"Forge: {rel} is not one of your files ({', '.join(a.allow)}). "
              "If you need it, say so in `questions`.", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


def cmd_run(a):
    L.need_ledger()
    if a.sub == "exec":
        if a.resume:
            run = a.resume if a.resume.startswith("RUN-") else latest_run(a.resume)
            if not run:
                raise ForgeError("nothing to resume")
            state = L.run_state(run)
            if state == "running":
                raise ForgeError(f"{run} is already running")
            if state == "pass":
                raise ForgeError(f"{run} already passed")
            # a failed run can be resumed: failed agents try again in their own sessions
        else:
            run = start(a.iteration)
        if a.detach:
            pid = spawn(["run", "exec", "--resume", run])
            print(f"{run} running in the background (pid {pid})")
            return
        res = execute(run)
        print(f"{run}: {res}")
        if res == "fail":
            sys.exit(1)
        return
    if a.sub == "show":
        run = a.run if a.run.startswith("RUN-") else latest_run(a.run)
        ev = L.events(run)
        meta = L.load_yaml(os.path.join(L.run_dir(run), "run.yaml"))
        if a.json:
            print(json.dumps({"meta": meta, "events": ev}, indent=1, default=str))
            return
        print(f"{run} · {meta.get('iteration')} · {L.run_state(run)}")
        for e in ev[-a.tail:]:
            rest = {k: v for k, v in e.items() if k not in ("ts", "kind")}
            print(f"{e['ts'][11:19]} {e['kind']:<16} {json.dumps(rest, ensure_ascii=False)[:150]}")


def register(sub):
    r = sub.add_parser("run", help="build an iteration: exec (start or resume), show").add_subparsers(dest="sub", required=True)
    s = r.add_parser("exec", help="run an approved iteration's pipeline (no chat needed)")
    s.add_argument("iteration", nargs="?")
    s.add_argument("--resume", help="RUN-NNNN or IT-NNN: continue where it stopped")
    s.add_argument("--detach", action="store_true", help="run in the background")
    s.set_defaults(fn=cmd_run)
    s = r.add_parser("show")
    s.add_argument("run", help="RUN-NNNN or IT-NNN (its latest run)")
    s.add_argument("--tail", type=int, default=40)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("guard", help="(hook) refuse an agent's writes outside its files")
    s.add_argument("--root", required=True)
    s.add_argument("--allow", action="append", default=[])
    s.add_argument("--deny", action="append", default=[])
    s.set_defaults(fn=cmd_guard)
