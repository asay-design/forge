"""Issues: a fix is not taken as working until the user saw the problem gone; one that still happens opens again with
what was tried; what a build needs from the user (a key) is recorded and can be given to Try it, outside the repos."""
import os
import stat

import yaml

from test_runner import RIGHT, TESTS, report, setup, y


def fix_iteration(env):
    """IT-001 built as the fix of ISS-001; its builder says the real service needs a key."""
    env.scenario({"rules": [
        {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "result": report(files=["tests/test_slug.py"])},
        {"match": "a builder in Forge run", "writes": {"src/slug.py": RIGHT},
         "result": {**report(files=["src/slug.py"]), "needs": [
             {"what": "A key for the slug service", "env": "SLUG_KEY", "why": "it answers 401 without one"},
             {"what": "ignored: bad env name", "env": "not a name"}, "not a dict"]}},
    ]})
    setup(env)
    os.makedirs(env.path(".forge", "issues"), exist_ok=True)
    yaml.safe_dump({"id": "ISS-001", "iteration": "IT-001", "version": "V-01", "text": "slugs show N/A", "status": "planned",
                    "fixed_by": "IT-001", "date": "2026-12-07"}, open(env.path(".forge", "issues", "ISS-001.yaml"), "w"))
    it = y(env, "iterations", "IT-001.yaml")
    it["fixes"] = ["ISS-001"]
    yaml.safe_dump(it, open(env.path(".forge", "iterations", "IT-001.yaml"), "w"), sort_keys=False)
    env.forge("run", "exec", "IT-001")
    assert y(env, "iterations", "IT-001.yaml")["step"] == "validate"


def test_an_accepted_fix_waits_until_the_user_saw_the_problem_gone(env):
    fix_iteration(env)
    needs = y(env, "iterations", "IT-001.yaml")["needs"]
    assert [n["what"] for n in needs] == ["A key for the slug service", "ignored: bad env name"]
    assert needs[0]["env"] == "SLUG_KEY" and "env" not in needs[1]
    env.forge("it", "validate", "IT-001", "--ok")  # tests pass, but nobody looked
    x = y(env, "issues", "ISS-001.yaml")
    assert x["status"] == "unconfirmed"
    import ledger as L
    assert any(a["kind"] == "confirm_issue" and a["ref"] == "ISS-001" for a in L.pending_actions())
    # it still happens: open again, the attempt kept, and the next fix's draft is told what was tried
    env.forge("issue", "reopen", "ISS-001", "--text", "still N/A for every country")
    x = y(env, "issues", "ISS-001.yaml")
    assert x["status"] == "open" and x["fixed_by"] is None
    assert x["attempts"][0]["iteration"] == "IT-001" and x["attempts"][0]["still"] == "still N/A for every country"
    env.forge("it", "new", "Fix the slugs again", "--fix", "ISS-001")
    import iterations
    import kits
    ctx = iterations.draft_context(L.get("IT-002"), kits.load())
    assert "Already tried in IT-001" in ctx["issues"] and "still N/A for every country" in ctx["issues"]
    assert env.forge("check").returncode == 0


def test_seen_gone_at_validation_is_fixed_and_can_still_reopen(env):
    fix_iteration(env)
    env.forge("it", "validate", "IT-001", "--ok", "--gone", "ISS-001")
    x = y(env, "issues", "ISS-001.yaml")
    assert x["status"] == "fixed" and x["confirmed"]["by"] == "user"
    assert "not waiting" in env.forge("issue", "confirm", "ISS-001", ok=False).stderr
    env.forge("issue", "reopen", "ISS-001", "--text", "came back")
    assert y(env, "issues", "ISS-001.yaml")["status"] == "open"
    assert "still waiting for a fix" in env.forge("issue", "reopen", "ISS-001", "--text", "x", ok=False).stderr


def test_confirm_from_unconfirmed(env):
    fix_iteration(env)
    env.forge("it", "validate", "IT-001", "--ok")
    env.forge("issue", "confirm", "ISS-001")
    assert y(env, "issues", "ISS-001.yaml")["status"] == "fixed"


def test_try_it_values_live_outside_the_repositories_and_never_come_back(env):
    import ledger as L
    setup(env)
    assert L.set_try_env("SLUG_KEY", "s3cret") == ["SLUG_KEY"]
    path = L.try_env_path()
    assert path.startswith(os.environ["FORGE_HOME"]) and not path.startswith(env.root)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert L.try_env() == {"SLUG_KEY": "s3cret"}
    assert L.set_try_env("SLUG_KEY", "") == []
    try:
        L.set_try_env("bad name", "x")
        raise AssertionError("accepted a bad name")
    except L.ForgeError:
        pass


def test_ignored_local_files_are_linked_into_try_folders(env, tmp_path):
    import ledger as L
    setup(env)
    cfg = y(env, "forge.yaml")
    cfg["try_files"] = ["map-key.txt", "../outside.txt", "missing.txt"]
    yaml.safe_dump(cfg, open(env.path(".forge", "forge.yaml"), "w"))
    open(env.path("map-key.txt"), "w").write("k\n")
    open(os.path.join(os.path.dirname(env.root), "outside.txt"), "w").write("no")
    root = tmp_path / "try"
    root.mkdir()
    assert L.link_local_files(str(root)) == ["map-key.txt"]  # outside the project or missing: not linked
    assert os.path.islink(root / "map-key.txt") and (root / "map-key.txt").read_text() == "k\n"
    assert L.link_local_files(str(root)) == []  # already there
