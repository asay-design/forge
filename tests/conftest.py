"""Shared fixtures: a throwaway product repo, an isolated FORGE_HOME and the fake Claude CLI."""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "forge", "scripts")
FORGE = os.path.join(SCRIPTS, "forge.py")
FAKE = os.path.join(ROOT, "tests", "fake_claude.py")
sys.path.insert(0, SCRIPTS)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Env:
    """Runs forge.py in the product folder and drives the fake CLI's scenario."""

    def __init__(self, root, home):
        self.root, self.home = root, home
        self.scenario_path = os.path.join(home, "scenario.json")
        self.log_path = os.path.join(home, "claude-calls.jsonl")
        self.env = {**os.environ, "FORGE_HOME": home, "FORGE_CLAUDE_CLI": f"{sys.executable} {FAKE}",
                    "FAKE_CLAUDE_SCENARIO": self.scenario_path, "FAKE_CLAUDE_LOG": self.log_path,
                    "FAKE_CLAUDE_STATE": os.path.join(home, "fake-state.json"),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        self.env.pop("PYTHONDONTWRITEBYTECODE", None)  # like a clean shell: pytest writes __pycache__ folders
        self.scenario({})

    def scenario(self, data):
        with open(self.scenario_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        if os.path.exists(self.env["FAKE_CLAUDE_STATE"]):
            os.remove(self.env["FAKE_CLAUDE_STATE"])

    def calls(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]

    def forge(self, *args, ok=True, stdin=None, timeout=120):
        r = subprocess.run([sys.executable, FORGE, *args], cwd=self.root, env=self.env, input=stdin,
                           capture_output=True, text=True, timeout=timeout)
        if ok and r.returncode != 0:
            raise AssertionError(f"forge {' '.join(args)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
        return r

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8") as fh:
            return fh.read()


@pytest.fixture
def env(tmp_path, monkeypatch):
    root, home = tmp_path / "product", tmp_path / "home"
    root.mkdir()
    home.mkdir()
    e = Env(str(root), str(home))
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "FORGE_HOME"):
        monkeypatch.setenv(k, e.env[k])
    git(root, "init", "-q", "-b", "main")
    (root / "README.md").write_text("product\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "empty product")
    monkeypatch.chdir(root)
    return e
