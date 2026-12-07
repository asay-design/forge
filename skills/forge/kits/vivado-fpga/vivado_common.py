"""Environment for Vivado's tools.

Vivado's launcher forces LC_ALL=en_US.UTF-8 and aborts when that locale isn't installed.
If the system lacks it, build it once into ~/.forge/locale with localedef (no root needed)
and point LOCPATH there.
"""
import os
import subprocess


def env():
    e = dict(os.environ)
    have = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.lower()
    if "en_us.utf8" in have or "en_us.utf-8" in have:
        return e
    base = os.path.join(os.environ.get("FORGE_HOME", os.path.expanduser("~/.forge")), "locale")
    target = os.path.join(base, "en_US.UTF-8")
    if not os.path.isdir(target):
        os.makedirs(base, exist_ok=True)
        subprocess.run(["localedef", "-i", "en_US", "-f", "UTF-8", target], capture_output=True)
    if os.path.isdir(target):
        e["LOCPATH"] = base
    return e
