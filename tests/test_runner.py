"""The iteration flow and the deterministic runner, end to end with the fake Claude CLI (no tokens)."""
import json
import os
import shutil
import sys

import yaml

from conftest import git

DRAFT = {
    "title": "Slugify",
    "requirements": [{"title": "Slugify text", "description": "Turn a title into a URL slug.",
                      "acceptance": [{"text": "lowercases and joins words with -", "check": "test"},
                                     {"text": "drops punctuation", "check": "test"}]}],
    "design": {"summary": "One function slugify() in src/slug.py.", "files": [{"path": "src/slug.py", "change": "new"}],
               "diagram": {"nodes": [{"id": "slug", "label": "slugify()"}], "edges": []}},
    "decisions": [{"title": "Regex or str methods", "kind": "implementation",
                   "options": [{"key": "A", "name": "re"}, {"key": "B", "name": "str"}], "chosen": "A",
                   "rationale": "handles punctuation in one pass"}],
    "pipeline": {"template": "feature", "agents": [{"id": "AG-2", "owns": ["src/**"]}]},
}

TESTS = '''import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_REQ_001_a_lowercases_and_joins():
    from slug import slugify
    assert slugify("Hello World") == "hello-world"


def test_REQ_001_b_drops_punctuation():
    from slug import slugify
    assert slugify("Hello, World!") == "hello-world"
'''
WRONG = "def slugify(t):\n    return '-'.join(t.lower().split())\n"
RIGHT = "import re\n\ndef slugify(t):\n    return '-'.join(re.findall(r'[a-z0-9]+', t.lower()))\n"


def report(**kw):
    return {"changed_files": kw.get("files", []), "notes": kw.get("notes", "ok"), "questions": kw.get("questions", []),
            "explanation": kw.get("explanation", "It works like the design says.")}


def setup(env, draft=DRAFT, budget=None, kit="web"):
    env.forge("init", "--kit", kit, "--goal", "a tiny text tool")
    cfg_path = env.path(".forge", "forge.yaml")
    cfg = yaml.safe_load(open(cfg_path))
    cfg["tools"] = {"python": [sys.executable]}
    if budget:
        cfg["budget"].update(budget)
    yaml.safe_dump(cfg, open(cfg_path, "w"), sort_keys=False)
    env.forge("it", "new", "Make slugs from titles")
    path = os.path.join(env.home, "draft.json")
    json.dump(draft, open(path, "w"))
    env.forge("it", "draft", "IT-001", "--from-file", path)
    env.forge("it", "approve", "IT-001")


def y(env, *parts):
    return yaml.safe_load(open(env.path(".forge", *parts)))


def events(env, run="RUN-0001"):
    return [json.loads(x) for x in open(env.path(".forge", "runs", run, "events.jsonl"))]


def test_full_iteration_loop_fix_validate_review(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report(files=["tests/test_slug.py"])},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": WRONG}, "result": report(files=["src/slug.py"])},
        {"match": "Forge ran the checks", "writes": {"src/slug.py": RIGHT},
         "result": report(files=["src/slug.py"], explanation="slugify() keeps letters and digits with a regex.")},
    ]})
    setup(env)
    pipe = y(env, "pipelines", "PIPE-IT-001.yaml")
    assert [a["id"] for a in pipe["agents"]] == ["AG-1", "AG-2"]
    assert pipe["checks"][0]["criteria"] == ["REQ-001.a", "REQ-001.b"]
    assert y(env, "decisions", "DEC-001.yaml")["decided_by"] == "claude"

    r = env.forge("run", "exec", "IT-001")
    assert "RUN-0001: pass" in r.stdout, r.stdout + r.stderr
    ev = events(env)
    kinds = [e["kind"] for e in ev]
    assert kinds.count("agent_started") == 3  # tests, builder loop 1, builder loop 2
    loop1 = [e for e in ev if e["kind"] == "check_result" and e.get("check") == "CHK-1"][0]
    assert loop1["ok"] is False and loop1["failed"] == ["test_REQ_001_b_drops_punctuation"]
    fb = [e for e in ev if e["kind"] == "agent_feedback"][0]["feedback"]
    assert "test_REQ_001_b_drops_punctuation" in fb and "test_REQ_001_a" not in fb  # only what failed
    calls = env.calls()
    assert "--resume" in calls[2]["argv"]  # loop 2 resumes the builder's session
    assert any(e["kind"] == "agent_activity" and "edited" in e["text"] for e in ev)
    finished = [e for e in ev if e["kind"] == "agent_finished"]
    assert all(set(e["usage"]) == {"input", "output", "cache_read", "cache_write"} for e in finished)
    assert y(env, "iterations", "IT-001.yaml")["step"] == "validate"
    assert y(env, "runs", "RUN-0001", "run.yaml")["tokens"]["cache_read"] > 0

    env.forge("it", "validate", "IT-001", "--ok")
    assert os.path.exists(env.path("src", "slug.py"))  # merged into the product
    assert "forge/" not in (git(env.root, "branch") or "")  # run branches cleaned up
    assert git(env.root, "log", "-1", "--format=%s") == "Slugify"  # product history has no Forge IDs
    review = {"explanation": "slugify() lowercases, keeps [a-z0-9] runs and joins them with -.",
              "blocks": [{"id": "slug", "name": "Slugify", "summary": "Turns titles into slugs",
                          "files": ["src/slug.py"], "doc": "# Slugify\nUses a regex (DEC-001)."}], "edges": []}
    path = os.path.join(env.home, "review.json")
    json.dump(review, open(path, "w"))
    env.forge("it", "review", "IT-001", "--from-file", path)
    it = y(env, "iterations", "IT-001.yaml")
    assert it["step"] == "done" and "regex" in open(env.path(".forge", "docs", "slug.md")).read()
    assert y(env, "docs", "index.yaml")["blocks"][0]["iterations"] == ["IT-001"]
    assert env.forge("check").returncode == 0


def test_guard_refuses_and_owns_are_enforced(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT, "tests/test_slug.py": "def test_x(): pass\n"},
         "bash_writes": {"README.md": "hacked\n"}, "result": report()},
        {"match": "Forge ran the checks", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    setup(env)
    env.forge("run", "exec", "IT-001", ok=False)
    ev = events(env)
    viol = [e for e in ev if e["kind"] == "owns_violation"]
    assert viol and viol[0]["files"] == ["README.md"]  # the shell write was undone
    wt = os.path.join(env.home, "worktrees")
    assert not any("hacked" in open(os.path.join(d, f)).read() for d, _, fs in os.walk(wt) for f in fs
                   if f == "README.md")
    tests = [open(os.path.join(d, f)).read() for d, _, fs in os.walk(wt) for f in fs if f == "test_slug.py"]
    assert tests and all("test_REQ_001_a" in t for t in tests)  # the hook refused the builder's test edit


def test_parallel_builders(env):
    draft = dict(DRAFT, requirements=DRAFT["requirements"] + [
        {"title": "Count words", "description": "count", "acceptance": [{"text": "counts words", "check": "test"}]}],
        pipeline={"template": "two_parts", "agents": [{"id": "AG-2", "owns": ["src/slug.py"], "requirements": [1]},
                                                      {"id": "AG-3", "owns": ["src/count.py"], "requirements": [2]}]})
    tests2 = TESTS + '''

def test_REQ_002_a_counts_words():
    from count import count
    assert count("a b c") == 3
'''
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": tests2}, "result": report()},
        {"match": "Builder A", "writes": {"src/slug.py": RIGHT}, "sleep": 0.6, "result": report()},
        {"match": "Builder B", "writes": {"src/count.py": "def count(t):\n    return len(t.split())\n"}, "sleep": 0.6,
         "result": report()},
    ]})
    setup(env, draft=draft)
    r = env.forge("run", "exec", "IT-001")
    assert "pass" in r.stdout, r.stdout + r.stderr
    ev = events(env)
    start = {e["agent"]: i for i, e in enumerate(ev) if e["kind"] == "agent_started"}
    end = {e["agent"]: i for i, e in enumerate(ev) if e["kind"] == "agent_finished"}
    assert start["AG-3"] < end["AG-2"] and start["AG-2"] < end["AG-3"]  # they overlapped


def test_question_waits_then_resumes(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "Answers from the user", "writes": {"src/slug.py": RIGHT}, "result": report()},
        {"match": "a builder in Forge run", "result": report(questions=["Keep accents or drop them?"])},
    ]})
    setup(env)
    r = env.forge("run", "exec", "IT-001")
    assert "waiting" in r.stdout
    st = json.loads(env.forge("status", "--json").stdout)
    assert any(a["kind"] == "question" for a in st["actions"])
    env.forge("it", "answer", "IT-001", "Q-1", "drop them")
    r = env.forge("run", "exec", "--resume", "IT-001")
    assert "pass" in r.stdout, r.stdout + r.stderr
    assert "drop them" in env.calls()[-1]["prompt"]


def test_budget_pauses_before_a_block(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report(),
         "usage": {"input_tokens": 1000, "output_tokens": 4000, "cache_read_input_tokens": 300000,
                   "cache_creation_input_tokens": 1000}},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    # at Sonnet API prices: (1000×2 + 4000×10 + 300000×0.10 + 1000×2.5) / 1e6 = $0.0745; the builder's estimate
    # (60k input-equivalent tokens = $0.12) takes it over $0.15
    setup(env, budget={"usd_per_iteration": 0.15})
    r = env.forge("run", "exec", "IT-001")
    assert "waiting" in r.stdout
    ev = events(env)
    assert any(e["kind"] == "budget_hit" for e in ev)
    assert [e["agent"] for e in ev if e["kind"] == "agent_started"] == ["AG-1"]
    st = json.loads(env.forge("status", "--json").stdout)
    assert any(a["kind"] == "budget" for a in st["actions"])
    cfg = y(env, "forge.yaml")
    cfg["budget"]["usd_per_iteration"] = 5.0
    yaml.safe_dump(cfg, open(env.path(".forge", "forge.yaml"), "w"))
    assert "pass" in env.forge("run", "exec", "--resume", "RUN-0001").stdout


def test_resume_rechecks_before_looping_again(env):
    """A stop between loops (budget) is often used to fix the environment: on resume the checks run again first."""
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": WRONG}, "result": report(),
         "usage": {"input_tokens": 50000, "output_tokens": 10}},
    ]})
    setup(env, budget={"usd_per_iteration": 0.2})  # one builder loop ($0.10) plus the next one's estimate ($0.12)
    assert "waiting" in env.forge("run", "exec", "IT-001").stdout
    import glob
    wt = glob.glob(os.path.join(env.env["FORGE_HOME"], "worktrees", "*", "RUN-0001", "AG-2"))[0]
    open(os.path.join(wt, "src", "slug.py"), "w").write(RIGHT)
    r = env.forge("run", "exec", "--resume", "RUN-0001")
    assert "pass" in r.stdout, r.stdout + r.stderr
    ev = events(env)
    assert [e["loop"] for e in ev if e["kind"] == "agent_started" and e["agent"] == "AG-2"] == [1]
    assert any(e["kind"] == "agent_done" and e["agent"] == "AG-2" and e.get("note") for e in ev)


def test_resume_after_a_crash_reruns_the_interrupted_loop(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    setup(env)
    env.forge("run", "exec", "IT-001")  # passes
    # simulate a crash in a second run: started but never finished
    it = y(env, "iterations", "IT-001.yaml")
    it["step"] = "build"
    yaml.safe_dump(it, open(env.path(".forge", "iterations", "IT-001.yaml"), "w"))
    import subprocess
    subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import runner, os; os.chdir(%r); "
                    "r = runner.start('IT-001'); import ledger as L; L.emit(r, 'agent_started', agent='AG-1', loop=1, "
                    "session='s1')" % (os.path.join(os.path.dirname(__file__), "..", "skills", "forge", "scripts"),
                                       env.root)], check=True, env=env.env)
    r = env.forge("run", "exec", "--resume", "RUN-0002")
    assert "pass" in r.stdout, r.stdout + r.stderr
    starts = [e for e in events(env, "RUN-0002") if e["kind"] == "agent_started" and e["agent"] == "AG-1"]
    assert [e["loop"] for e in starts] == [1, 1]


def test_new_warnings_become_user_decisions(env):
    kit = os.path.join(env.home, "kits", "warnkit")
    shutil.copytree(os.path.join(os.path.dirname(__file__), "..", "skills", "forge", "kits", "web"), kit)
    with open(os.path.join(kit, "warn_reader.py"), "w") as fh:
        fh.write('''import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
r = subprocess.run([sys.executable, os.path.join(here, "..", "_lib", "junit.py")] + args, capture_output=True, text=True)
res = json.loads(r.stdout)
res["warnings"].append({"tool_id": "W-42", "file": "src/slug.py", "line": 1, "text": "unused import", "severity": "warning"})
print(json.dumps(res))
''')
    k = yaml.safe_load(open(os.path.join(kit, "kit.yaml")))
    k["name"] = "warnkit"
    k["checks"]["tests"]["reader"] = "warn_reader.py"
    yaml.safe_dump(k, open(os.path.join(kit, "kit.yaml"), "w"))
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    setup(env, kit="warnkit")
    assert "pass" in env.forge("run", "exec", "IT-001").stdout
    decs = [d for d in (yaml.safe_load(open(os.path.join(env.path(".forge", "decisions"), f)))
                        for f in os.listdir(env.path(".forge", "decisions"))) if d["kind"] == "warning"]
    assert len(decs) == 1 and decs[0]["status"] == "open" and decs[0]["warning"]["tool_id"] == "W-42"
    env.forge("decide", decs[0]["id"], "accept", "--why", "the import is used by a later iteration", "--expires", "2.0")
    import kits  # noqa: F401  (accepted warnings are no longer new)
    os.chdir(env.root)
    import ledger as L
    assert L.accepted_warnings()[0]["tool_id"] == "W-42"


DRAFT2 = {
    "title": "Shout",
    "requirements": [{"title": "Shout text", "description": "Uppercase a title.",
                      "acceptance": [{"text": "uppercases", "check": "test"},
                                     {"text": "works with the real greeting service", "check": "manual"}]}],
    "design": {"summary": "shout() in src/shout.py.", "files": [{"path": "src/shout.py", "change": "new"}],
               "diagram": {"nodes": [{"id": "shout", "label": "shout()"}], "edges": []}},
    "decisions": [], "pipeline": {"template": "feature", "agents": [{"id": "AG-2", "owns": ["src/**"]}]},
}
SHOUT_TESTS = '''import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_REQ_002_a_uppercases():
    from shout import shout
    from slug import slugify  # the earlier iteration's code must be here: this build is stacked on it
    assert shout(slugify("hi there")) == "HI-THERE"
'''


def test_builds_stack_on_work_waiting_for_validation_and_are_accepted_in_order(env):
    env.scenario({"rules": [
        {"match": "Shout text", "sequence": [
            {"writes": {"tests/test_shout.py": SHOUT_TESTS}, "result": {**report(), "simulated": ["greeting API"]}},
            {"writes": {"src/shout.py": "URL = 'https://api.greetings.example.net/v1'\n\ndef shout(t):\n    return t.upper()\n"},
             "result": report()}]},
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    setup(env)
    assert "pass" in env.forge("run", "exec", "IT-001").stdout
    env.forge("it", "new", "Shout")
    path = os.path.join(env.home, "draft2.json")
    json.dump(DRAFT2, open(path, "w"))
    env.forge("it", "draft", "IT-002", "--from-file", path)
    env.forge("it", "approve", "IT-002")
    r = env.forge("run", "exec", "IT-002")
    assert "pass" in r.stdout, r.stdout + r.stderr  # its test imports IT-001's slug.py: only true when stacked
    meta = y(env, "runs", "RUN-0002", "run.yaml")
    assert meta["stacked_on"] == ["IT-001"] and meta["commits"]["base"] == y(env, "runs", "RUN-0001", "run.yaml")["commits"]["end"]
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "forge", "scripts"))
    import ledger as L
    cwd = os.getcwd()
    os.chdir(env.root)
    try:
        pend = L.pending_builds()
        assert [x["iteration"] for x in pend] == ["IT-001", "IT-002"]
        assert pend[1]["simulated"][0] == "greeting API" and any("greetings.example.net" in x for x in pend[1]["simulated"])
        assert L.code_root() == pend[1]["worktree"]  # drafts and the chat read the newest build
    finally:
        os.chdir(cwd)
    # accepting out of order is refused; in order, both merge
    assert "accept IT-001 first" in env.forge("it", "validate", "IT-002", "--ok", ok=False).stderr
    env.forge("it", "validate", "IT-001", "--ok")
    env.forge("it", "validate", "IT-002", "--ok")
    assert os.path.exists(env.path("src", "slug.py")) and os.path.exists(env.path("src", "shout.py"))
    assert y(env, "iterations", "IT-002.yaml")["step"] == "review"


def test_one_build_at_a_time_per_version(env):
    env.scenario({"rules": [{"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report(),
                             "sleep": 3},
                            {"match": "a builder", "writes": {"src/slug.py": RIGHT}, "result": report()}]})
    setup(env)
    env.forge("run", "exec", "IT-001", "--detach")
    env.forge("it", "new", "Shout")
    path = os.path.join(env.home, "draft2.json")
    json.dump(DRAFT2, open(path, "w"))
    env.forge("it", "draft", "IT-002", "--from-file", path)
    env.forge("it", "approve", "IT-002")
    import time
    time.sleep(1)
    assert "still building" in env.forge("run", "exec", "IT-002", ok=False).stderr


STALE = '''import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_REQ_001_c_joins_with_underscores():
    from slug import slugify
    assert slugify("A B") == "a_b"   # what an earlier version did; a later decision changed it to "-"
'''
SHOUT = "def shout(t):\n    return t.upper()\n"


def build_and_accept_it001(env, extra_rules=()):
    env.scenario({"rules": list(extra_rules) + [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    setup(env)
    env.forge("run", "exec", "IT-001")
    env.forge("it", "validate", "IT-001", "--ok")


def plan_shout(env, max_loops=None):
    if max_loops:
        cfg = y(env, "forge.yaml")
        cfg["budget"]["max_loops"] = max_loops
        yaml.safe_dump(cfg, open(env.path(".forge", "forge.yaml"), "w"))
    env.forge("it", "new", "Shout")
    d = json.loads(json.dumps(DRAFT2))
    d["requirements"][0]["acceptance"] = d["requirements"][0]["acceptance"][:1]
    path = os.path.join(env.home, "draft2.json")
    json.dump(d, open(path, "w"))
    env.forge("it", "draft", "IT-002", "--from-file", path)
    env.forge("it", "approve", "IT-002")


def test_a_stale_test_is_changed_only_with_the_users_approval_and_asking_costs_no_loop(env):
    shout_tests = SHOUT_TESTS.replace("    from slug import slugify  # the earlier iteration's code must be here: this build is stacked on it\n", "") \
                             .replace("shout(slugify(\"hi there\")) == \"HI-THERE\"", "shout(\"hi\") == \"HI\"")
    change = {"file": "tests/test_stale.py", "test": "test_REQ_001_c_joins_with_underscores", "why": "DEC-001 joins with -",
              "old": '== "a_b"', "new": '== "a-b"'}
    build_and_accept_it001(env, [
        {"match": "Shout text", "sequence": [
            {"writes": {"tests/test_shout.py": shout_tests}, "result": report()},
            {"writes": {"src/shout.py": SHOUT}, "result": {**report(), "test_changes": [change]}},
            {"result": report()}]}])
    open(env.path("tests", "test_stale.py"), "w").write(STALE)
    git(env.root, "add", "-A")
    git(env.root, "commit", "-qm", "an old test")
    plan_shout(env, max_loops=1)
    out = env.forge("run", "exec", "IT-002").stdout
    assert "waiting" in out
    ev = events(env, "RUN-0002")
    base = [e for e in ev if e["kind"] == "baseline"][0]
    assert any("test_REQ_001_c" in t for t in base["failed"])
    tests_prompt = open(env.path(".forge", "runs", "RUN-0002", "prompts", "AG-1-loop1.md")).read()
    assert "test_lowercases_and_joins" in tests_prompt.replace("REQ_001_a_", "") and "already fail" in tests_prompt
    st = json.loads(env.forge("status", "--json").stdout)
    tc = [a for a in st["actions"] if a["kind"] == "test_change"][0]
    assert tc["id"] == "TC-1" and tc["old"] == '== "a_b"'
    r = env.forge("it", "test-change", "IT-002", "TC-1", "--approve", "--reason", "the later decision wins")
    assert "approved" in r.stdout
    dec = [d for d in (yaml.safe_load(open(f)) for f in __import__("glob").glob(env.path(".forge", "decisions", "*.yaml")))
           if d["title"].startswith("Change the test")][0]
    assert dec["chosen"] == "change" and dec["decided_by"] == "user" and dec["rationale"] == "the later decision wins"
    r = env.forge("run", "exec", "--resume", "RUN-0002")
    assert "pass" in r.stdout, r.stdout + r.stderr  # max_loops 1: the round spent asking did not count
    loop2 = open(env.path(".forge", "runs", "RUN-0002", "prompts", "AG-2-loop2.md")).read()
    assert "approved; Forge made the change" in loop2
    wt = y(env, "runs", "RUN-0002", "run.yaml")["integration"]["worktree"]
    assert '== "a-b"' in open(os.path.join(wt, "tests", "test_stale.py")).read()


def test_a_regression_of_an_earlier_requirement_blocks_the_builder(env):
    shout_tests = SHOUT_TESTS.replace("    from slug import slugify  # the earlier iteration's code must be here: this build is stacked on it\n", "") \
                             .replace("shout(slugify(\"hi there\")) == \"HI-THERE\"", "shout(\"hi\") == \"HI\"")
    build_and_accept_it001(env, [
        {"match": "a regression", "writes": {"src/slug.py": RIGHT}, "result": report()},
        {"match": "Shout text", "sequence": [
            {"writes": {"tests/test_shout.py": shout_tests}, "result": report()},
            {"writes": {"src/shout.py": SHOUT, "src/slug.py": WRONG}, "result": report()}]}])
    plan_shout(env)
    assert "pass" in env.forge("run", "exec", "IT-002").stdout
    fb = [e for e in events(env, "RUN-0002") if e["kind"] == "agent_feedback"]
    assert len(fb) == 1 and "test_REQ_001_b" in fb[0]["feedback"] and "regression" in fb[0]["feedback"]
