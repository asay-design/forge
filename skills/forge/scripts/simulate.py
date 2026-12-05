#!/usr/bin/env python3
"""Simulate a Forge run without calling any model (for demos and testing the board).

Usage: simulate.py PIPE-ID   (from the project root)

It goes through the real forge.py commands — run start, prompt, event,
validator-result, run finish — with made-up results and a pause between
steps, so the board shows exactly what a real run would look like.
The busiest agent fails some criteria on its first loops, then passes.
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


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pid = sys.argv[1]
    sys.path.insert(0, HERE)
    import forge as fg
    pipe = fg.load_yaml(fg.p("pipelines", pid + ".yaml"))
    rnd = random.Random(pid)
    run = forge("run", "start", pid, "--no-worktrees").splitlines()[-1]
    agents = [a for a in pipe.get("agents") or []]
    vals = pipe.get("validators") or []
    feeders = {a["id"]: [v for v in vals if a["id"] in (v.get("feeds") or [])] for a in agents}
    # the agent with most criteria to satisfy is the one that struggles
    hard = max(agents, key=lambda a: sum(len(v.get("checks") or []) for v in feeders[a["id"]]))["id"] if agents else None
    active = [a["id"] for a in agents]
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
                forge("prompt", run, v["id"])
                pause(1)
                checks = list(v.get("checks") or [])
                n_fail = max(0, 2 - (loop - 1)) if aid == hard else 0
                failed = checks[-n_fail:] if n_fail else []
                res = {"passed": [c for c in checks if c not in failed],
                       "failed": [{"criterion": c, "severity": "error", "summary": rnd.choice(SUMMARIES)}
                                  for c in failed],
                       "log": f"runs/{run}/logs/{v['id']}-{loop}.txt"}
                os.makedirs(fg.p("runs", run, "logs"), exist_ok=True)
                with open(fg.p("runs", run, "logs", f"{v['id']}-{loop}.txt"), "w") as fh:
                    fh.write(f"(simulated) {len(res['passed'])} passed, {len(failed)} failed\n")
                rf = fg.p("runs", run, "results", f"{v['id']}-{loop}.json")
                with open(rf, "w") as fh:
                    json.dump(res, fh)
                verdicts.append(forge("validator-result", run, v["id"], rf).split(":")[1].split("·")[0].strip())
                pause(0.5)
            if not verdicts or all(x in ("DONE", "BUDGET") for x in verdicts):
                done.append(aid)
        active = [a for a in active if a not in done]
    pause(1)
    print(forge("run", "finish", run))


if __name__ == "__main__":
    main()
