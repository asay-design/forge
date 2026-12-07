#!/usr/bin/env python3
"""Stand-in for `claude -p`, used by the tests and the demo (FORGE_CLAUDE_CLI points here).

It reads the prompt on stdin and answers from a scenario file, so runner and chat code
can be exercised without spending tokens.

Environment:
  FAKE_CLAUDE_SCENARIO  JSON file: {"rules": [rule, ...], "default": response}
  FAKE_CLAUDE_LOG       JSONL file: one line per call (argv, prompt, cwd, matched rule)
  FAKE_CLAUDE_STATE     JSON file used to count calls per rule (for "sequence")
  FAKE_CLAUDE_LOGGED_OUT=1  answer like a CLI that has no login

A rule: {"match": "<regex on the prompt>", "sequence": [response, ...]} or the response
fields inline. The n-th call that matches a rule gets sequence[n] (the last one repeats).

A response may contain:
  writes       {"path": "content"}     files to write, relative to the cwd (through the
                                       PreToolUse hooks given in --settings, like Claude)
  tool_uses    [{"name": "Read", "input": {...}}]   extra activity to report
  result       text (or an object, serialised as JSON) for the final answer
  structured   object returned as structured_output (for --json-schema calls)
  usage        {"input_tokens": n, "output_tokens": n, "cache_read_input_tokens": n,
                "cache_creation_input_tokens": n}
  sleep        seconds to wait before answering (per streamed step in stream-json)
  exit         process exit code (default 0)
  error        make it an error result with this text
  commit       true: `git add -A && git commit` in the cwd after writing
  bash_writes  {"path": "content"}     files written without hooks (like a shell command would)
"""
import json
import os
import re
import subprocess
import sys
import time
import uuid

DEFAULT_USAGE = {"input_tokens": 1200, "output_tokens": 300,
                 "cache_read_input_tokens": 8000, "cache_creation_input_tokens": 2000}


def args_of(argv):
    out, i = {"flags": set()}, 0
    takes = {"--model", "--effort", "--output-format", "--tools", "--settings", "--resume", "-r",
             "--session-id", "--json-schema", "--system-prompt", "--permission-mode", "--append-system-prompt",
             "--add-dir", "--max-budget-usd", "--input-format", "--fallback-model"}
    while i < len(argv):
        a = argv[i]
        if a in takes and i + 1 < len(argv):
            out[a.lstrip("-")] = argv[i + 1]
            i += 2
            continue
        out["flags"].add(a)
        i += 1
    return out


def load(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, TypeError):
        return default


def pick(scenario, prompt):
    state_path = os.environ.get("FAKE_CLAUDE_STATE")
    state = load(state_path, {}) if state_path else {}
    for i, rule in enumerate(scenario.get("rules") or []):
        if re.search(rule.get("match", ""), prompt, re.S):
            n = state.get(str(i), 0)
            state[str(i)] = n + 1
            if state_path:
                with open(state_path, "w", encoding="utf-8") as fh:
                    json.dump(state, fh)
            seq = rule.get("sequence")
            resp = seq[min(n, len(seq) - 1)] if seq else rule
            return i, resp
    return None, scenario.get("default") or {}


def hooks_for(settings):
    if not settings:
        return []
    data = load(settings, None) if os.path.exists(settings) else json.loads(settings)
    out = []
    for h in ((data or {}).get("hooks") or {}).get("PreToolUse") or []:
        for x in h.get("hooks") or []:
            out.append((h.get("matcher", ""), x.get("command")))
    return out


def allowed(hooks, tool, tool_input):
    for matcher, cmd in hooks:
        if matcher and not re.fullmatch(matcher, tool):
            continue
        r = subprocess.run(cmd, shell=True, input=json.dumps({"tool_name": tool, "tool_input": tool_input}),
                           capture_output=True, text=True)
        if r.returncode == 2:
            return False, r.stderr.strip()
    return True, ""


def emit(line):
    print(json.dumps(line), flush=True)


def main():
    if sys.argv[1:3] == ["auth", "status"]:
        print(json.dumps({"loggedIn": not os.environ.get("FAKE_CLAUDE_LOGGED_OUT"), "authMethod": "fake"}))
        return 0
    a = args_of(sys.argv[1:])
    prompt = sys.stdin.read()
    log = os.environ.get("FAKE_CLAUDE_LOG")
    if os.environ.get("FAKE_CLAUDE_LOGGED_OUT"):
        out = {"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login",
               "usage": {k: 0 for k in DEFAULT_USAGE}}
        print(json.dumps(out))
        return 1
    scenario = load(os.environ.get("FAKE_CLAUDE_SCENARIO"), {})
    rule, resp = pick(scenario, prompt)
    session = a.get("session-id") or a.get("resume") or a.get("r") or str(uuid.uuid4())
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"argv": sys.argv[1:], "prompt": prompt, "cwd": os.getcwd(), "rule": rule}) + "\n")
    stream = a.get("output-format") == "stream-json"
    usage = {**DEFAULT_USAGE, **(resp.get("usage") or {})}
    hooks = hooks_for(a.get("settings"))
    if stream:
        emit({"type": "system", "subtype": "init", "session_id": session, "model": a.get("model")})
    denied = []
    steps = [{"name": t["name"], "input": t.get("input") or {}} for t in resp.get("tool_uses") or []]
    steps += [{"name": "Write", "input": {"file_path": path, "content": content}}
              for path, content in (resp.get("writes") or {}).items()]
    share = {k: v // max(1, len(steps) + 1) for k, v in usage.items()}
    for st in steps:
        if resp.get("sleep"):
            time.sleep(float(resp["sleep"]))
        ok, why = (True, "")
        if st["name"] in ("Write", "Edit"):
            ok, why = allowed(hooks, st["name"], st["input"])
            if ok:
                path = st["input"]["file_path"]
                os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(st["input"]["content"])
            else:
                denied.append(st["input"]["file_path"])
        if stream:
            tid = "toolu_" + uuid.uuid4().hex[:8]
            emit({"type": "assistant", "session_id": session, "message": {
                "content": [{"type": "tool_use", "id": tid, "name": st["name"],
                             "input": {k: v for k, v in st["input"].items() if k != "content"}}],
                "usage": share}})
            emit({"type": "user", "session_id": session, "message": {"content": [
                {"type": "tool_result", "tool_use_id": tid, "is_error": not ok,
                 "content": why or "ok"}]}})
    for path, content in (resp.get("bash_writes") or {}).items():
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        if stream:
            emit({"type": "assistant", "session_id": session, "message": {"content": [
                {"type": "tool_use", "id": "toolu_bash", "name": "Bash", "input": {"command": f"echo > {path}"}}],
                "usage": share}})
    if resp.get("sleep") and not steps:
        time.sleep(float(resp["sleep"]))
    if resp.get("commit"):
        subprocess.run(["git", "add", "-A"], capture_output=True)
        subprocess.run(["git", "-c", "user.name=fake", "-c", "user.email=fake@example.invalid",
                        "commit", "-qm", "fake agent work"], capture_output=True)
    result = resp.get("result", "done")
    if not isinstance(result, str):
        result = "Report:\n```json\n" + json.dumps(result) + "\n```"
    out = {"type": "result", "subtype": "error" if resp.get("error") else "success",
           "is_error": bool(resp.get("error")), "result": resp.get("error") or result,
           "session_id": session, "usage": usage, "total_cost_usd": 0.0, "num_turns": len(steps) + 1}
    if resp.get("structured") is not None:
        out["structured_output"] = resp["structured"]
    if denied:
        out["denied"] = denied
    emit(out) if stream else print(json.dumps(out))
    return int(resp.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
