"""The board server: state, safety checks, and the actions the page calls (fake CLI, no tokens)."""
import http.client
import json
import os
import socket
import threading
import time

import pytest

from test_runner import DRAFT, TESTS, RIGHT, report, setup


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def board(env, monkeypatch):
    for k, v in env.env.items():
        if k.startswith(("FORGE_", "FAKE_")):
            monkeypatch.setenv(k, v)
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report()},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT}, "result": report()},
        {"match": "Draft one Forge iteration", "structured": DRAFT, "result": "d"},
    ], "default": {"structured": {"answer": "Because of DEC-001.", "summary": "Asked about DEC-001.", "effect": "none"}}})
    setup(env)
    import board_server
    port = free_port()
    srv = board_server.make_server(port)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    class B:
        def req(self, method, path, body=None, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            hdr = {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json", **(headers or {})}
            c.request(method, path, json.dumps(body) if body is not None else None, hdr)
            r = c.getresponse()
            data = r.read().decode()
            try:
                return r.status, json.loads(data)
            except ValueError:
                return r.status, data

        def wait_jobs(self, timeout=30):
            end = time.time() + timeout
            while time.time() < end:
                st = self.req("GET", "/api/state")[1]
                if not [j for j in st["jobs"].values() if not j.get("error")]:
                    return st
                time.sleep(0.2)
            raise AssertionError("jobs did not finish")
    yield B()
    srv.shutdown()


def test_state_has_everything_the_views_need(board):
    code, st = board.req("GET", "/api/state")
    assert code == 200
    for k in ("status", "versions", "iterations", "requirements", "decisions", "issues", "notes", "docs", "pipelines",
              "runs", "kit", "consultations", "jobs", "tags", "depth", "cli"):
        assert k in st, k
    assert st["iterations"]["IT-001"]["step"] == "build"
    assert st["kit"]["name"] == "web" and "tests" in st["kit"]["checks"]
    assert st["pipelines"]["PIPE-IT-001"]["check"]["errors"] == []
    assert st["cli"]["logged_in"] is True


def test_refuses_other_hosts_and_origins(board):
    assert board.req("GET", "/api/state", headers={"Host": "evil.example:80"})[0] == 403
    code, _ = board.req("POST", "/api/budget", {"usd_per_iteration": 1}, headers={"Origin": "http://evil.example"})
    assert code == 403


def test_build_decide_and_ask_from_the_board(board, env):
    code, r = board.req("POST", "/api/run/start", {"id": "IT-001"})
    assert code == 200 and r["run"] == "RUN-0001"
    end = time.time() + 60
    while time.time() < end:
        st = board.req("GET", "/api/state")[1]
        if st["iterations"]["IT-001"]["step"] == "validate":
            break
        time.sleep(0.3)
    assert st["iterations"]["IT-001"]["step"] == "validate"
    code, detail = board.req("GET", "/api/run/RUN-0001")
    assert any(e["kind"] == "agent_activity" for e in detail["events"])
    assert board.req("POST", "/api/reopen", {"id": "DEC-001", "reason": "mine"})[0] == 200
    assert board.req("POST", "/api/decide", {"id": "DEC-001", "choice": "B", "why": "readability"})[0] == 200
    assert board.req("POST", "/api/decide", {"id": "DEC-001", "choice": "Z", "why": "x"})[0] == 400
    code, r = board.req("POST", "/api/chat/ask", {"text": "Why?", "ref": "DEC-001"})
    assert code == 200
    st = board.wait_jobs()
    c = st["consultations"][0]
    assert c["turns"][0]["a"] == "Because of DEC-001."
    code, r = board.req("POST", "/api/chat/close", {"consult": c["id"]})
    assert r["note"] == "NC-001"
    code, ctx = board.req("GET", "/api/context/DEC-001")
    assert "NC-001" in ctx


def test_new_iteration_is_drafted_in_the_background(board):
    code, r = board.req("POST", "/api/it/new", {"description": "Slugs again"})
    assert code == 200
    st = board.wait_jobs()
    it = st["iterations"][r["id"]]
    assert it["step"] == "design" and it["requirements"]


def test_version_close_and_snapshot(board, env):
    assert board.req("POST", "/api/version/close", {"force": True})[1]["tag"] == "v1.0"
    code, snap = board.req("GET", "/api/at/v1.0")
    assert code == 200 and "DEC-001" in snap["decisions"]
    assert board.req("GET", "/api/at/v9.9")[0] == 404
    assert board.req("GET", "/api/run/RUN-0001/prompts/..%2Fsecret")[0] == 404


def test_chat_actions_and_knowledge_from_the_board(board, env):
    env.scenario({"rules": [{"match": "The user asks", "structured": {
        "answer": "Done as a plan.", "summary": "s", "knowledge": [{"title": "What a slug is", "topic": "text", "body": "b"}],
        "actions": [{"type": "set_budget", "params": {"usd_per_iteration": 2.5}, "why": "w"}]}, "result": "x"}]})
    assert board.req("POST", "/api/chat/ask", {"text": "Raise the budget"})[0] == 200
    st = board.wait_jobs()
    c = st["consultations"][0]
    assert c["turns"][0]["actions"][0]["status"] == "proposed" and "KN-001" in st["knowledge"]
    assert st["config"]["budget"]["usd_per_iteration"] != 2.5
    code, r = board.req("POST", "/api/chat/apply", {"consult": c["id"], "turn": 0, "index": 0})
    assert code == 200 and r["status"] == "applied"
    st = board.req("GET", "/api/state")[1]
    assert st["config"]["budget"]["usd_per_iteration"] == 2.5
    assert board.req("POST", "/api/knowledge/edit", {"id": "KN-001", "body": "edited"})[0] == 200
    assert board.req("POST", "/api/knowledge/delete", {"id": "KN-001"})[0] == 200
    assert "KN-001" not in board.req("GET", "/api/state")[1]["knowledge"]


def test_try_it_runs_the_build_waiting_for_validation(board, env):
    import urllib.request
    code, r = board.req("POST", "/api/run/start", {"id": "IT-001"})
    end = time.time() + 60
    while time.time() < end and board.req("GET", "/api/state")[1]["iterations"]["IT-001"]["step"] != "validate":
        time.sleep(0.3)
    st = board.req("GET", "/api/state")[1]
    assert [x["iteration"] for x in st["pending_builds"]] == ["IT-001"]
    # the web kit finds nothing to start in this build (no serve.py, no index.html) and says how to set it
    code, r = board.req("POST", "/api/try/start", {"id": "IT-001"})
    assert code == 400 and "serve" in r["error"]
    assert board.req("POST", "/api/kit/settings", {"settings": {"serve": "python3 -m http.server {port} --bind 127.0.0.1"}})[0] == 200
    code, r = board.req("POST", "/api/try/start", {"id": "IT-001"})
    assert code == 200 and r["alive"] and r["includes"] == ["IT-001"], r
    wt = st["pending_builds"][0]["worktree"]
    listing = urllib.request.urlopen(r["url"], timeout=10).read().decode()
    assert "src/" in listing and r["argv"][-1] == "127.0.0.1"  # served from the build's own folder
    assert board.req("GET", "/api/state")[1]["tries"]["IT-001"]["alive"]
    assert board.req("POST", "/api/try/stop", {"id": "IT-001"})[0] == 200
    assert "IT-001" not in board.req("GET", "/api/state")[1]["tries"]
    assert os.path.isdir(wt)


def test_try_it_values_and_issue_actions_from_the_board(board, env):
    assert board.req("POST", "/api/try/env", {"name": "SLUG_KEY", "value": "s3cret"})[1]["names"] == ["SLUG_KEY"]
    st = board.req("GET", "/api/state")[1]
    assert st["try_env"] == ["SLUG_KEY"] and "s3cret" not in json.dumps(st)  # names only, never the value
    assert board.req("POST", "/api/try/env", {"name": "bad name", "value": "x"})[0] == 400
    import yaml
    os.makedirs(env.path(".forge", "issues"), exist_ok=True)
    yaml.safe_dump({"id": "ISS-001", "iteration": "IT-001", "version": "V-01", "text": "t", "status": "unconfirmed",
                    "fixed_by": "IT-001", "date": "2026-12-07"}, open(env.path(".forge", "issues", "ISS-001.yaml"), "w"))
    assert board.req("POST", "/api/issue/reopen", {"id": "ISS-001", "text": "still there"})[0] == 200
    st = board.req("GET", "/api/state")[1]
    assert st["issues"]["ISS-001"]["status"] == "open" and st["issues"]["ISS-001"]["attempts"][0]["still"] == "still there"
    assert board.req("POST", "/api/issue/confirm", {"id": "ISS-001"})[0] == 400


def test_run_any_version_from_its_own_checkout(board, env):
    """Run starts the product as a version left it, outside the project folder, with the kit's try command."""
    import urllib.request
    assert board.req("POST", "/api/kit/settings", {"settings": {"serve": "python3 -m http.server {port} --bind 127.0.0.1"}})[0] == 200
    st = board.req("GET", "/api/state")[1]
    assert st["kit"]["can_run"] is True and st["kit"]["run_label"]
    with open(env.path("only-in-v1.txt"), "w") as fh:
        fh.write("v1\n")
    import subprocess
    subprocess.run(["git", "add", "-A"], cwd=env.root, check=True)
    subprocess.run(["git", "commit", "-qm", "v1 content"], cwd=env.root, check=True, env=env.env)
    assert board.req("POST", "/api/version/close", {"force": True})[0] == 200
    os.remove(env.path("only-in-v1.txt"))  # the project moves on; the closed version still has it
    code, r = board.req("POST", "/api/try/start", {"version": "V-01"})
    assert code == 200 and r["alive"] and r["commit"], r
    assert not r["worktree"].startswith(env.root)
    assert "only-in-v1.txt" in urllib.request.urlopen(r["url"], timeout=10).read().decode()
    assert board.req("GET", "/api/state")[1]["tries"]["V-01"]["alive"]
    assert board.req("POST", "/api/try/stop", {"id": "V-01"})[0] == 200


def test_answering_the_question_asked_first_starts_the_draft(board, env):
    pivotal = {"title": "Fixed or switcher", "kind": "user", "options": [{"key": "a", "name": "fixed"}, {"key": "b", "name": "switcher"}]}
    env.scenario({"rules": [{"match": "Draft one Forge iteration", "structured": {"title": "P", "ask_first": [pivotal]}, "result": "d"}]})
    code, r = board.req("POST", "/api/it/new", {"description": "Change the projection"})
    st = board.wait_jobs()
    it = st["iterations"][r["id"]]
    assert it["step"] == "spec" and len(it["asked_first"]) == 1
    env.scenario({"rules": [{"match": "Draft one Forge iteration", "structured": DRAFT, "result": "d"}]})
    code, res = board.req("POST", "/api/decide", {"id": it["asked_first"][0], "choice": "b", "why": "compare"})
    assert code == 200 and res["drafting"] == r["id"]
    st = board.wait_jobs()
    assert st["iterations"][r["id"]]["step"] == "design"


def test_a_run_keeps_the_pipeline_it_ran_with(board, env):
    code, r = board.req("POST", "/api/run/start", {"id": "IT-001"})
    end = time.time() + 60
    while time.time() < end and board.req("GET", "/api/state")[1]["iterations"]["IT-001"]["step"] != "validate":
        time.sleep(0.3)
    detail = board.req("GET", "/api/run/RUN-0001")[1]
    assert [a["id"] for a in detail["pipeline"]["agents"]] == ["AG-1", "AG-2"] and detail["meta"]["started"]
