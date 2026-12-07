#!/usr/bin/env python3
"""Build a demo project for the Forge board, with the fake Claude CLI (no tokens).

    python3 tools/demo.py [folder]     (default .demo/project)

It creates a small product repo and walks it through Forge: version 1.0 with one finished
iteration (drafted, built with a failing first loop, accepted, explained) and closed; version
1.1 with a second iteration waiting for a user decision, an open warning and a consultation.
The board then runs on the same fake CLI, so drafts, chat answers and builds work offline.
"""
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORGE = [sys.executable, os.path.join(ROOT, "skills", "forge", "scripts", "forge.py")]
FAKE = os.path.join(ROOT, "tests", "fake_claude.py")

TESTS = '''import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_REQ_001_a_lowercases_and_joins():
    from slug import slugify
    assert slugify("Hello World") == "hello-world"


def test_REQ_001_b_drops_punctuation():
    from slug import slugify
    assert slugify("Hello, World!") == "hello-world"
'''
WRONG = "def slugify(t):\n    return '-'.join(t.lower().split())\n"
RIGHT = ("import re\n\n\ndef slugify(t):\n    \"\"\"Lowercase, keep runs of letters and digits, join them with '-'.\"\"\"\n"
         "    return '-'.join(re.findall(r'[a-z0-9]+', t.lower()))\n")


def report(explanation="", **kw):
    return {"changed_files": kw.get("files", []), "notes": kw.get("notes", "done"), "questions": [],
            "explanation": explanation or "Follows the design."}


DRAFT1 = {
    "title": "Slugs from titles",
    "requirements": [{"title": "Turn a title into a URL slug", "description": "Blog titles become the last part of the URL.",
                      "acceptance": [{"text": "lowercases and joins words with -", "check": "test"},
                                     {"text": "drops punctuation", "check": "test"},
                                     {"text": "reads well in the browser's address bar", "check": "manual"}]}],
    "design": {"summary": "One function, slugify(), in src/slug.py. It lowercases the title, keeps runs of letters and digits and joins them with '-'.",
               "approach": "A single regular expression finds every run of `[a-z0-9]`; everything else (spaces, punctuation) separates runs.",
               "diagram": {"nodes": [{"id": "in", "label": "Title"}, {"id": "lower", "label": "lowercase"},
                                     {"id": "re", "label": "find [a-z0-9]+ runs"}, {"id": "out", "label": "join with -"}],
                           "edges": [{"from": "in", "to": "lower"}, {"from": "lower", "to": "re"}, {"from": "re", "to": "out", "label": "words"}]},
               "files": [{"path": "src/slug.py", "change": "new", "note": "slugify()"}, {"path": "tests/test_slug.py", "change": "new"}],
               "tests": ["test_REQ_001_a_lowercases_and_joins", "test_REQ_001_b_drops_punctuation"]},
    "decisions": [
        {"title": "Regular expression or string methods", "kind": "implementation", "context": "How to split the title into words.",
         "options": [{"key": "A", "name": "One regular expression", "pros": ["handles punctuation in one pass"], "cons": ["harder to read"]},
                     {"key": "B", "name": "str.split and filters", "pros": ["plain Python"], "cons": ["a filter per kind of punctuation"]}],
         "chosen": "A", "rationale": "Punctuation and spaces are handled by the same rule."},
        {"title": "What happens to accents", "kind": "user", "context": "Titles like 'Café' or 'Señor'.",
         "options": [{"key": "A", "name": "Drop accented letters", "pros": ["simple"], "cons": ["'Café' becomes 'caf'"]},
                     {"key": "B", "name": "Replace them (é → e)", "pros": ["readable slugs"], "cons": ["needs unicodedata"]}]},
    ],
    "pipeline": {"template": "feature", "agents": [{"id": "AG-2", "owns": ["src/**"], "instructions": "Comment the regular expression."}]},
}

DRAFT2 = {
    "title": "Reading time",
    "requirements": [{"title": "Show the reading time", "description": "Each post shows how long it takes to read.",
                      "acceptance": [{"text": "counts words and divides by the reading speed", "check": "test"},
                                     {"text": "rounds up to whole minutes, at least 1", "check": "test"}]}],
    "design": {"summary": "A function reading_time(text) in src/reading.py returns minutes.",
               "diagram": {"nodes": [{"id": "t", "label": "Post text"}, {"id": "w", "label": "count words"}, {"id": "m", "label": "minutes"}],
                           "edges": [{"from": "t", "to": "w"}, {"from": "w", "to": "m", "label": "÷ speed"}]},
               "files": [{"path": "src/reading.py", "change": "new"}]},
    "decisions": [{"title": "Reading speed", "kind": "user", "context": "Words per minute used for every post.",
                   "options": [{"key": "A", "name": "200 wpm", "pros": ["safe for technical posts"], "cons": ["overestimates light posts"]},
                               {"key": "B", "name": "250 wpm", "pros": ["average adult speed"], "cons": ["underestimates code-heavy posts"]}]}],
    "pipeline": {"template": "feature", "agents": [{"id": "AG-2", "owns": ["src/**"]}]},
}

REVIEW1 = {"explanation": "`slugify()` in `src/slug.py` lowercases the title and uses `re.findall(r'[a-z0-9]+', …)` to pick every run "
           "of letters and digits; joining them with `-` gives the slug. Spaces and punctuation never reach the result, so "
           "'Hello, World!' and 'hello world' give the same slug (DEC-001).\n\nThe first build split on spaces only; the punctuation "
           "test caught it and the second loop switched to the regular expression.",
           "deviations": [],
           "blocks": [{"id": "slug", "name": "Slugify", "summary": "Turns a post title into the last part of its URL.", "files": ["src/slug.py"],
                       "doc": "# Slugify\n\n`slugify(title)` lowercases the title and keeps runs of `[a-z0-9]`, joined with `-`.\n\n"
                              "- Why a regular expression: one rule handles spaces and punctuation (DEC-001).\n"
                              "- Accents: decided in DEC-002."},
                      {"id": "urls", "name": "Post URLs", "summary": "Builds /posts/<slug> for each post.", "files": ["src/slug.py"],
                       "doc": "# Post URLs\n\nEvery post's URL ends with its slug."}],
           "edges": [{"from": "slug", "to": "urls", "label": "slug"}]}

TESTS2 = '''import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_REQ_002_a_counts_words_and_divides():
    from reading import reading_time
    assert reading_time("word " * 600) == 3


def test_REQ_002_b_rounds_up_at_least_one():
    from reading import reading_time
    assert reading_time("one two") == 1 and reading_time("w " * 201) == 2
'''
READING = ("import math\n\nWPM = 200  # DEC-003\n\n\ndef reading_time(text):\n"
           "    \"\"\"Minutes to read text, rounded up, never less than 1.\"\"\"\n"
           "    return max(1, math.ceil(len(text.split()) / WPM))\n")

SCENARIO = {"rules": [
    {"match": "the test writer.*REQ-002", "writes": {"tests/test_reading.py": TESTS2}, "sleep": 1.5,
     "tool_uses": [{"name": "Read", "input": {"file_path": "src/slug.py"}}, {"name": "Grep", "input": {"pattern": "def "}}],
     "result": report("One test per criterion, importing reading_time inside each test.")},
    {"match": "a builder in Forge run.*REQ-002", "writes": {"src/reading.py": READING}, "sleep": 1.5,
     "tool_uses": [{"name": "Read", "input": {"file_path": "tests/test_reading.py"}},
                   {"name": "Bash", "input": {"command": "python -m pytest tests/test_reading.py -q"}}],
     "result": report("reading_time() counts words with split(), divides by 200 words per minute (DEC-003) and rounds up with math.ceil, with a floor of 1 minute.")},
    {"match": "the test writer", "writes": {"tests/test_slug.py": TESTS}, "sleep": 0.4,
     "tool_uses": [{"name": "Read", "input": {"file_path": "README.md"}}], "result": report("Two tests, one per criterion.")},
    {"match": "a builder in Forge run", "writes": {"src/slug.py": WRONG}, "sleep": 0.4,
     "tool_uses": [{"name": "Read", "input": {"file_path": "tests/test_slug.py"}}], "result": report("Splits on spaces.")},
    {"match": "Forge ran the checks", "writes": {"src/slug.py": RIGHT}, "sleep": 0.4,
     "result": report("slugify() keeps [a-z0-9] runs with re.findall and joins them with '-'.")},
    {"match": "Draft one Forge iteration", "structured": DRAFT2, "result": "draft"},
    {"match": "Explain to them how it works now.*REQ-002", "result": "review", "structured": {
        "explanation": "`reading_time(text)` in `src/reading.py` counts words with `split()`, divides by 200 words per minute "
                       "(DEC-003) and rounds up with `math.ceil`, never going below 1 minute.",
        "deviations": [],
        "blocks": [{"id": "reading", "name": "Reading time", "summary": "Minutes a post takes to read.", "files": ["src/reading.py"],
                    "doc": "# Reading time\n\n`reading_time(text)` = words ÷ 200, rounded up, at least 1 (DEC-003)."}],
        "edges": [{"from": "reading", "to": "urls", "label": "shown next to the post link"}]}},
    {"match": "Explain to them how it works now", "structured": REVIEW1, "result": "review"},
], "default": {"result": "ok", "structured": {
    "answer": "In this demo Claude is simulated, so this is a canned answer. In a real project the answer comes from "
              "`claude -p` with the record of what you asked about (here: the item's YAML, its design and earlier notes).",
    "summary": "Demo question answered with the simulated CLI.", "effect": "none"}}}


def run(cmd, cwd, env, check=True):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"demo: {' '.join(cmd[-4:])} failed:\n{r.stdout}\n{r.stderr}")
    return r


def main():
    folder = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, ".demo", "project"))
    home = os.path.join(os.path.dirname(folder), "home")
    for d in (folder, home):
        if os.path.exists(d):
            shutil.rmtree(d)
        os.makedirs(d)
    scen = os.path.join(home, "scenario.json")
    json.dump(SCENARIO, open(scen, "w"))
    env = {**os.environ, "FORGE_HOME": home, "FORGE_CLAUDE_CLI": f"{sys.executable} {FAKE}", "FAKE_CLAUDE_SCENARIO": scen,
           "FAKE_CLAUDE_STATE": os.path.join(home, "fake-state.json"), "FAKE_CLAUDE_LOG": os.path.join(home, "calls.jsonl"),
           "GIT_AUTHOR_NAME": "Demo", "GIT_AUTHOR_EMAIL": "demo@example.invalid", "GIT_COMMITTER_NAME": "Demo",
           "GIT_COMMITTER_EMAIL": "demo@example.invalid"}
    with open(os.path.join(home, "profile.yaml"), "w") as fh:
        fh.write("areas:\n  - {area: web development, level: basic}\n")
    run(["git", "init", "-q", "-b", "main"], folder, env)
    open(os.path.join(folder, "README.md"), "w").write("# Blog tools\n")
    run(["git", "add", "-A"], folder, env)
    run(["git", "commit", "-qm", "Start"], folder, env)
    F = lambda *a, **k: run(FORGE + list(a), folder, env, **k)  # noqa: E731
    F("init", "--name", "Blog tools", "--kit", "web", "--goal", "Small text tools for the blog")
    import yaml
    cfg_path = os.path.join(folder, ".forge", "forge.yaml")
    cfg = yaml.safe_load(open(cfg_path))
    cfg["tools"] = {"python": [sys.executable]}
    yaml.safe_dump(cfg, open(cfg_path, "w"), sort_keys=False)
    F("it", "new", "Blog titles should become URL slugs, like 'Hello, World!' → hello-world")
    d1 = os.path.join(home, "draft1.json")
    json.dump(DRAFT1, open(d1, "w"))
    F("it", "draft", "IT-001", "--from-file", d1)
    F("decide", "DEC-002", "B", "--why", "Spanish titles must stay readable")
    F("it", "approve", "IT-001")
    F("run", "exec", "IT-001")
    F("it", "validate", "IT-001", "--ok")
    r1 = os.path.join(home, "review1.json")
    json.dump(REVIEW1, open(r1, "w"))
    F("it", "review", "IT-001", "--from-file", r1)
    F("chat", "ask", "Why a regular expression instead of split()?", "--ref", "DEC-001")
    cid = [f[:-5] for f in os.listdir(os.path.join(folder, ".forge", "chat")) if f.endswith(".json")][0]
    F("chat", "close", cid, "--summary", "Asked why DEC-001 uses a regex: one rule covers spaces and punctuation; kept.")
    F("version", "close")
    F("version", "new", "1.1", "--name", "Reading time", "--goal", "Readers see how long a post takes")
    F("it", "new", "Show how many minutes a post takes to read")
    d2 = os.path.join(home, "draft2.json")
    json.dump(DRAFT2, open(d2, "w"))
    F("it", "draft", "IT-002", "--from-file", d2)
    # an open warning decision, as the runner records them
    w = {"id": "DEC-004", "title": "Warning PytestUnraisableExceptionWarning in test_slug.py", "kind": "warning", "status": "open",
         "version": "V-02", "iteration": "IT-002", "context": "An exception was ignored in a finaliser (tests/test_slug.py:3)",
         "warning": {"tool_id": "PytestUnraisableExceptionWarning", "file": "tests/test_slug.py", "line": 3, "severity": "warning"},
         "options": [{"key": "accept", "name": "Accept it", "summary": "Keep it; say why"},
                     {"key": "fix", "name": "Fix it", "summary": "A fix iteration removes the cause"}], "date": "2026-12-07"}
    yaml.safe_dump(w, open(os.path.join(folder, ".forge", "decisions", "DEC-004.yaml"), "w"), sort_keys=False)
    it2 = yaml.safe_load(open(os.path.join(folder, ".forge", "iterations", "IT-002.yaml")))
    it2["decisions"].append("DEC-004")
    yaml.safe_dump(it2, open(os.path.join(folder, ".forge", "iterations", "IT-002.yaml"), "w"), sort_keys=False)
    F("check")
    with open(os.path.join(home, "env.sh"), "w") as fh:
        for k in ("FORGE_HOME", "FORGE_CLAUDE_CLI", "FAKE_CLAUDE_SCENARIO", "FAKE_CLAUDE_STATE", "FAKE_CLAUDE_LOG"):
            fh.write(f"export {k}='{env[k]}'\n")
    print(folder)


if __name__ == "__main__":
    main()
