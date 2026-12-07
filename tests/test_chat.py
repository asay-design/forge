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


def test_answers_fill_knowledge_by_version(env):
    kn = {"title": "Where slug rules come from", "topic": "text", "body": "Slugs keep letters and digits; here src/slug.py uses re."}
    env.scenario({"rules": [
        {"match": "What is a slug", "sequence": [{"result": "x", "structured": {
            "answer": "A URL-safe name.", "summary": "Slugs explained.", "knowledge": [kn]}}]},
        {"match": "and digits\\?", "sequence": [{"result": "x", "structured": {
            "answer": "Digits stay.", "summary": "Slugs keep digits.", "knowledge": [{**kn, "id": "KN-001", "body": "Letters and digits stay."}]}}]},
    ]})
    setup(env)
    out = env.forge("chat", "ask", "What is a slug?", "--ref", "IT-001").stdout
    cid = out.split("[")[-1].split(" ")[0]
    k = yaml.safe_load(open(env.path(".forge", "knowledge", "KN-001.yaml")))
    assert k["version"] == "V-01" and k["iteration"] == "IT-001" and k["question"] == "What is a slug?"
    # a follow-up that extends this version's entry updates it and keeps the earlier wording
    env.forge("chat", "ask", "and digits?", "--consult", cid)
    assert "KN-001" in env.calls()[-1]["prompt"]
    k = yaml.safe_load(open(env.path(".forge", "knowledge", "KN-001.yaml")))
    assert k["body"] == "Letters and digits stay." and k["history"][0]["body"].startswith("Slugs keep")
    assert not os.path.exists(env.path(".forge", "knowledge", "KN-002.yaml"))
    env.forge("chat", "close", cid)
    note = yaml.safe_load(open(env.path(".forge", "notes", "NC-001.yaml")))
    assert note["knowledge"] == ["KN-001"]
    assert yaml.safe_load(open(env.path(".forge", "knowledge", "KN-001.yaml")))["note"] == "NC-001"
    # the next question sees it in the stable project record
    assert "KN-001 [text] Where slug rules come from (this version)" in env.forge("chat", "context").stdout
    assert "KN-001" in env.forge("chat", "knowledge", "--version", "V-01").stdout
    assert env.forge("check").returncode == 0


def test_chat_proposes_actions_and_only_applying_changes_the_record(env):
    acts = [{"type": "new_version", "params": {"label": "1.1", "name": "Polish"}, "why": "next round"},
            {"type": "new_iteration", "params": {"title": "Unicode slugs", "description": "Transliterate accents."}, "why": "asked"},
            {"type": "decide", "params": {"id": "DEC-001", "choice": "B"}}]  # not in the catalog: dropped
    env.scenario({"rules": [{"match": "next version", "sequence": [{"result": "x", "structured": {
        "answer": "Here is a plan.", "summary": "Planned 1.1.", "actions": acts}}]}]})
    setup(env)
    out = env.forge("chat", "ask", "Plan the next version: unicode slugs").stdout
    cid = out.split("[")[-1].split(" ")[0]
    c = json.load(open(env.path(".forge", "chat", cid + ".json")))
    assert [a["type"] for a in c["turns"][0]["actions"]] == ["new_version", "new_iteration"]
    assert not os.path.exists(env.path(".forge", "versions", "V-02.yaml"))  # nothing happened yet
    assert "V-02" in env.forge("chat", "apply", cid, "0", "0").stdout
    r = env.forge("chat", "apply", cid, "0", "1")
    assert "IT-002" in r.stdout, r.stderr
    it = yaml.safe_load(open(env.path(".forge", "iterations", "IT-002.yaml")))
    assert it["version"] == "V-02" and it["step"] == "spec" and it["description"] == "Transliterate accents."
    assert "already applied" in env.forge("chat", "apply", cid, "0", "1", ok=False).stderr
    env.forge("chat", "close", cid)
    note = yaml.safe_load(open(env.path(".forge", "notes", "NC-001.yaml")))
    assert len(note["applied"]) == 2 and "V-02" in note["effect"]
