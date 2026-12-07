"""Kits: pinning, upgrade detection, and checks/readers (web runs for real; others read captured output)."""
import json
import os
import shutil
import subprocess
import sys

import pytest
import yaml

from conftest import ROOT

SAMPLES = os.path.join(ROOT, "tests", "kits", "samples")
FIXTURES = os.path.join(ROOT, "tests", "kits", "fixtures")
KITS = os.path.join(ROOT, "skills", "forge", "kits")


def set_tools(env, **tools):
    path = env.path(".forge", "forge.yaml")
    cfg = yaml.safe_load(open(path))
    cfg["tools"] = {k: v for k, v in tools.items()}
    yaml.safe_dump(cfg, open(path, "w"), sort_keys=False)


def test_kit_use_pins_a_copy(env):
    env.forge("init", "--kit", "web")
    cfg = yaml.safe_load(open(env.path(".forge", "forge.yaml")))
    assert cfg["kit"]["name"] == "web" and cfg["kit"]["sha"]
    assert os.path.exists(env.path(".forge", "kit", "web", "kit.yaml"))
    assert os.path.exists(env.path(".forge", "kit", "_lib", "junit.py"))
    assert "up to date" in env.forge("kit", "upgrade").stdout
    assert "web" in env.forge("kit", "list").stdout


def test_user_kit_overrides_and_upgrade_shows_diff(env):
    user = os.path.join(env.home, "kits", "web")
    shutil.copytree(os.path.join(KITS, "web"), user)
    env.forge("init", "--kit", "web")
    with open(os.path.join(user, "kit.yaml"), "a") as fh:
        fh.write("\n# local tweak\n")
    out = env.forge("kit", "upgrade").stdout
    assert "~ kit.yaml" in out and "dry run" in out
    env.forge("kit", "upgrade", "--apply")
    assert "local tweak" in open(env.path(".forge", "kit", "web", "kit.yaml")).read()


def test_web_check_runs_pytest_and_maps_criteria(env):
    shutil.copytree(os.path.join(SAMPLES, "web"), env.root, dirs_exist_ok=True)
    env.forge("init", "--kit", "web")
    set_tools(env, python=[sys.executable])
    res = json.loads(env.forge("kit", "check", "--json").stdout)
    assert res["checks"][0]["ok"] is False
    assert res["criteria"] == {"REQ-001.a": "passed", "REQ-001.b": "failed"}
    failed = [t for t in res["tests"] if t["status"] == "failed"]
    assert failed and "hello" in failed[0]["message"]


def read_fixture(kit, reader, fixture, settings=None):
    out = os.path.join(FIXTURES, fixture)
    r = subprocess.run([sys.executable, os.path.join(KITS, kit, reader) if not reader.startswith("_lib")
                        else os.path.join(KITS, reader), "--out", out, "--root", out,
                        "--log", os.path.join(out, "check.log"), "--settings", json.dumps(settings or {})],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_vivado_impl_reader_on_real_reports():
    r = read_fixture("vivado-fpga", "parse_vivado.py", "vivado/impl", {"mode": "impl"})
    assert {t["id"]: t["status"] for t in r["tests"]} == {"implementation": "passed", "timing_met": "passed"}
    assert r["metrics"]["wns_ns"] == 3.374 and r["metrics"]["lut"] == 2 and r["metrics"]["dsp_available"] == 360
    assert [w["tool_id"] for w in r["warnings"]] == ["Synth 8-7129"]


def test_vivado_sim_reader_protocol_and_silent_bench():
    out = os.path.join(FIXTURES, "vivado", "sim_pass")
    r = subprocess.run([sys.executable, os.path.join(KITS, "vivado-fpga", "parse_vivado.py"), "--out", out,
                        "--root", "/work", "--log", os.path.join(out, "check.log"), "--settings", '{"mode": "sim"}'],
                       capture_output=True, text=True)
    res = json.loads(r.stdout)
    st = {t["id"]: t["status"] for t in res["tests"]}
    assert st == {"test_REQ_001_a_counts_up": "passed", "test_REQ_001_b_wraps_to_zero": "failed",
                  "test_REQ_001_c_holds_when_disabled": "passed", "tb_silent": "failed"}
    assert res["warnings"][0]["file"] == "rtl/top.sv" and res["warnings"][0]["line"] == 12


def test_vivado_sim_reader_explains_missing_gcc():
    out = os.path.join(FIXTURES, "vivado", "sim_gcc")
    r = subprocess.run([sys.executable, os.path.join(KITS, "vivado-fpga", "parse_vivado.py"), "--out", out,
                        "--root", "/tmp", "--log", os.path.join(out, "check.log"), "--settings", '{"mode": "sim"}'],
                       capture_output=True, text=True)
    res = json.loads(r.stdout)
    assert res["tests"][0]["status"] == "failed" and "gcc" in res["tests"][0]["message"].lower()


def test_unity_reader_on_real_output():
    fx = os.path.join(FIXTURES, "unity")
    r = subprocess.run([sys.executable, os.path.join(KITS, "unity", "parse_unity.py"), "--out", os.path.join(fx, "out"),
                        "--root", os.path.join(fx, "root"), "--settings", "{}"], capture_output=True, text=True)
    res = json.loads(r.stdout)
    st = {t["id"]: t["status"] for t in res["tests"]}
    assert st == {"test_REQ_001_a_adds_two_scores": "passed", "test_REQ_001_b_doubles_a_score": "failed"}
    assert "But was:  9" in [t for t in res["tests"] if t["status"] == "failed"][0]["message"]
    assert [(w["tool_id"], w["file"], w["line"]) for w in res["warnings"]] == [("CS0219", "Assets/Scripts/Score.cs", 5)]


def test_blender_reader_on_real_output():
    r = read_fixture("blender", "parse_blender.py", "blender/out")
    st = {t["id"]: t["status"] for t in r["tests"]}
    assert st == {"test_REQ_001_a_scene_has_a_crate": "passed", "test_REQ_001_b_crate_sits_on_the_floor": "failed"}
    assert r["warnings"][0]["tool_id"] == "UserWarning"


def test_criteria_verdicts():
    import kits
    v = kits.criteria_verdicts([{"criterion": "REQ-001.a", "status": "passed"},
                                {"criterion": "REQ-001.a", "status": "failed"},
                                {"criterion": "REQ-001.b", "status": "passed"},
                                {"criterion": None, "status": "failed"}])
    assert v == {"REQ-001.a": "failed", "REQ-001.b": "passed"}


TOOLS = os.environ.get("FORGE_TOOL_TESTS") == "1"


@pytest.mark.skipif(not TOOLS, reason="set FORGE_TOOL_TESTS=1 to run the real tools (Vivado, Unity, Blender)")
@pytest.mark.parametrize("kit,sample,settings,check,expect", [
    ("vivado-fpga", "vivado", {"part": "xczu3eg-sbva484-1-e", "top": "counter", "impl_stage": "synth"}, "impl",
     {"implementation": "passed"}),
    ("unity", "unity", {}, "tests", {"test_REQ_001_a_adds_two_scores": "passed"}),
    ("blender", "blender", {}, "checks", {"test_REQ_001_a_scene_has_a_crate": "passed"}),
])
def test_real_tool(env, kit, sample, settings, check, expect):
    shutil.copytree(os.path.join(SAMPLES, sample), env.root, dirs_exist_ok=True)
    env.forge("init", "--kit", kit)
    path = env.path(".forge", "forge.yaml")
    cfg = yaml.safe_load(open(path))
    cfg["kit"]["settings"] = settings
    yaml.safe_dump(cfg, open(path, "w"), sort_keys=False)
    res = json.loads(env.forge("kit", "check", check, "--json", timeout=3000).stdout)
    got = {t["id"]: t["status"] for t in res["tests"]}
    for k, v in expect.items():
        assert got.get(k) == v, res
