"""Iterations: one feature through spec → design → build → validate → review → done.

Claude drafts (requirement, design, decisions, pipeline) in one headless call with a
context pack Forge builds itself; the user approves; the runner builds; the user tries
it; Claude explains what was built. The user can do every step from the board.
"""
import json
import re
import os
import string
import subprocess

import ledger as L
from ledger import ForgeError

STEP_NEXT = {"spec": "design", "design": "build", "build": "validate", "validate": "review", "review": "done"}


# ---------------------------------------------------------------- formatting for prompts
def fmt_req(r):
    lines = [f"### {r['id']} · {r.get('title')} ({r.get('priority', 'must')})", "", (r.get("description") or "").strip(),
             "", "Acceptance criteria:"]
    for c in r.get("acceptance") or []:
        lines.append(f"- **{c['id']}** {c['text']} _(checked by {c.get('check', 'test')})_")
    return "\n".join(lines) + "\n"


def fmt_design(it):
    d = it.get("design") or {}
    if not d:
        return "(no design recorded)"
    out = [d.get("summary", "").strip()]
    if d.get("approach"):
        out += ["", d["approach"].strip()]
    if d.get("files"):
        out += ["", "Files:"] + [f"- `{f.get('path')}` ({f.get('change', 'modify')}){': ' + f['note'] if f.get('note') else ''}"
                                  for f in d["files"]]
    decs = [L.get(x, {}) for x in it.get("decisions") or []]
    decided = [x for x in decs if x.get("status") == "decided" and x.get("kind") != "warning"]
    if decided:
        out += ["", "Decisions (follow them):"]
        for x in decided:
            opt = next((o for o in x.get("options") or [] if o.get("key") == x.get("chosen")), {})
            out.append(f"- {x['id']} {x.get('title')}: **{opt.get('name', x.get('chosen'))}**: {x.get('rationale')}")
    return "\n".join(out).strip()


def fmt_checks(kit, checks):
    out = []
    for c in checks:
        if c.get("kind") == "review":
            out.append(f"- {c['id']} {c.get('name')}: a reviewer reads your changes against {', '.join(c.get('criteria') or [])}")
            continue
        for n in c.get("run") or []:
            spec = (kit.get("checks") or {}).get(n) or {}
            out.append(f"- {c['id']} {c.get('name')}: `{n}`: {spec.get('description', '')}")
            cmd = check_command(kit, spec)
            if cmd:
                out.append(f"  To run it yourself: `{cmd}`")
    return "\n".join(out) or "- (none)"


def check_command(kit, spec):
    """The check's command line as an agent can type it in its worktree (no report files)."""
    import kits
    argv = [a for a in spec.get("command") or [] if "{out}" not in str(a)]
    try:
        return " ".join(kits.expand(argv, {"root": ".", "kit": "<kit>"}, kit, ".")) if argv else ""
    except ForgeError:
        return ""


def agent_tools(kit):
    """Absolute paths of the kit's tools, so agents may run them from a worktree that lacks the environment."""
    import kits
    return [t for t in (kits.tool(n, kit, ".") for n in (kit.get("tools") or {})) if t and os.path.isabs(t)]


def project_brief(kit):
    """The stable part of every prompt (kept identical so the cache serves it between agents)."""
    cfg = L.config()
    v = L.get(cfg.get("current_version"), {})
    return "\n".join([
        f"Project: {cfg.get('project')} · version {v.get('label')}: {v.get('goal') or v.get('name') or ''}".strip(),
        f"Kind of project (Forge kit): {kit.get('name')}: {kit.get('description', '')}",
        "Tests are named after the criterion they check: `test_REQ_NNN_x_short_description` "
        "(REQ-001.b → test_REQ_001_b_…), so Forge can map results to criteria.",
    ])


# ---------------------------------------------------------------- context pack
def pending_note():
    """Built iterations the user has not accepted yet: their code is only in the newest build, which Claude reads."""
    pend = L.pending_builds()
    if not pend:
        return ""
    return ("Built and waiting for the user's validation (not in the project folder yet; the folder you are in and the "
            "file list below are the newest build, which includes all of them):\n"
            + "\n".join(f"- {x['iteration']} {x['title']} ({x['run']})" for x in pend) + "\n\n")


def file_tree(limit=250):
    out = L.git("ls-files", cwd=L.code_root()) or ""
    files = [f for f in out.splitlines() if f]
    more = len(files) - limit
    return "\n".join(files[:limit]) + (f"\n… and {more} more" if more > 0 else "")


def docs_digest(limit=6000):
    idx = L.load_yaml(L.p("docs", "index.yaml")) if os.path.exists(L.p("docs", "index.yaml")) else {}
    lines = []
    for b in idx.get("blocks") or []:
        lines.append(f"- **{b.get('name')}** ({b.get('id')}): {b.get('summary', '')} · files: {', '.join(b.get('files') or [])}")
    for e in idx.get("edges") or []:
        lines.append(f"  - {e.get('from')} → {e.get('to')}: {e.get('label', '')}")
    text = "\n".join(lines)
    return text[:limit] or "(nothing documented yet)"


def draft_context(it, kit):
    cfg = L.config()
    v = L.get(it["version"])
    prof = L.profile()
    reqs = L.requirements()
    others = [f"- {r['id']} {r.get('title')} ({r.get('status')})" for r in reqs.values() if r.get("status") != "dropped"]
    tpls = "\n".join(f"- `{n}`: {t.get('description', '')} (agents: "
                     + ", ".join(f"{a['id']} {a.get('name')} [{a.get('role', 'build')}]" for a in t.get("agents") or []) + ")"
                     for n, t in (kit.get("pipelines") or {}).items())
    kept = [L.get(x, {}) for x in it.get("decisions") or []]
    kept = [x for x in kept if x.get("decided_by") == "user" and x.get("status") == "decided"]
    issues = []
    for x in it.get("fixes") or []:
        iss = L.get(x, {})
        issues.append(f"- {x}: {iss.get('text')} (found in {iss.get('iteration')})")
        for at in iss.get("attempts") or []:  # earlier fixes that did not work: don't repeat them
            prev = L.get(at.get("iteration") or "", {}) if at.get("iteration") else {}
            issues.append(f"  - Already tried in {at.get('iteration')} ({prev.get('title', '')}); the user says it still "
                          f"happens: {at.get('still')}" + (f". What that build did: {(prev.get('explanation') or '')[:1200]}"
                                                          if prev.get("explanation") else ""))
    return {
        "project": project_brief(kit),
        "description": (it.get("description") or it.get("title") or "").strip(),
        "goal": v.get("goal") or "", "out_of_scope": "; ".join(v.get("out_of_scope") or []) or "none",
        "depth": L.depth_for(kit.get("area")),
        "areas": "; ".join(f"{a.get('area')}: {a.get('level')}" for a in prof.get("areas") or []) or "not recorded",
        "requirements": "\n".join(others) or "(none yet)",
        "docs": docs_digest(),
        "files": file_tree(),
        "pending": pending_note(),
        "templates": tpls,
        "user_decisions": "\n".join(f"- {x}" for x in kit.get("user_decisions") or []) or "- (none listed)",
        "weak_at": "\n".join(f"- {x}" for x in kit.get("weak_at") or []) or "- (nothing listed)",
        "issues": "\n".join(issues) or "(none)",
        "kept": ("The user already decided these for this iteration; build on them and do not ask them again:\n"
                 + "\n".join(f"- {x['id']} {x.get('title')}: "
                              f"{next((o.get('name') for o in x.get('options') or [] if o.get('key') == x.get('chosen')), x.get('chosen'))}"
                              f" (their reason: {x.get('rationale')})" for x in kept) + "\n\n") if kept else "",
        "recommend": "You may say which option you would pick." if (cfg.get("peer") or {}).get("recommend")
        else "For user decisions, do not say which option you prefer.",
    }


DRAFT_SCHEMA = {
    "type": "object",
    "required": ["title"],  # either a full draft, or only ask_first
    "properties": {
        "title": {"type": "string"},
        "requirements": {"type": "array", "items": {"type": "object", "required": ["title", "description", "acceptance"],
                         "properties": {"title": {"type": "string"}, "description": {"type": "string"},
                                        "priority": {"enum": ["must", "should", "could"]},
                                        "acceptance": {"type": "array", "items": {"type": "object", "required": ["text"],
                                                       "properties": {"text": {"type": "string"},
                                                                      "check": {"enum": ["test", "manual", "review"]}}}}}}},
        "design": {"type": "object", "required": ["summary"], "properties": {
            "summary": {"type": "string"}, "approach": {"type": "string"},
            "diagram": {"type": "object", "properties": {
                "nodes": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"}, "label": {"type": "string"}}}},
                "edges": {"type": "array", "items": {"type": "object", "properties": {"from": {"type": "string"}, "to": {"type": "string"}, "label": {"type": "string"}}}}}},
            "files": {"type": "array", "items": {"type": "object", "properties": {
                "path": {"type": "string"}, "change": {"enum": ["new", "modify", "delete"]}, "note": {"type": "string"}}}},
            "tests": {"type": "array", "items": {"type": "string"}}}},
        "decisions": {"type": "array", "items": {"type": "object", "required": ["title", "kind", "options"], "properties": {
            "title": {"type": "string"}, "kind": {"enum": ["user", "implementation"]}, "context": {"type": "string"},
            "options": {"type": "array", "items": {"type": "object", "properties": {
                "key": {"type": "string"}, "name": {"type": "string"}, "summary": {"type": "string"},
                "pros": {"type": "array", "items": {"type": "string"}}, "cons": {"type": "array", "items": {"type": "string"}}}}},
            "chosen": {"type": "string"}, "rationale": {"type": "string"}, "assumed": {"type": "string"}}}},
        "ask_first": {"type": "array", "items": {"type": "object", "required": ["title", "kind", "options"], "properties": {
            "title": {"type": "string"}, "kind": {"enum": ["user", "implementation"]}, "context": {"type": "string"},
            "options": {"type": "array", "items": {"type": "object", "properties": {
                "key": {"type": "string"}, "name": {"type": "string"}, "summary": {"type": "string"},
                "pros": {"type": "array", "items": {"type": "string"}}, "cons": {"type": "array", "items": {"type": "string"}}}}},
            "chosen": {"type": "string"}, "rationale": {"type": "string"}, "assumed": {"type": "string"}}}},
        "pipeline": {"type": "object", "required": ["template"], "properties": {
            "template": {"type": "string"},
            "agents": {"type": "array", "items": {"type": "object", "properties": {
                "id": {"type": "string"}, "owns": {"type": "array", "items": {"type": "string"}},
                "requirements": {"type": "array", "items": {"type": "integer"}},
                "instructions": {"type": "string"}, "model": {"type": "string"}, "effort": {"type": "string"},
                "assignee": {"enum": ["claude", "user"]}}}}}},
    },
}


# ---------------------------------------------------------------- commands
def new(description, title=None, fixes=None, version=None):
    cfg = L.config()
    vid = version or cfg.get("current_version")
    v = L.get(vid)
    if v.get("status") in ("closed", "abandoned"):
        raise ForgeError(f"{vid} is {v['status']}: start a new version (`forge.py version new <label>`)")
    iid = L.next_id("iter")
    it = {"id": iid, "version": vid, "title": (title or description.strip().splitlines()[0])[:80],
          "description": description.strip(), "step": "spec", "requirements": [], "decisions": [], "design": None,
          "pipeline": None, "runs": [], "questions": [], "issues": [], "fixes": fixes or [], "commits": [],
          "tokens": {}, "dates": {"created": L.today()}}
    L.save(it)
    v.setdefault("iterations", []).append(iid)
    if v.get("status") == "planning":
        v["status"] = "active"
    L.save(v)
    for x in fixes or []:
        iss = L.get(x)
        iss["status"] = "planned"
        iss["fixed_by"] = iid
        L.save(iss)
    L.ledger_commit(f"{iid} created: {it['title']}")
    return it


def draft(iid):
    import kits
    import runner
    it = L.get(iid)
    if it.get("step") not in ("spec", "design"):
        raise ForgeError(f"{iid} is at step {it.get('step')}; drafts are made before the build")
    kit = kits.load()
    ctx = draft_context(it, kit)
    prompt = runner.render("draft-prompt.md", ctx)
    d = (L.config().get("defaults") or {}).get("draft") or {"model": "sonnet", "effort": "medium"}
    data, usage, _ = runner.claude_once(prompt, d.get("model", "sonnet"), d.get("effort", "medium"), schema=DRAFT_SCHEMA,
                                        cwd=L.code_root())
    return apply_draft(iid, data, usage, kit)


STOP = {"the", "a", "an", "of", "to", "for", "and", "or", "is", "it", "in", "on", "from", "with", "which", "what", "how",
        "where", "when", "may", "be", "this", "that", "its", "their"}


def same_question(a, b):
    """Two decision titles that ask the same thing (a redraft often rewords slightly): most meaningful words shared."""
    words = lambda t: {w for w in re.findall(r"[a-z0-9]+", str(t or "").lower()) if w not in STOP}
    x, y = words(a), words(b)
    return bool(x and y) and len(x & y) / len(x | y) >= 0.6


def ask_first(it, data, usage):
    """The drafter found a choice whose answer reshapes the whole draft (one fixed thing or a switcher between several):
    record it as an open user decision and draft after the answer, instead of drafting for a guess and redrafting.
    Returns None when there is nothing new to ask (a full draft is then required)."""
    answered = [L.get(x, {}) for x in it.get("decisions") or []]
    answered = [x for x in answered if x.get("kind") == "user" and x.get("status") == "decided"]
    asks = [d for d in data.get("ask_first") or [] if len(d.get("options") or []) >= 2
            and not any(same_question(d.get("title"), x.get("title")) for x in answered)][:2]
    if not asks or data.get("requirements"):
        return None
    ids = []
    for d in asks:
        did = L.next_id("dec")
        opts = [{"key": o.get("key") or k, "name": o.get("name", ""), "summary": o.get("summary", ""),
                 "pros": o.get("pros") or [], "cons": o.get("cons") or []}
                for k, o in zip(string.ascii_uppercase, d.get("options") or [])]
        L.save({"id": did, "title": d["title"][:80], "kind": "user", "status": "open", "pivotal": True,
                "version": it["version"], "iteration": it["id"], "context": d.get("context", ""), "options": opts,
                "date": L.today()})
        ids.append(did)
    keep = [x for x in it.get("decisions") or [] if L.get(x, {}).get("status") != "superseded"]
    it.update({"decisions": keep + ids, "asked_first": ids, "step": "spec"})
    it.setdefault("tokens", {})["draft"] = L.add_usage((it.get("tokens") or {}).get("draft"), usage)
    L.save(it)
    L.ledger_commit(f"{it['id']} asks {', '.join(ids)} before drafting")
    return {"iteration": it["id"], "asked_first": ids, "requirements": [], "decisions": ids, "pipeline": None,
            "skipped": [], "check": {"errors": [], "warnings": []}, "usage": usage}


def apply_draft(iid, data, usage, kit):
    """Validate a draft and write it into the ledger: requirements, decisions, design, pipeline."""
    it = L.get(iid)
    asked = ask_first(it, data, usage)
    if asked:
        return asked
    problems = []
    if not data.get("requirements"):
        problems.append("no requirements")
    tpl_name = (data.get("pipeline") or {}).get("template")
    tpl = (kit.get("pipelines") or {}).get(tpl_name)
    if not tpl:
        problems.append(f"pipeline template '{tpl_name}' is not one of the kit's ({', '.join(kit.get('pipelines') or {})})")
    if problems:
        raise ForgeError("the draft was not usable: " + "; ".join(problems))
    # replace an earlier draft of this iteration. IDs are never reused (notes, knowledge and the user refer to
    # them): earlier draft requirements go to the trash, Claude's earlier decisions are marked replaced, and the
    # user's own decisions stay with the iteration (the redraft was told to respect them).
    for old in it.get("requirements") or []:
        if os.path.exists(L.path_of(old)):
            os.makedirs(L.p("trash", "requirements"), exist_ok=True)
            os.replace(L.path_of(old), L.p("trash", "requirements", os.path.basename(L.path_of(old))))
    kept_decs = []
    for old in it.get("decisions") or []:
        d = L.get(old, {})
        if not d:
            continue
        if d.get("kind") == "warning" or d.get("decided_by") == "user" or d.get("status") == "withdrawn":
            kept_decs.append(old)
        elif d.get("status") != "superseded":
            d.setdefault("history", []).append({k: d.get(k) for k in ("status", "chosen", "rationale", "decided_by", "date")})
            d.update({"status": "superseded", "replaced_by_redraft_of": iid, "replaced": L.today()})
            L.save(d)
    req_ids = []
    for r in data["requirements"]:
        rid = L.next_id("req")
        letters = iter(string.ascii_lowercase)
        acc = [{"id": f"{rid}.{next(letters)}", "text": c["text"].strip(), "check": c.get("check", "test")}
               for c in r.get("acceptance") or [] if (c.get("text") or "").strip()]
        L.save({"id": rid, "title": r["title"][:80], "description": r.get("description", ""),
                "acceptance": acc, "priority": r.get("priority", "must"), "status": "draft",
                "version": it["version"], "iteration": iid, "drafted_by": "claude"})
        req_ids.append(rid)
    dec_ids = kept_decs
    answered = [L.get(x, {}) for x in kept_decs]
    answered = [x for x in answered if x.get("kind") == "user" and x.get("status") == "decided"]
    skipped = []
    for d in data.get("decisions") or []:
        kind = d.get("kind", "user")
        same = next((x for x in answered if same_question(d.get("title"), x.get("title"))), None)
        if kind != "implementation" and same:  # the redraft asked again what the user already decided: keep their answer
            skipped.append({"title": d.get("title"), "same_as": same["id"]})
            continue
        did = L.next_id("dec")
        opts = [{"key": o.get("key") or k, "name": o.get("name", ""), "summary": o.get("summary", ""),
                 "pros": o.get("pros") or [], "cons": o.get("cons") or []}
                for k, o in zip(string.ascii_uppercase, d.get("options") or [])]
        keys = [o["key"] for o in opts]
        dec = {"id": did, "title": d["title"][:80], "kind": kind, "version": it["version"], "iteration": iid,
               "context": d.get("context", ""), "options": opts, "date": L.today()}
        if kind == "implementation" and d.get("chosen") in keys and d.get("rationale"):
            dec.update({"status": "decided", "chosen": d["chosen"], "rationale": d["rationale"], "decided_by": "claude"})
        else:
            dec.update({"kind": "user", "status": "open"})
            if d.get("assumed") in keys:  # the option the requirements and design were written for
                dec["assumed"] = d["assumed"]
        L.save(dec)
        dec_ids.append(did)
    pid = f"PIPE-{iid}"
    pipe = build_pipeline(pid, iid, tpl_name, tpl, data.get("pipeline") or {}, req_ids, kit)
    L.dump_yaml(L.p("pipelines", pid + ".yaml"), pipe)
    design = data.get("design") or {}
    it.pop("redraft_for", None)  # this draft was written knowing the user's answers
    it.pop("asked_first", None)
    it.update({"title": (data.get("title") or it["title"])[:80], "requirements": req_ids, "decisions": dec_ids,
               "design": {k: design.get(k) for k in ("summary", "approach", "diagram", "files", "tests") if design.get(k)},
               "pipeline": pid, "step": "design"})
    it.setdefault("tokens", {})["draft"] = L.add_usage((it.get("tokens") or {}).get("draft"), usage)
    L.save(it)
    rep = L.Report()
    import kits
    L.check_pipeline(rep, pid, kits.check_names())
    L.ledger_commit(f"{iid} drafted: {len(req_ids)} requirement(s), {len(dec_ids)} decision(s), pipeline {tpl_name}")
    return {"iteration": iid, "requirements": req_ids, "decisions": dec_ids, "pipeline": pid, "skipped": skipped,
            "check": rep.as_dict(), "usage": usage}


def build_pipeline(pid, iid, tpl_name, tpl, overrides, req_ids, kit):
    defaults = (L.config().get("defaults") or {}).get("agent") or {}
    by_id = {a.get("id"): a for a in overrides.get("agents") or []}
    agents = []
    builders = [a for a in tpl.get("agents") or [] if a.get("role", "build") == "build"]
    for a in tpl.get("agents") or []:
        a = dict(a)
        o = by_id.get(a["id"]) or {}
        for k in ("owns", "instructions", "model", "effort", "assignee"):
            if o.get(k):
                a[k] = o[k]
        a.setdefault("model", defaults.get("model", "sonnet"))
        a.setdefault("effort", defaults.get("effort", "medium"))
        if o.get("requirements"):
            a["requirements"] = [req_ids[i - 1] for i in o["requirements"] if 0 < i <= len(req_ids)]
        elif a.get("role", "build") == "tests" or len(builders) == 1:
            a["requirements"] = list(req_ids)
        else:
            a["requirements"] = [r for i, r in enumerate(req_ids) if builders[i % len(builders)]["id"] == a["id"]]
        agents.append(a)
    agent_reqs = {a["id"]: a.get("requirements") or [] for a in agents}
    checks = []
    for c in tpl.get("checks") or []:
        c = dict(c)
        crit = [(x["id"], x.get("check")) for r in agent_reqs.get(c.get("feeds"), []) for x in L.get(r).get("acceptance") or []]
        c["criteria"] = [i for i, ch in crit if ch == "test"] if c.get("kind") == "script" else [i for i, _ in crit]
        checks.append(c)
    review = [x["id"] for r in req_ids for x in L.get(r).get("acceptance") or [] if x.get("check") == "review"]
    if review:
        rd = (L.config().get("defaults") or {}).get("review") or {}
        feeds = next((a["id"] for a in agents if a.get("role", "build") == "build"), None)
        checks.append({"id": f"CHK-{len(checks) + 1}", "name": "Review", "kind": "review", "feeds": feeds,
                       "criteria": review, "model": rd.get("model", "haiku"), "effort": rd.get("effort", "low")})
    return {"id": pid, "iteration": iid, "template": tpl_name, "agents": agents, "checks": checks}


def approve(iid):
    it = L.get(iid)
    if it.get("step") != "design":
        raise ForgeError(f"{iid} is at step {it.get('step')}; only a drafted design can be approved")
    open_user = [d for d in it.get("decisions") or [] if L.get(d, {}).get("status") == "open"
                 and L.get(d, {}).get("kind") == "user"]
    if open_user:
        raise ForgeError(f"decide {', '.join(open_user)} first (`forge.py decide DEC-… <option> --why …`)")
    rep = L.Report()
    import kits
    L.check_pipeline(rep, it["pipeline"], kits.check_names())
    if rep.errors:
        raise ForgeError("the pipeline has errors: " + "; ".join(rep.errors))
    for r in it.get("requirements") or []:
        req = L.get(r)
        req["status"] = "approved"
        L.save(req)
    it["step"] = "build"
    it.setdefault("dates", {})["approved"] = L.today()
    L.save(it)
    L.ledger_commit(f"{iid} design approved")
    return it


def answer(iid, qid, text):
    it = L.get(iid)
    q = next((q for q in it.get("questions") or [] if q.get("id") == qid), None)
    if not q:
        raise ForgeError(f"{iid} has no question {qid}")
    if not (text or "").strip():
        raise ForgeError("the answer is empty")
    q["answer"] = text.strip()
    q["answered"] = L.now()
    L.save(it)
    others = [x for x in it.get("questions") or [] if x.get("agent") == q["agent"] and x.get("run") == q.get("run")
              and not x.get("answer")]
    others += [t for t in it.get("test_changes") or [] if t.get("agent") == q["agent"] and t.get("run") == q.get("run")
               and t.get("status") == "pending"]
    if not others and q.get("run"):
        L.emit(q["run"], "agent_unblocked", agent=q["agent"], question=qid)
    L.ledger_commit(f"{iid} {qid} answered")
    return q


def decide_test_change(iid, tcid, approve, reason=None):
    """The user's answer to a builder's request to change an existing test. Approved: Forge makes the exact edit in
    the builder's worktree (no tokens). Either way it is recorded as the user's decision, with why."""
    it = L.get(iid)
    x = next((t for t in it.get("test_changes") or [] if t.get("id") == tcid), None)
    if not x:
        raise ForgeError(f"{iid} has no test change {tcid}")
    if x.get("status") != "pending":
        raise ForgeError(f"{tcid} was already {x['status']}")
    if not approve and not (reason or "").strip():
        raise ForgeError("say why the test is right as it is")
    if approve:
        wt = os.path.join(L.worktrees_root(), x["run"], x["agent"])
        fp = os.path.realpath(os.path.join(wt, x["file"]))
        if not fp.startswith(os.path.realpath(wt) + os.sep) or not os.path.isfile(fp):
            raise ForgeError(f"{x['file']} is not in {x['agent']}'s worktree")
        text = open(fp, encoding="utf-8").read()
        n = text.count(x["old"])
        if n != 1:
            raise ForgeError(f"the text to replace appears {n} times in {x['file']}; reject it with a note so "
                             f"{x['agent']} proposes an exact edit")
        open(fp, "w", encoding="utf-8").write(text.replace(x["old"], x["new"], 1))
        L.git("add", "--", x["file"], cwd=wt)
        L.git_ok("-c", "user.name=Forge", "-c", "user.email=forge@localhost", "commit", "-qm",
                 "Test updated as approved by the user", cwd=wt)
    did = L.next_id("dec")
    L.save({"id": did, "title": f"Change the test {x.get('test') or x['file']}"[:80], "kind": "user", "version": it["version"],
            "iteration": iid, "context": f"{x['agent']}: {x.get('why')}", "affects": [x["file"]],
            "options": [{"key": "change", "name": "Change the test", "summary": f"{x['old'].strip()[:200]} → {x['new'].strip()[:200]}",
                         "pros": [], "cons": []},
                        {"key": "keep", "name": "Keep the test", "summary": "the code must satisfy it as written", "pros": [], "cons": []}],
            "status": "decided", "chosen": "change" if approve else "keep", "decided_by": "user",
            "rationale": (reason or "").strip() or "approved", "date": L.today()})
    it.setdefault("decisions", []).append(did)
    x.update({"status": "approved" if approve else "rejected", "reason": (reason or "").strip() or None, "decision": did,
              "decided": L.now()})
    L.save(it)
    blocked = [t for t in it.get("test_changes") or [] if t.get("agent") == x["agent"] and t.get("run") == x["run"]
               and t.get("status") == "pending"]
    blocked += [q for q in it.get("questions") or [] if q.get("agent") == x["agent"] and q.get("run") == x["run"]
                and not q.get("answer")]
    if not blocked:
        L.emit(x["run"], "agent_unblocked", agent=x["agent"], change=tcid)
    L.ledger_commit(f"{iid} {tcid} {'approved' if approve else 'rejected'} by the user ({did})")
    return x


def validate(iid, ok=False, issue=None, note=None, merge=True, manual=None, gone=None):
    """Accept the build or report a problem. `manual`: the manual criteria the user checked by hand. `gone`: the issues
    this iteration fixes that the user saw gone in the running build; the others wait as unconfirmed, because passing
    tests say nothing about a problem the user found by hand."""
    it = L.get(iid)
    if it.get("step") != "validate":
        raise ForgeError(f"{iid} is at step {it.get('step')}, not waiting for validation")
    if issue:
        xid = L.next_id("issue")
        L.save({"id": xid, "iteration": iid, "version": it["version"], "text": issue.strip(), "status": "open",
                "date": L.today()})
        it.setdefault("issues", []).append(xid)
        L.save(it)
        L.ledger_commit(f"{xid} reported on {iid}")
        return {"issue": xid}
    if not ok:
        raise ForgeError("say --ok or --issue \"what is wrong\"")
    run = (it.get("runs") or [None])[-1]
    meta = L.load_yaml(os.path.join(L.run_dir(run), "run.yaml")) if run else {}
    waiting = [x for x in meta.get("stacked_on") or [] if L.get(x, {}).get("step") == "validate"]
    if waiting:
        raise ForgeError(f"{iid} was built on top of {', '.join(waiting)}, which you have not accepted yet: "
                         f"accept {waiting[0]} first (what you tried includes it)")
    commit = None
    if merge and (meta.get("integration") or {}).get("branch"):
        commit = merge_into_product(it, meta)
    it["verdict"] = {"ok": True, "by": "user", "date": L.today(), "note": note}
    if manual is not None:  # the manual criteria the user ticked as checked by hand
        it["verdict"]["manual_checked"] = list(manual)
        it["verdict"]["manual_unchecked"] = [c["id"] for r in it.get("requirements") or []
                                             for c in L.get(r, {}).get("acceptance") or []
                                             if c.get("check") == "manual" and c["id"] not in manual]
    it["step"] = "review"
    if commit:
        it.setdefault("commits", []).append(commit)
    L.save(it)
    for x in it.get("fixes") or []:
        iss = L.get(x, {})
        if iss:
            seen = gone is not None and x in gone
            iss["status"] = "fixed" if seen else "unconfirmed"
            if seen:
                iss["confirmed"] = {"by": "user", "date": L.today()}
            L.save(iss)
    L.ledger_commit(f"{iid} accepted by the user" + (f"; product at {commit[:10]}" if commit else ""))
    return {"commit": commit}


def merge_into_product(it, meta):
    dirty = [x for x in (L.git("status", "--porcelain", "--untracked-files=no") or "").splitlines() if x.strip()]
    if dirty:
        raise ForgeError("the product folder has uncommitted changes; commit or stash them before accepting")
    branch = meta["integration"]["branch"]
    ok, outp = L.git_ok("merge", "--no-ff", "-m", it["title"], branch)
    if not ok:
        L.git_ok("merge", "--abort")
        raise ForgeError(f"{it['id']}'s build conflicts with work accepted since it was built. Nothing was changed: "
                         f"rebuild it on top (`forge.py it rebuild {it['id']}`, or Rebuild on the board). {outp[-200:]}")
    commit = L.product_head()
    cleanup(meta)
    return commit


def cleanup(meta):
    """Remove a finished run's worktrees and its forge/* branches from the product repository."""
    run = meta["id"]
    root = os.path.join(L.worktrees_root(), run)
    if os.path.isdir(root):
        for d in sorted(os.listdir(root)):
            L.git("worktree", "remove", "--force", os.path.join(root, d))
    L.git("worktree", "prune")
    for b in (L.git("branch", "--list", f"forge/{run}/*", "--format=%(refname:short)") or "").splitlines():
        if b.strip():
            L.git("branch", "-D", b.strip())


def review(iid):
    """Claude explains what was built against the design, and updates the How it works docs."""
    import kits
    import runner
    it = L.get(iid)
    if it.get("step") != "review":
        raise ForgeError(f"{iid} is at step {it.get('step')}; the review comes after you accept the build")
    run = (it.get("runs") or [None])[-1]
    reports = []
    if run:
        for f in sorted(os.listdir(os.path.join(L.run_dir(run), "results"))):
            if f.endswith(".report.yaml"):
                r = L.load_yaml(os.path.join(L.run_dir(run), "results", f))
                if r.get("explanation") or r.get("notes"):
                    reports.append(f"### {f.split('-loop')[0]}\n{r.get('explanation') or r.get('notes')}")
    base = L.load_yaml(os.path.join(L.run_dir(run), "run.yaml"))["commits"]["base"] if run else None
    stat = L.git("diff", "--stat", base, it["commits"][-1]) if base and it.get("commits") else ""
    idx = L.load_yaml(L.p("docs", "index.yaml")) if os.path.exists(L.p("docs", "index.yaml")) else {"blocks": [], "edges": []}
    kit = kits.load()
    prompt = runner.render("explain-prompt.md", {
        "project": project_brief(kit), "design": fmt_design(it),
        "requirements": "\n".join(fmt_req(L.get(r)) for r in it.get("requirements") or []),
        "reports": "\n\n".join(reports) or "(the builders left no explanation)", "diffstat": stat or "(no diff)",
        "blocks": json.dumps([{k: b.get(k) for k in ("id", "name", "group", "summary")} for b in idx.get("blocks") or []],
                             ensure_ascii=False)[:6000],
        "depth": L.depth_for(kit.get("area")), "explain_with": "; ".join(kit.get("explain_with") or [])})
    schema = {"type": "object", "required": ["explanation", "blocks"], "properties": {
        "explanation": {"type": "string"}, "deviations": {"type": "array", "items": {"type": "string"}},
        "blocks": {"type": "array", "items": {"type": "object", "required": ["id", "name", "summary", "doc"], "properties": {
            "id": {"type": "string"}, "name": {"type": "string"}, "group": {"type": "string"}, "summary": {"type": "string"},
            "files": {"type": "array", "items": {"type": "string"}}, "decisions": {"type": "array", "items": {"type": "string"}},
            "doc": {"type": "string"}}}},
        "edges": {"type": "array", "items": {"type": "object", "properties": {
            "from": {"type": "string"}, "to": {"type": "string"}, "label": {"type": "string"}}}},
        "groups": {"type": "object", "additionalProperties": {"type": "string"}}}}
    d = (L.config().get("defaults") or {}).get("review") or {"model": "haiku", "effort": "low"}
    data, usage, _ = runner.claude_once(prompt, d.get("model", "haiku"), d.get("effort", "low"), schema=schema)
    return apply_review(iid, data, usage)


def apply_review(iid, data, usage):
    it = L.get(iid)
    idx = L.load_yaml(L.p("docs", "index.yaml")) if os.path.exists(L.p("docs", "index.yaml")) else {}
    blocks = {b["id"]: b for b in idx.get("blocks") or []}
    for b in data.get("blocks") or []:
        bid = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in b["id"].lower()).strip("-") or "block"
        cur = blocks.get(bid, {"id": bid, "iterations": [], "decisions": []})
        cur.update({"name": b["name"][:60], "summary": b["summary"][:300], "files": b.get("files") or cur.get("files") or [],
                    "doc": f"{bid}.md"})
        cur["iterations"] = sorted(set(cur.get("iterations") or []) | {iid})
        if b.get("group"):
            cur["group"] = str(b["group"])[:30]
        mine = [d for d in it.get("decisions") or [] if L.get(d, {}).get("status") == "decided"]
        named = [d for d in b.get("decisions") or [] if d in mine]  # the review says which ones shaped this block
        cur["decisions"] = sorted(set(cur.get("decisions") or []) | set(named if b.get("decisions") is not None else mine))
        blocks[bid] = cur
        with open(L.p("docs", f"{bid}.md"), "w", encoding="utf-8") as fh:
            fh.write(b["doc"].strip() + "\n")
    for bid, g in (data.get("groups") or {}).items():  # areas for blocks documented before areas existed
        if bid in blocks and not blocks[bid].get("group") and str(g).strip():
            blocks[bid]["group"] = str(g)[:30]
    edges = {(e["from"], e["to"]): e for e in idx.get("edges") or []}
    for e in data.get("edges") or []:
        if e.get("from") in blocks and e.get("to") in blocks:
            edges[(e["from"], e["to"])] = {"from": e["from"], "to": e["to"], "label": e.get("label", "")}
    L.dump_yaml(L.p("docs", "index.yaml"), {"blocks": list(blocks.values()), "edges": list(edges.values())})
    it["explanation"] = data.get("explanation", "")
    it["deviations"] = data.get("deviations") or []
    it["step"] = "done"
    it.setdefault("tokens", {})["review"] = L.add_usage((it.get("tokens") or {}).get("review"), usage)
    it.setdefault("dates", {})["done"] = L.today()
    L.save(it)
    L.ledger_commit(f"{iid} reviewed and documented")
    return {"iteration": iid, "blocks": sorted(blocks), "usage": usage}


def rebuild(iid):
    """Send an iteration waiting for validation back to the build step, to build it again on top of the latest work."""
    it = L.get(iid)
    if it.get("step") not in ("validate", "build"):
        raise ForgeError(f"{iid} is at step {it.get('step')}")
    on_top = [x["iteration"] for x in L.pending_builds(it["version"]) if iid in x["stacked_on"]]
    if on_top:
        raise ForgeError(f"{', '.join(on_top)} was built on top of {iid}; accept or drop it first")
    it["step"] = "build"
    L.save(it)
    L.ledger_commit(f"{iid} back to build, to rebuild it on top of the latest work")
    return it


def drop(iid, reason):
    it = L.get(iid)
    on_top = [x["iteration"] for x in L.pending_builds(it.get("version")) if iid in x["stacked_on"]]
    if on_top:
        raise ForgeError(f"{', '.join(on_top)} was built on top of {iid} and includes its code: drop or rebuild "
                         f"{on_top[0]} first")
    it["step"] = "dropped"
    it["dropped_reason"] = reason
    for xid in it.get("fixes") or []:  # the issue it was going to fix waits again (or the user closes it)
        iss = L.get(xid, {})
        if iss.get("status") == "planned" and iss.get("fixed_by") == iid:
            iss.update({"status": "open", "fixed_by": None})
            iss.setdefault("history", []).append({"planned_in": iid, "dropped": L.today()})
            L.save(iss)
    for did in it.get("decisions") or []:  # what it asked the user no longer applies
        if L.get(did, {}).get("status") == "open":
            L.withdraw_decision(did, f"{iid} was dropped: {reason}", by="forge")
    L.save(it)
    for r in it.get("requirements") or []:
        req = L.get(r, {})
        if req:
            req["status"] = "dropped"
            L.save(req)
    L.ledger_commit(f"{iid} dropped")


# ---------------------------------------------------------------- CLI
def cmd_it(a):
    L.need_ledger()
    if a.sub == "new":
        it = new(a.description, a.title, a.fix or None)
        print(f"{it['id']} created at step spec: draft it with `forge.py it draft {it['id']}`")
    elif a.sub == "draft":
        if a.from_file:
            import kits
            data = json.load(open(a.from_file))
            res = apply_draft(a.id, data, {}, kits.load())
        else:
            res = draft(a.id)
        if res.get("asked_first"):
            for x in res["asked_first"]:
                d = L.get(x)
                print(f"{x} · {d['title']}: " + " | ".join(f"{o['key']} {o['name']}" for o in d["options"]))
            print(f"Claude asks this before drafting, because the answer reshapes the draft. Decide it "
                  f"(`forge.py decide <id> <option> --why …`), then `forge.py it draft {a.id}` again.")
            return
        print(f"{a.id} drafted: requirements {', '.join(res['requirements'])} · decisions "
              f"{', '.join(res['decisions']) or 'none'} · {res['pipeline']}")
        for e in res["check"]["errors"]:
            print(f"  🔴 {e}")
        for w in res["check"]["warnings"]:
            print(f"  🟡 {w}")
        print(f"Review it, decide any open decisions, then `forge.py it approve {a.id}`")
    elif a.sub == "approve":
        approve(a.id)
        print(f"{a.id} approved: build it with `forge.py run exec {a.id}`")
    elif a.sub == "answer":
        answer(a.id, a.question, a.text)
        print(f"{a.question} answered; resume with `forge.py run exec --resume {a.id}`")
    elif a.sub == "validate":
        res = validate(a.id, ok=a.ok, issue=a.issue, note=a.note, merge=not a.no_merge, gone=a.gone,
                       manual=a.checked if a.checked is not None else None)
        if res.get("issue"):
            print(f"{res['issue']} recorded; plan a fix with `forge.py it new \"…\" --fix {res['issue']}`")
        else:
            print(f"{a.id} accepted" + (f"; merged into your branch at {res['commit'][:10]}" if res.get("commit") else "")
                  + f". Next: `forge.py it review {a.id}`")
    elif a.sub == "review":
        if a.from_file:
            res = apply_review(a.id, json.load(open(a.from_file)), {})
        else:
            res = review(a.id)
        print(f"{a.id} done; documented blocks: {', '.join(res['blocks'])}")
    elif a.sub == "test-change":
        x = decide_test_change(a.id, a.change, a.approve, a.reason)
        print(f"{a.change} {x['status']} ({x['decision']})")
    elif a.sub == "rebuild":
        rebuild(a.id)
        print(f"{a.id} is back at build: `forge.py run exec {a.id}` builds it on top of the latest work")
    elif a.sub == "drop":
        drop(a.id, a.reason)
        print(f"{a.id} dropped")
    elif a.sub in ("show", "list"):
        if a.sub == "list":
            rows = [{k: x.get(k) for k in ("id", "version", "title", "step")} for x in L.entities("iterations").values()]
            if a.json:
                print(json.dumps(rows, indent=1))
            else:
                for r in rows:
                    print(f"{r['id']} {r['version']} · {r['step']:<8} · {r['title']}")
            return
        it = L.get(a.id)
        if a.json:
            print(json.dumps(it, indent=1, default=str, ensure_ascii=False))
            return
        print(f"{it['id']} · {it.get('title')} · step {it.get('step')}")
        for r in it.get("requirements") or []:
            print(fmt_req(L.get(r)))
        print(fmt_design(it))


def register(sub):
    i = sub.add_parser("it", help="iterations: new, draft, approve, answer, validate, review, drop, show, list") \
        .add_subparsers(dest="sub", required=True)
    s = i.add_parser("new")
    s.add_argument("description")
    s.add_argument("--title")
    s.add_argument("--fix", action="append", help="ISS-NNN this iteration fixes")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("draft", help="Claude drafts requirement, design, decisions and pipeline")
    s.add_argument("id")
    s.add_argument("--from-file", help="(tests/demo) apply a draft JSON instead of calling Claude")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("approve")
    s.add_argument("id")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("answer")
    s.add_argument("id")
    s.add_argument("question")
    s.add_argument("text")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("validate")
    s.add_argument("id")
    s.add_argument("--ok", action="store_true")
    s.add_argument("--issue")
    s.add_argument("--note")
    s.add_argument("--no-merge", action="store_true", help="accept without merging into the product branch")
    s.add_argument("--gone", action="append", help="ISS-NNN you saw gone in the running build (else it stays unconfirmed)")
    s.add_argument("--checked", action="append", help="a manual criterion (REQ-NNN.x) you checked by hand in the running build")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("review", help="Claude explains the build and updates How it works")
    s.add_argument("id")
    s.add_argument("--from-file")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("test-change", help="approve or reject a builder's request to change an existing test")
    s.add_argument("id")
    s.add_argument("change", help="TC-n")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--approve", action="store_true")
    g.add_argument("--reject", action="store_true")
    s.add_argument("--reason")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("rebuild", help="build an iteration again on top of the latest work")
    s.add_argument("id")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("drop")
    s.add_argument("id")
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("show")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_it)
    s = i.add_parser("list")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_it)
