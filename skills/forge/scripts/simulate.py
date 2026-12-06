#!/usr/bin/env python3
"""Simulate a Forge run without calling any model (for demos and testing the board).

Usage: simulate.py PIPE-ID   (from the project root)

It goes through the real forge.py commands — run start, prompt, event,
validator-result, tests lock, run finish — with made-up results and a pause
between steps, so the board shows exactly what a real run would look like.
The busiest builder fails some criteria on its first loops, then passes.

With test writers in the pipeline it also shows the locked-tests protections:
the writer's tests are locked first; the busiest builder edits a locked test
on its first loop (that result is thrown away); and one checker disputes a
test, then the simulator waits for you to rule on it in Flags
(FORGE_SIM_RULING seconds, default 90) before upholding it itself.
"""
import json
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FORGE = [sys.executable, os.path.join(HERE, "forge.py")]
DELAY = float(os.environ.get("FORGE_SIM_DELAY", "1.2"))
RULING = float(os.environ.get("FORGE_SIM_RULING", "90"))
SUMMARIES = [
    "expected message not shown; got a generic error",
    "button missing after the request failed",
    "took 3.4 s, limit is 2 s",
    "value not kept after reload",
    "wrong unit shown (°F instead of °C)",
]


def forge(*args):
    out = subprocess.run([*FORGE, *args], capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"simulate: forge {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout.strip()


def pause(k=1.0):
    time.sleep(DELAY * k)


def write_tests(fg, run, w, pipe, rnd):
    """Play the test writer: one small file per checker that runs its tests, then lock them."""
    forge("prompt", run, w["id"])
    pause(1.5)
    prefix = fg.glob_prefix((w.get("owns") or ["tests/"])[0]) or "tests/"
    folder = prefix if prefix.endswith("/") else os.path.dirname(prefix) or "."
    os.makedirs(folder, exist_ok=True)
    for v in pipe.get("validators") or []:
        if w["id"] in (v.get("tests_by") or []):
            with open(os.path.join(folder, f"{v['id'].lower()}_simulated.txt"), "w") as fh:
                fh.write("".join(f"(simulated test) {c}\n" for c in v.get("checks") or []))
    loop = sum(1 for e in fg.events(run) if e["kind"] == "agent_started" and e.get("agent") == w["id"])
    forge("event", run, "agent_finished", f"agent={w['id']}", f"loop={loop}", f"tokens={rnd.randint(15, 30) * 1000}")
    pause(0.5)
    forge("tests", run, "lock", w["id"])
    pause(0.5)


def wait_for_ruling(fg, run, crit):
    fid = next(k for k, v in fg.open_flags(run).items() if v.get("severity") == "dispute" and v.get("criterion") == crit)
    forge("event", run, "warning",
          f"message=Demo: rule on {fid} in Flags within {int(RULING)} s, or the simulator upholds the test")
    t0 = time.time()
    while time.time() - t0 < RULING:
        if fg.flag_state().get(fid, {}).get("status") != "open":
            break
        time.sleep(1)
    else:
        fg.uphold_dispute(run, fid, "(demo) no ruling in time; upheld by the simulator")
    return "reopened" if any(e["kind"] == "tests_reopened" for e in fg.events(run)) else "upheld"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pid = sys.argv[1]
    sys.path.insert(0, HERE)
    import forge as fg
    pipe = fg.load_yaml(fg.p("pipelines", pid + ".yaml"))
    rnd = random.Random(pid)
    run = forge("run", "start", pid, "--no-worktrees").splitlines()[-1]
    agents = pipe.get("agents") or []
    vals = pipe.get("validators") or []
    writers = [a for a in agents if a.get("role") == "tests"]
    builders = [a for a in agents if a.get("role") != "tests"]
    feeders = {a["id"]: [v for v in vals if a["id"] in (v.get("feeds") or [])] for a in builders}
    # the builder with most criteria to satisfy is the one that struggles
    hard = max(builders, key=lambda a: sum(len(v.get("checks") or []) for v in feeders[a["id"]]))["id"] if builders else None

    for w in writers:
        write_tests(fg, run, w, pipe, rnd)
    locked = {aid for aid, vs in feeders.items() if any(v.get("tests_by") for v in vs)}
    tamper = hard if hard in locked else None
    cands = [(a, v["id"]) for a in feeders for v in feeders[a] if v.get("tests_by") and v.get("checks")]
    dispute = next((c for c in cands if c[0] != hard), cands[0] if cands else None)
    disputed = False

    active = [a["id"] for a in builders]
    loop = 0
    while active:
        loop += 1
        for aid in active:
            forge("prompt", run, aid)
            pause(0.4)
        pause(2)
        done = []
        for aid in active:
            forge("event", run, "agent_finished", f"agent={aid}", f"loop={loop}",
                  f"tokens={rnd.randint(18, 70) * 1000}")
            pause(0.5)
            verdicts = []
            for v in feeders[aid]:
                saved = {}
                if aid == tamper and loop == 1 and v.get("tests_by"):
                    # the builder "loosens" a locked test; there are no worktrees here, so undo it right after the check
                    f = next(iter(fg.load_contract(run)[v["tests_by"][0]]["files"]))
                    saved[f] = open(f).read()
                    with open(f, "a") as fh:
                        fh.write("(simulated) a builder loosened this test\n")
                forge("prompt", run, v["id"])
                pause(1)
                checks = list(v.get("checks") or [])
                n_fail = max(0, 2 - (loop - 1)) if aid == hard else 0
                failed = checks[-n_fail:] if n_fail else []
                disputes = []
                if dispute == (aid, v["id"]) and not disputed and not saved:
                    c = checks[0]
                    disputes = [{"criterion": c, "test": f"{v['id'].lower()}_simulated.txt::{c}",
                                 "reason": "the test asks for more than the criterion says (simulated)"}]
                    failed = [c] + [x for x in failed if x != c]
                res = {"passed": [c for c in checks if c not in failed],
                       "failed": [{"criterion": c, "severity": "error", "summary": rnd.choice(SUMMARIES)}
                                  for c in failed],
                       "disputes": disputes,
                       "log": f"runs/{run}/logs/{v['id']}-{loop}.txt"}
                os.makedirs(fg.p("runs", run, "logs"), exist_ok=True)
                with open(fg.p("runs", run, "logs", f"{v['id']}-{loop}.txt"), "w") as fh:
                    fh.write(f"(simulated) {len(res['passed'])} passed, {len(failed)} failed\n")
                rf = fg.p("runs", run, "results", f"{v['id']}-{loop}.json")
                with open(rf, "w") as fh:
                    json.dump(res, fh)
                verdict = forge("validator-result", run, v["id"], rf, "--tokens", str(rnd.randint(4, 15) * 1000)
                                ).split(":")[1].split("·")[0].strip()
                for f, text in saved.items():
                    with open(f, "w") as fh:
                        fh.write(text)
                if disputes:
                    disputed = True
                    if wait_for_ruling(fg, run, disputes[0]["criterion"]) == "reopened":
                        for w in writers:
                            if w["id"] in (v.get("tests_by") or []):
                                write_tests(fg, run, w, pipe, rnd)
                    verdict = "LOOP"  # one more loop against the tests as ruled
                verdicts.append(verdict)
                pause(0.5)
            if not verdicts or all(x in ("DONE", "BUDGET", "WAIT") for x in verdicts):
                done.append(aid)
        active = [a for a in active if a not in done]
    pause(1)
    print(forge("run", "finish", run))


if __name__ == "__main__":
    main()
