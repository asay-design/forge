"""Decisions that no longer apply, and tokens by phase including Claude Code sessions in the project folder."""
import datetime as dt
import json
import os
import re

import yaml

from test_runner import RIGHT, TESTS, report, setup, y


def test_withdraw_keeps_the_decision_but_stops_it_waiting(env):
    setup(env)
    env.forge("reopen", "DEC-001", "--reason", "mine")
    assert any(a["kind"] == "decision" for a in json.loads(env.forge("status", "--json").stdout)["actions"])
    assert "say why" in env.forge("withdraw", "DEC-001", "--reason", " ", ok=False).stderr
    env.forge("withdraw", "DEC-001", "--reason", "everything works")
    d = y(env, "decisions", "DEC-001.yaml")
    assert d["status"] == "withdrawn" and d["withdrawn"]["reason"] == "everything works" and d["history"][-1]["status"] == "open"
    assert not any(a["kind"] == "decision" for a in json.loads(env.forge("status", "--json").stdout)["actions"])
    assert env.forge("check").returncode == 0


def test_dropping_an_iteration_withdraws_its_open_decisions(env):
    setup(env)
    env.forge("reopen", "DEC-001", "--reason", "mine")
    env.forge("it", "drop", "IT-001", "--reason", "not needed")
    d = y(env, "decisions", "DEC-001.yaml")
    assert d["status"] == "withdrawn" and d["withdrawn"]["by"] == "forge" and "IT-001 was dropped" in d["withdrawn"]["reason"]


def transcript(path, entry, msgs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        for i, (ts, out) in enumerate(msgs):
            for _ in range(2):  # stream chunks repeat the message's usage: count it once
                fh.write(json.dumps({"type": "assistant", "sessionId": "s1", "entrypoint": entry, "timestamp": ts,
                                     "message": {"id": f"m{i}", "usage": {"input_tokens": 10, "output_tokens": out,
                                                                          "cache_read_input_tokens": 1000}}}) + "\n")


def test_tokens_by_phase_count_claude_code_sessions_in_the_planning_of_their_iteration(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
    ]})
    setup(env)
    env.forge("run", "exec", "IT-001")
    env.forge("it", "new", "Shout")  # IT-002 is being planned from now on
    projects = os.path.join(env.home, "claude-projects")
    env.env["FORGE_CLAUDE_PROJECTS"] = projects
    folder = os.path.join(projects, re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(env.root)))
    now = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
    transcript(os.path.join(folder, "s1.jsonl"), "claude-desktop", [(now, 100), (now, 200)])
    transcript(os.path.join(folder, "forge-own.jsonl"), "sdk-cli", [(now, 9999)])  # Forge's own calls: already counted
    out = env.forge("usage", "--import").stdout
    assert "imported" in out
    data = yaml.safe_load(open(env.path(".forge", "usage", "sessions.yaml")))
    s = data["sessions"]["s1.jsonl"]
    assert list(s["buckets"]) == ["V-01/IT-002"] and s["buckets"]["V-01/IT-002"]["output"] == 300 and s["messages"] == 2
    assert "forge-own.jsonl" not in data["sessions"]
    assert "no new session activity" in env.forge("usage", "--import").stdout  # unchanged files are not read again
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "forge", "scripts"))
    import usage
    cwd = os.getcwd()
    os.chdir(env.root)
    try:
        b = usage.breakdown()
    finally:
        os.chdir(cwd)
    it2 = b["iterations"]["IT-002"]["planning"]
    assert it2["parts"]["Claude Code sessions"]["total"] == 20 + 300 + 2000
    assert b["iterations"]["IT-001"]["building"]["total"] > 0
    assert b["phases"]["planning"]["parts"]["Claude Code sessions"]["total"] == 2320


def test_redraft_never_reuses_ids_and_keeps_the_users_decisions(env):
    draft = json.loads(json.dumps(__import__("test_runner").DRAFT))
    draft["decisions"].append({"title": "Where slugs are shown", "kind": "user",
                               "options": [{"key": "A", "name": "URL"}, {"key": "B", "name": "title"}]})
    env.scenario({"rules": [{"match": "Draft one Forge iteration", "structured": __import__("test_runner").DRAFT, "result": "d"}]})
    env.forge("init", "--kit", "web")
    env.forge("it", "new", "Make slugs")
    path = os.path.join(env.home, "d1.json")
    json.dump(draft, open(path, "w"))
    env.forge("it", "draft", "IT-001", "--from-file", path)
    env.forge("decide", "DEC-002", "A", "--why", "links must be readable")
    env.forge("it", "draft", "IT-001")  # Claude redrafts
    assert "DEC-002 Where slugs are shown: URL (their reason: links must be readable)" in env.calls()[-1]["prompt"]
    it = y(env, "iterations", "IT-001.yaml")
    assert it["decisions"] == ["DEC-002", "DEC-003"] and it["requirements"] == ["REQ-002"]
    assert y(env, "decisions", "DEC-001.yaml")["status"] == "superseded"  # Claude's earlier choice, kept as replaced
    assert y(env, "decisions", "DEC-002.yaml")["decided_by"] == "user"
    assert os.path.exists(env.path(".forge", "trash", "requirements", "REQ-001.yaml"))
    assert env.forge("check").returncode == 0


def test_dropping_a_fix_reopens_its_issue_which_can_be_closed(env):
    setup(env)
    import yaml as _y
    os.makedirs(env.path(".forge", "issues"), exist_ok=True)
    _y.safe_dump({"id": "ISS-001", "iteration": "IT-001", "version": "V-01", "text": "panel missing", "status": "open",
                  "date": "2026-12-07"}, open(env.path(".forge", "issues", "ISS-001.yaml"), "w"))
    env.forge("it", "new", "Fix the panel", "--fix", "ISS-001")
    assert y(env, "issues", "ISS-001.yaml")["status"] == "planned"
    env.forge("it", "drop", "IT-002", "--reason", "not a defect")
    assert y(env, "issues", "ISS-001.yaml")["status"] == "open"
    env.forge("issue", "close", "ISS-001", "--reason", "tried the wrong folder")
    x = y(env, "issues", "ISS-001.yaml")
    assert x["status"] == "wontfix" and x["closed"]["reason"] == "tried the wrong folder"
    assert env.forge("check").returncode == 0


def test_spend_is_in_dollars_at_each_models_api_price_and_old_budgets_convert(env):
    setup(env)
    import ledger as L
    u = {"input": 1_000_000, "output": 1_000_000, "cache_read": 1_000_000, "cache_write": 1_000_000}
    assert round(L.cost_of(u, "sonnet"), 4) == 14.6          # 2 + 10 + 0.10 + 2.5
    assert round(L.cost_of(u, "claude-opus-5-5"), 4) == 29.2  # 4 + 20 + 0.20 + 5
    assert round(L.cost_of(u, "haiku"), 4) == 0.735
    assert L.cost_of(u, "fable") > L.cost_of(u, "opus")
    cfg = y(env, "forge.yaml")
    cfg["pricing"] = {"sonnet": {"input": 3.0}}
    cfg["budget"] = {"per_iteration": 500000, "per_version": 800000, "max_loops": 3}  # an older ledger, in tokens
    cfg["runner"]["block_token_cap"] = 200000
    cfg["runner"].pop("usd_block_cap", None)
    yaml.safe_dump(cfg, open(env.path(".forge", "forge.yaml"), "w"))
    assert L.price("sonnet")["input"] == 3.0 and L.price("sonnet")["output"] == 10.0
    assert L.budget_usd() == {"per_iteration": 1.5, "per_version": 2.4, "block_cap": 0.6}  # tokens × agent input price
    assert L.convert_budget_to_usd() is True
    cfg = y(env, "forge.yaml")
    assert cfg["budget"] == {"max_loops": 3, "usd_per_iteration": 1.5, "usd_per_version": 2.4}
    assert cfg["runner"]["usd_block_cap"] == 0.6 and "block_token_cap" not in cfg["runner"]
    assert L.convert_budget_to_usd() is False
    st = json.loads(env.forge("status", "--json").stdout)
    assert st["usage"]["usd_per_iteration"] == 1.5 and "SPEND" in env.forge("status").stdout


def test_a_choice_unlike_the_drafts_assumption_asks_for_a_redraft_which_never_asks_it_again(env):
    """The draft writes requirements for one option (`assumed`); picking another flags a redraft. The redraft may word
    the same question again: Forge keeps the user's answer instead of asking twice."""
    TR = __import__("test_runner")
    q = {"title": "Where slugs are shown", "kind": "user", "assumed": "A",
         "options": [{"key": "A", "name": "URL"}, {"key": "B", "name": "title"}]}
    first = json.loads(json.dumps(TR.DRAFT))
    first["decisions"].append(q)
    again = json.loads(json.dumps(TR.DRAFT))
    again["decisions"].append({**q, "title": "Where the slugs are shown"})  # reworded, same question
    env.scenario({"rules": [{"match": "Draft one Forge iteration", "structured": again, "result": "d"}]})
    env.forge("init", "--kit", "web")
    env.forge("it", "new", "Make slugs")
    path = os.path.join(env.home, "d1.json")
    json.dump(first, open(path, "w"))
    env.forge("it", "draft", "IT-001", "--from-file", path)
    assert y(env, "decisions", "DEC-002.yaml")["assumed"] == "A"
    env.forge("decide", "DEC-002", "A", "--why", "as drafted")
    assert "redraft_for" not in y(env, "iterations", "IT-001.yaml")
    env.forge("decide", "DEC-002", "B", "--why", "titles read better")
    assert y(env, "iterations", "IT-001.yaml")["redraft_for"] == ["DEC-002"]
    import ledger as L
    assert any(a["kind"] == "redraft" and a["ref"] == "IT-001" for a in L.pending_actions())
    env.forge("it", "draft", "IT-001")
    it = y(env, "iterations", "IT-001.yaml")
    assert "redraft_for" not in it
    assert it["decisions"] == ["DEC-002", "DEC-003"]  # kept answer + Claude's implementation choice, no duplicate
    assert not os.path.exists(env.path(".forge", "decisions", "DEC-004.yaml"))


def test_a_draft_can_ask_the_pivotal_question_first_then_drafts_with_the_answer(env):
    TR = __import__("test_runner")
    pivotal = {"title": "One projection or a switcher", "kind": "user",
               "options": [{"key": "fixed", "name": "One fixed projection"}, {"key": "switch", "name": "A dropdown"}]}
    full = json.loads(json.dumps(TR.DRAFT))
    full["decisions"].append({**pivotal, "title": "One projection or a switcher between several"})  # asked again, reworded
    env.forge("init", "--kit", "web")
    env.forge("it", "new", "Change the projection")
    env.scenario({"rules": [{"match": "Draft one Forge iteration", "structured": {"title": "Projection", "ask_first": [pivotal]}, "result": "d"}]})
    out = env.forge("it", "draft", "IT-001").stdout
    assert "asks this before drafting" in out
    it = y(env, "iterations", "IT-001.yaml")
    assert it["step"] == "spec" and it["asked_first"] == ["DEC-001"] and it["requirements"] == []
    assert y(env, "decisions", "DEC-001.yaml")["pivotal"] is True
    assert "draft it now" not in json.dumps(json.loads(env.forge("status", "--json").stdout)["actions"])
    assert "answered: `forge.py it draft IT-001`" in env.forge("decide", "DEC-001", "switch", "--why", "compare them").stdout
    assert any(a["kind"] == "draft" for a in json.loads(env.forge("status", "--json").stdout)["actions"])
    env.scenario({"rules": [{"match": "Draft one Forge iteration", "structured": full, "result": "d"}]})
    env.forge("it", "draft", "IT-001")
    assert "One projection or a switcher: A dropdown" in env.calls()[-1]["prompt"]  # the answer goes into the draft
    it = y(env, "iterations", "IT-001.yaml")
    assert it["step"] == "design" and "asked_first" not in it
    assert it["decisions"][0] == "DEC-001" and len(it["decisions"]) == 2  # no second copy of the question
    assert env.forge("check").returncode == 0
