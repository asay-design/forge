#!/usr/bin/env python3
"""Forge command line (schema 2).

Run from the project root (the folder that contains .forge/). Every command that
changes the ledger commits it to the ledger's own repository, so the history of
decisions, iterations and runs is kept apart from the product's history.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ledger as L  # noqa: E402
from ledger import ForgeError  # noqa: E402

ICON = {"idle": "⚪", "active": "🔵", "pass": "🟢", "warn": "🟡", "fail": "🔴"}


def out(data, as_json):
    if as_json:
        print(json.dumps(data, indent=1, ensure_ascii=False, default=str))
        return True
    return False


def human_tok(t):
    return "–" if t is None else (f"{t / 1000:.0f}k" if t >= 1000 else str(t))


def print_report(rep, title):
    print(f"{title}: {ICON['pass']} {len(rep.passed)} passed · {ICON['warn']} {len(rep.warnings)} "
          f"warning(s) · {ICON['fail']} {len(rep.errors)} error(s)")
    for m in rep.errors:
        print(f"  {ICON['fail']} {m}")
    for m in rep.warnings:
        print(f"  {ICON['warn']} {m}")
    for m in rep.passed:
        print(f"  {ICON['pass']} {m}")


# ---------------------------------------------------------------- basics
def cmd_init(a):
    L.init(a.name, a.label, a.goal or "")
    if a.kit:
        import kits
        kits.use(a.kit)
        L.ledger_commit(f"Kit {a.kit}")
    print(f"created {L.F}/ (its own git repository, hidden from the product) with V-01 ({a.label})")
    if L.product_tracks_ledger():
        print("note: the product repository tracks .forge/; run `git rm -r --cached .forge` there to stop it")


def cmd_status(a):
    L.need_ledger()
    s = L.status_info()
    if out(s, a.json):
        return
    print(f"**FORGE** · {s['project']} · {s['version']} {s['label']} {s['version_name'] or ''} ({s['version_status']})"
          + (f" · kit {s['kit']}" if s["kit"] else ""))
    print("```")
    cur = s["current"]
    print(f"ITER   {cur['id']} {cur['title']} · step {cur['step']}" if cur else "ITER   none yet")
    print("STEPS  " + (" · ".join(f"{k} {v}" for k, v in s["steps"].items()) or "–"))
    r = s["last_run"]
    if r:
        print(f"RUN    {r['id']} · {r.get('result')}")
    u = s["usage"]
    cap_i = f" of ${u['usd_per_iteration']:.2f}" if u["usd_per_iteration"] else ""
    cap_v = f" of ${u['usd_per_version']:.2f}" if u["usd_per_version"] else ""
    print(f"SPEND  iteration ${u['iteration_usd']:.2f}{cap_i} · version ${u['version_usd']:.2f}{cap_v}"
          f" (API prices; no charge with a subscription) · {human_tok(u['version_total'])} tokens")
    print("```")
    for x in s["actions"][:5]:
        print(f"- **{x['kind']}** {x['ref']}: {x['text']}")
    print(f"**Next:** {s['next']}")


def cmd_check(a):
    L.need_ledger()
    rep = L.Report()
    L.check_ledger(rep)
    if a.pipeline and not rep.errors:
        kit_checks = None
        if os.path.exists(os.path.join(HERE, "kits.py")):
            import kits
            kit_checks = kits.check_names()
        L.check_pipeline(rep, a.pipeline, kit_checks)
    if out(rep.as_dict(), a.json):
        sys.exit(1 if rep.errors else 0)
    print_report(rep, f"check {a.pipeline or 'ledger'}")
    sys.exit(1 if rep.errors else 0)


def cmd_next_id(a):
    L.need_ledger()
    print(L.next_id(a.kind))


def cmd_migrate(a):
    L.need_ledger()
    steps = L.migrate(apply=a.apply)
    if not steps:
        print("already on schema 2: nothing to migrate")
        return
    print(("Migrated:" if a.apply else "Would change (dry run; add --apply):"))
    for s in steps:
        print(f"- {s}")
    if a.apply and L.product_tracks_ledger():
        print("note: the product repository tracks .forge/; run `git rm -r --cached .forge` there "
              "so the ledger lives only in its own repository")


# ---------------------------------------------------------------- versions
def cmd_version(a):
    L.need_ledger()
    cfg = L.config()
    if a.sub == "list":
        rows = [{k: v.get(k) for k in ("id", "label", "name", "status", "iterations")}
                for v in L.entities("versions").values()]
        if not out(rows, a.json):
            for v in rows:
                print(f"{v['id']} {v['label']} · {v['status']} · {v['name']} · {len(v['iterations'] or [])} iteration(s)")
        return
    if a.sub == "new":
        vid = L.next_id("version")
        L.save({"id": vid, "label": a.label, "name": a.name or "", "goal": a.goal or "", "status": "planning",
                "iterations": [], "out_of_scope": [], "budget": None,
                "dates": {"created": L.today(), "closed": None}})
        cfg["current_version"] = vid
        L.save_config(cfg)
        L.ledger_commit(f"{vid} {a.label} created")
        print(f"{vid} ({a.label}) created and made current")
        return
    if a.sub == "close":
        vid = a.id or cfg.get("current_version")
        v = L.get(vid)
        open_its = [i for i in v.get("iterations") or [] if L.get(i, {}).get("step") not in ("done", "dropped")]
        if open_its and not a.force:
            raise ForgeError(f"{vid} still has iterations in progress: {', '.join(open_its)} (use --force to close anyway)")
        v["status"] = "closed"
        v.setdefault("dates", {})["closed"] = L.today()
        v["product_commit"] = L.product_head()
        L.save(v)
        L.ledger_commit(f"{vid} {v.get('label')} closed")
        tag = f"v{v.get('label') or vid}"
        L.git("tag", "-f", tag, cwd=L.F)
        print(f"{vid} closed · ledger tagged {tag} · product at {(v['product_commit'] or '')[:10]}")
        return
    if a.sub == "current":
        L.get(a.id)
        cfg["current_version"] = a.id
        L.save_config(cfg)
        L.ledger_commit(f"{a.id} made current")
        print(f"{a.id} is now the current version")


# ---------------------------------------------------------------- decisions
def cmd_issue(a):
    L.need_ledger()
    if a.sub == "close":
        L.close_issue(a.id, a.reason)
        print(f"{a.id} closed (kept in the record with your reason)")
    elif a.sub == "confirm":
        L.confirm_issue(a.id)
        print(f"{a.id} fixed: you saw it gone")
    elif a.sub == "reopen":
        L.reopen_issue(a.id, a.text)
        print(f"{a.id} open again; plan a fix with `forge.py it new \"…\" --fix {a.id}` (the draft sees what was tried)")


def cmd_withdraw(a):
    L.need_ledger()
    L.withdraw_decision(a.id, a.reason)
    print(f"{a.id} withdrawn (kept in the record with your reason)")


def cmd_decide(a):
    """The user's choice on a decision (user, warning, or reopening an implementation one)."""
    L.need_ledger()
    d = L.get(a.id)
    keys = [o.get("key") for o in d.get("options") or []]
    if keys and a.choice not in keys:
        raise ForgeError(f"{a.id}: '{a.choice}' is not an option ({', '.join(keys)})")
    if not (a.why or "").strip():
        raise ForgeError("say why, in your words (--why)")
    if d.get("status") == "decided":
        d.setdefault("history", []).append({"chosen": d.get("chosen"), "rationale": d.get("rationale"),
                                            "decided_by": d.get("decided_by"), "date": d.get("date")})
    d.update({"status": "decided", "chosen": a.choice, "rationale": a.why.strip(), "decided_by": "user",
              "date": L.today()})
    if a.expires:
        d["expires"] = a.expires
    L.save(d)
    L.note_decision(d)
    L.ledger_commit(f"{a.id} decided by the user: {a.choice}")
    print(f"{a.id}: {a.choice} (decided by you)")
    it = L.get(d.get("iteration") or "", {}) if d.get("iteration") else {}
    if a.id in (it.get("asked_first") or []) and all(L.get(x, {}).get("status") == "decided" for x in it["asked_first"]):
        print(f"All of {it['id']}'s first questions are answered: `forge.py it draft {it['id']}`")


def cmd_reopen(a):
    L.need_ledger()
    d = L.get(a.id)
    if d.get("status") != "decided":
        raise ForgeError(f"{a.id} is {d.get('status')}, not decided")
    d.setdefault("history", []).append({"chosen": d.get("chosen"), "rationale": d.get("rationale"),
                                        "decided_by": d.get("decided_by"), "date": d.get("date"),
                                        "reopened": L.today(), "reason": a.reason})
    d.update({"status": "open", "chosen": None, "rationale": None, "decided_by": None})
    if d.get("kind") == "implementation":
        d["kind"] = "user"  # once the user reopens it, it is theirs to decide
    L.save(d)
    L.ledger_commit(f"{a.id} reopened")
    print(f"{a.id} reopened; it is now yours to decide")


# ---------------------------------------------------------------- main
def build_parser():
    ap = argparse.ArgumentParser(prog="forge.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create .forge/ (its own repository)")
    s.add_argument("--name")
    s.add_argument("--label", default="1.0", help="label of the first version")
    s.add_argument("--goal")
    s.add_argument("--kit", help="project kit: web, vivado-fpga, unity, blender, …")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("status", help="the status card")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("check", help="validate the ledger (and a pipeline)")
    s.add_argument("pipeline", nargs="?")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("next-id")
    s.add_argument("kind", choices=list(L.KINDS))
    s.set_defaults(fn=cmd_next_id)

    s = sub.add_parser("migrate", help="convert a schema 0.1 ledger to schema 2 (dry run unless --apply)")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_migrate)

    v = sub.add_parser("version", help="list, create, close or switch versions").add_subparsers(dest="sub", required=True)
    s = v.add_parser("list")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_version)
    s = v.add_parser("new")
    s.add_argument("label")
    s.add_argument("--name")
    s.add_argument("--goal")
    s.set_defaults(fn=cmd_version)
    s = v.add_parser("close")
    s.add_argument("id", nargs="?")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_version)
    s = v.add_parser("current")
    s.add_argument("id")
    s.set_defaults(fn=cmd_version)

    s = sub.add_parser("decide", help="record the user's choice on a decision")
    s.add_argument("id")
    s.add_argument("choice")
    s.add_argument("--why", required=True)
    s.add_argument("--expires", help="for an accepted warning: the version label at which it must be looked at again")
    s.set_defaults(fn=cmd_decide)

    iss = sub.add_parser("issue", help="issues: close, confirm fixed, reopen").add_subparsers(dest="sub", required=True)
    s = iss.add_parser("close", help="it will not be fixed (kept with the reason)")
    s.add_argument("id")
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_issue)
    s = iss.add_parser("confirm", help="you saw it gone after its fix was accepted")
    s.add_argument("id")
    s.set_defaults(fn=cmd_issue)
    s = iss.add_parser("reopen", help="it still happens after its fix")
    s.add_argument("id")
    s.add_argument("--text", required=True, help="what still happens")
    s.set_defaults(fn=cmd_issue)

    s = sub.add_parser("withdraw", help="a decision that no longer applies (kept with the reason, no longer pending)")
    s.add_argument("id")
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_withdraw)

    s = sub.add_parser("reopen", help="reopen a decided decision (it becomes the user's)")
    s.add_argument("id")
    s.add_argument("--reason")
    s.set_defaults(fn=cmd_reopen)

    for mod in ("kits", "iterations", "runner", "chat", "usage"):
        if os.path.exists(os.path.join(HERE, mod + ".py")):
            m = __import__(mod)
            if hasattr(m, "register"):
                m.register(sub)

    s = sub.add_parser("board", help="open the visual board")
    s.add_argument("--port", type=int, default=7777)
    s.add_argument("--demo", action="store_true")
    s.set_defaults(fn=lambda a: __import__("board_server").serve(a.port, a.demo))
    return ap


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except ForgeError as e:
        print(f"forge: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
