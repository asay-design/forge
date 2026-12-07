"""The fake CLI behaves like `claude -p` closely enough for the runner and chat tests."""
import json
import subprocess
import sys

from conftest import FAKE


def run(env, prompt, *args):
    r = subprocess.run([sys.executable, FAKE, "-p", *args], input=prompt, capture_output=True, text=True,
                       cwd=env.root, env=env.env)
    return r


def test_json_result_with_usage_and_structured_output(env):
    env.scenario({"rules": [{"match": "hello", "result": "hi", "structured": {"answer": "hi"}}]})
    r = run(env, "hello there", "--output-format", "json")
    out = json.loads(r.stdout)
    assert out["result"] == "hi" and out["structured_output"] == {"answer": "hi"}
    assert out["usage"]["cache_read_input_tokens"] > 0
    assert env.calls()[0]["rule"] == 0


def test_sequence_and_stream_with_writes(env):
    env.scenario({"rules": [{"match": "build", "sequence": [
        {"writes": {"a.txt": "one"}, "result": {"ok": 1}},
        {"writes": {"a.txt": "two"}, "result": {"ok": 2}}]}]})
    r1 = run(env, "build it", "--output-format", "stream-json")
    lines = [json.loads(x) for x in r1.stdout.splitlines()]
    assert lines[0]["type"] == "system" and lines[-1]["type"] == "result"
    assert any(l["type"] == "assistant" for l in lines)
    assert env.read("a.txt") == "one"
    run(env, "build again", "--output-format", "stream-json")
    assert env.read("a.txt") == "two"


def test_pre_tool_use_hook_can_deny_a_write(env, tmp_path):
    hook = tmp_path / "deny.sh"
    hook.write_text("#!/bin/sh\necho 'outside owns' >&2\nexit 2\n")
    hook.chmod(0o755)
    settings = json.dumps({"hooks": {"PreToolUse": [{"matcher": "Write|Edit", "hooks": [
        {"type": "command", "command": str(hook)}]}]}})
    env.scenario({"default": {"writes": {"secret.txt": "x"}}})
    r = run(env, "anything", "--output-format", "json", "--settings", settings)
    out = json.loads(r.stdout)
    assert out["denied"] == ["secret.txt"]
    assert not (tmp_path / "product" / "secret.txt").exists()


def test_logged_out(env):
    env.env["FAKE_CLAUDE_LOGGED_OUT"] = "1"
    r = run(env, "x", "--output-format", "json")
    assert r.returncode == 1 and "Not logged in" in json.loads(r.stdout)["result"]
