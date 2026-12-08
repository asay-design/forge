"""Ledger schema 2: init, storage A, versions, decisions, validation and migration from v1."""
import json
import os
import shutil

import pytest
import yaml

from conftest import ROOT, git


def y(env, *parts):
    with open(env.path(".forge", *parts), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def test_init_makes_a_separate_hidden_repository(env):
    env.forge("init", "--name", "demo", "--label", "0.1")
    assert os.path.isdir(env.path(".forge", ".git"))
    assert git(env.path(".forge"), "log", "--oneline")  # committed
    exclude = open(env.path(".git", "info", "exclude")).read()
    assert "/.forge/" in exclude
    assert git(env.root, "status", "--porcelain") == ""  # the product doesn't see the ledger
    assert y(env, "forge.yaml")["schema"] == "2"
    assert env.forge("check").returncode == 0


def test_status_json(env):
    env.forge("init")
    s = json.loads(env.forge("status", "--json").stdout)
    assert s["version"] == "V-01" and s["label"] == "1.0" and s["current"] is None
    assert s["usage"]["version_total"] == 0 and s["depth"] in ("basic", "intermediate", "expert")


def test_version_close_tags_the_ledger(env):
    env.forge("init")
    env.forge("version", "close")
    assert "v1.0" in git(env.path(".forge"), "tag")
    assert y(env, "versions", "V-01.yaml")["status"] == "closed"
    env.forge("version", "new", "1.1", "--goal", "next")
    assert y(env, "forge.yaml")["current_version"] == "V-02"


def test_decide_and_reopen(env):
    env.forge("init")
    os.makedirs(env.path(".forge", "decisions"), exist_ok=True)
    with open(env.path(".forge", "decisions", "DEC-001.yaml"), "w") as fh:
        yaml.safe_dump({"id": "DEC-001", "title": "Clock", "kind": "implementation", "status": "decided",
                        "options": [{"key": "A", "name": "100 MHz"}, {"key": "B", "name": "125 MHz"}],
                        "chosen": "A", "rationale": "default", "decided_by": "claude"}, fh)
    env.forge("reopen", "DEC-001", "--reason", "I want to choose")
    d = y(env, "decisions", "DEC-001.yaml")
    assert d["status"] == "open" and d["kind"] == "user" and d["history"][0]["chosen"] == "A"
    assert env.forge("decide", "DEC-001", "C", "--why", "x", ok=False).returncode == 1
    env.forge("decide", "DEC-001", "B", "--why", "margin for the filter")
    d = y(env, "decisions", "DEC-001.yaml")
    assert d["chosen"] == "B" and d["decided_by"] == "user"
    assert env.forge("check").returncode == 0


def test_check_rejects_a_warning_decided_by_claude(env):
    env.forge("init")
    with open(env.path(".forge", "decisions", "DEC-001.yaml"), "w") as fh:
        yaml.safe_dump({"id": "DEC-001", "title": "W", "kind": "warning", "status": "decided",
                        "options": [{"key": "accept"}, {"key": "fix"}], "chosen": "accept", "rationale": "x",
                        "decided_by": "claude", "warning": {"tool_id": "Synth 8-7129", "file": "a.v"}}, fh)
    r = env.forge("check", ok=False)
    assert r.returncode == 1 and "only be decided by the user" in r.stdout


def migrate_copy(env, src):
    shutil.copytree(src, env.path(".forge"))
    dry = env.forge("migrate").stdout
    assert "dry run" in dry
    assert y(env, "forge.yaml")["schema"] != "2"  # dry run changed nothing
    env.forge("migrate", "--apply")
    cfg = y(env, "forge.yaml")
    assert cfg["schema"] == "2" and cfg["migrated_from"]
    r = env.forge("check")
    assert r.returncode == 0, r.stdout
    assert os.path.isdir(env.path(".forge", ".git"))
    return cfg


def test_migrate_weather_app_example(env):
    migrate_copy(env, os.path.join(ROOT, "examples", "weather-app", ".forge"))
    v1 = y(env, "versions", "V-01.yaml")
    assert v1["status"] == "active" and v1["iterations"] == ["IT-001"]
    it = y(env, "iterations", "IT-001.yaml")
    assert it["legacy"] and it["step"] == "build" and "RUN-0001" in it["runs"]
    assert y(env, "decisions", "DEC-001.yaml")["kind"] == "user"
    assert y(env, "pipelines", "PIPE-V01.yaml")["legacy"]
    assert env.forge("migrate").stdout.startswith("already on schema 2")
    s = json.loads(env.forge("status", "--json").stdout)
    assert s["usage"]["version_total"] > 0  # v1 run tokens still count


# A real Forge v1 project to migrate a copy of: set FORGE_V1_PROJECT to its folder (the one holding .forge/).
FORGE_TEST = os.path.join(os.path.expanduser(os.environ.get("FORGE_V1_PROJECT", "")), ".forge") \
    if os.environ.get("FORGE_V1_PROJECT") else ""


@pytest.mark.skipif(not FORGE_TEST or not os.path.isdir(FORGE_TEST), reason="set FORGE_V1_PROJECT to a Forge v1 project")
def test_migrate_a_copy_of_forge_test(env):
    src = FORGE_TEST
    shutil.copytree(src, env.path(".forge"), ignore=shutil.ignore_patterns(".git"))
    cfg = y(env, "forge.yaml")
    if str(cfg.get("schema")) == "2":
        pytest.skip("forge-test is already migrated")
    env.forge("migrate", "--apply")
    assert env.forge("check").returncode == 0
    v = y(env, "versions", "V-01.yaml")
    assert v["status"] == "active" and y(env, "iterations", "IT-001.yaml")["runs"] == ["RUN-0001"]
