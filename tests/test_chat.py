"""Consultations: context packs, on-demand answers, follow-ups and the notes they leave."""
import json
import os

import yaml

from test_runner import DRAFT, report, setup, TESTS, RIGHT


def answer(text, summary, effect="none"):
    return {"result": "x", "structured": {"answer": text, "summary": summary, "effect": effect}}


def test_ask_follow_up_and_close_leaves_only_a_summary(env):
    env.scenario({"rules": [
        {"match": "The user asks", "sequence": [answer("Because re handles punctuation (DEC-001).", "Why regex: DEC-001.")]},
        {"match": "and str\\?", "sequence": [answer("str would need a loop.", "Why regex over str: one pass (DEC-001).")]},
    ]})
    setup(env)
    out = env.forge("chat", "ask", "Why a regex?", "--ref", "DEC-001").stdout
    assert "DEC-001" in out
    cid = out.split("[")[-1].split(" ")[0]
    first = env.calls()[-1]
    assert "Regex or str methods" in first["prompt"] and "--session-id" in first["argv"]
    assert "--strict-mcp-config" in first["argv"] and "Read,Grep,Glob" in first["argv"]
    env.forge("chat", "ask", "and str?", "--consult", cid)
    follow = env.calls()[-1]
    assert "--resume" in follow["argv"] and "Regex or str methods" not in follow["prompt"]  # no context resent
    assert os.path.exists(env.path(".forge", "chat", cid + ".json"))
    env.forge("chat", "close", cid)
    assert not os.path.exists(env.path(".forge", "chat", cid + ".json"))
    note = yaml.safe_load(open(env.path(".forge", "notes", "NC-001.yaml")))
    assert note["summary"] == "Why regex over str: one pass (DEC-001)." and note["ref"] == "DEC-001"
    assert note["iteration"] == "IT-001" and note["turns"] == 2 and note["usage"]["cache_read"] > 0
    assert "turns" not in json.dumps({k: v for k, v in note.items() if k != "turns"})
    # the next question about DEC-001 sees the earlier note
    pack = env.forge("chat", "context", "DEC-001").stdout
    assert "NC-001" in pack
    env.forge("note", "NC-001", "--summary", "Regex: one pass over the text.")
    assert yaml.safe_load(open(env.path(".forge", "notes", "NC-001.yaml")))["summary"].startswith("Regex")
    assert env.forge("check").returncode == 0


def test_context_pack_for_an_agent_of_a_run(env):
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT},
         "result": report(explanation="Uses re.findall over lowercase text.")},
    ]})
    setup(env)
    env.forge("run", "exec", "IT-001")
    pack = env.forge("chat", "context", "RUN-0001/AG-2").stdout
    assert "Builder" in pack and "edited" in pack and "re.findall" in pack


def test_status_reports_login_without_tokens(env):
    env.forge("init")
    assert "is logged in" in env.forge("chat", "status").stdout
    env.env["FAKE_CLAUDE_LOGGED_OUT"] = "1"
    assert "claude /login" in env.forge("chat", "status").stdout
    r = env.forge("chat", "ask", "hello", ok=False)
    assert "claude /login" in r.stderr
