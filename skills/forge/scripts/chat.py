"""Consultations: the one chat of a project, answered on demand by `claude -p`.

No session waits in the background. Each question is one headless call with a small
context pack Forge builds from the ledger (the element asked about, its docs and earlier
notes). Follow-ups resume the same call's session while it lasts. When a consultation is
closed only its summary is kept, as a note (NC-NNN) linked to what it was about; the
conversation itself is discarded.
"""
import glob
import json
import os
import re
import subprocess
import uuid

import ledger as L
from ledger import ForgeError

CHAT_DIR = "chat"  # in-progress consultations; ignored by the ledger's git
ID_RE = re.compile(r"\b(REQ-\d{3}(?:\.[a-z])?|DEC-\d{3}|IT-\d{3}|ISS-\d{3}|NC-\d{3}|KN-\d{3}|RUN-\d{4}|V-\d{2})\b")

# The system prompt and the "project record" part of the first message stay byte-identical between
# questions (no dates, fixed order), so the prompt cache serves them; only the part about the element
# asked about and the question itself are new on each call.
SYSTEM = """You are the assistant inside Forge, the board where the user follows the development of one project.
The user wants to understand how and why it is built, and to steer it from here without leaving.

Answer the question directly, grounded in the project record you are given and in the project's files
(you may read them; never change anything). Name files, functions, decisions (DEC-…), requirements
(REQ-…) and iterations (IT-…) when they matter. Pitch it to the user's depth: {depth}. Under 250 words
unless they ask for more. {recommend}

Return JSON with:
- answer: Markdown.
- summary: one or two sentences, the question and the conclusion so far, for the project record.
- effect: what this changes, or "none".
- knowledge: what your answer taught the user that they will want to find again in two months: a
  concept, a technology, where something comes from, how a tool or format works. One entry per idea,
  usually none or one. Each has title (a short topic or question, e.g. "Where the map's country shapes
  come from"), topic (one or two words, e.g. "map data", "web basics"), and body (Markdown, self-contained,
  60-200 words: the general explanation first, then how it shows up in this project, with file names).
  Not for project status, plans or opinions. Don't repeat an entry listed under "Knowledge already
  recorded"; to extend one marked (this version), give its id.
- actions: changes to the project record, only when the user asks for one or plainly agrees to one you
  suggested. They are proposals: the user applies each with a button, so never say they are done.
  Types and their params:
  - new_version {{label, name, goal}}: start a version; later new_iteration actions go into it.
  - new_iteration {{title, description, fixes: [ISS-…], draft: false}}: one feature or fix. The description
    must be complete enough to draft requirements and a design from. When the user lists several things,
    propose one per feature or fix, in the order they should be built.
  - edit_requirement {{id, title, description, acceptance: [{{text, check: test|manual|review}}]}}: only
    while its iteration is at spec or design; give the whole new criteria list.
  - reopen_decision {{id, reason}}: puts a decision back to open so the user can choose again.
  - withdraw_decision {{id, reason}}: a decision that no longer applies (kept in the record, no longer pending).
  - set_budget {{usd_per_iteration, usd_per_version, usd_block_cap}}: dollars at API prices (no charge with a subscription).
  - resume_run {{run}}: continue a build that stopped or failed.
  - drop_iteration {{id, reason}}.
  Each action has type, params, and why (one line). Never name these types to the user: when a change
  would help, propose it as an action (it shows as a card with Apply) and mention it in plain words.
  You cannot decide the user's decisions, approve a design, start a build or accept an iteration: say
  which button on the board does that."""

SCHEMA = {"type": "object", "required": ["answer", "summary"], "properties": {
    "answer": {"type": "string"}, "summary": {"type": "string"}, "effect": {"type": "string"},
    "knowledge": {"type": "array", "items": {"type": "object", "required": ["title", "body"], "properties": {
        "id": {"type": "string"}, "title": {"type": "string"}, "topic": {"type": "string"}, "body": {"type": "string"}}}},
    "actions": {"type": "array", "items": {"type": "object", "required": ["type", "params"], "properties": {
        "type": {"enum": ["new_version", "new_iteration", "edit_requirement", "reopen_decision", "withdraw_decision", "set_budget",
                          "resume_run", "drop_iteration"]},
        "params": {"type": "object"}, "why": {"type": "string"}}}}}}


def cpath(cid):
    return L.p(CHAT_DIR, cid + ".json")


def load(cid):
    if not os.path.exists(cpath(cid)):
        raise ForgeError(f"no open consultation {cid}")
    return json.load(open(cpath(cid), encoding="utf-8"))


def save(c):
    os.makedirs(L.p(CHAT_DIR), exist_ok=True)
    gi = L.p(".gitignore")
    have = open(gi).read() if os.path.exists(gi) else ""
    if "chat/" not in have:
        with open(gi, "a") as fh:
            fh.write("chat/\n")
    tmp = cpath(c["id"]) + ".tmp"
    json.dump(c, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, cpath(c["id"]))


def open_consultations():
    out = []
    if os.path.isdir(L.p(CHAT_DIR)):
        for f in sorted(os.listdir(L.p(CHAT_DIR))):
            if f.endswith(".json"):
                out.append(json.load(open(L.p(CHAT_DIR, f), encoding="utf-8")))
    return out


# ---------------------------------------------------------------- context packs
def _yaml(d, limit=3000):
    import yaml
    return yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=100)[:limit]


def notes_about(ref):
    return [n for n in L.entities("notes").values() if ref and (n.get("ref") == ref or ref in (n.get("refs") or []))]


def project_record():
    """The part of every first message that is the same for any question (kept stable for the prompt cache)."""
    import iterations
    cfg = L.config()
    cur = cfg.get("current_version")
    v = L.get(cur, {})
    parts = [f"Project {cfg.get('project')} · kit {(cfg.get('kit') or {}).get('name')} · current version {v.get('label')} "
             f"({cur}): {v.get('goal') or v.get('name') or ''}"]
    its = L.entities("iterations")
    vers = L.entities("versions")
    lines = []
    for vid, vv in vers.items():
        lines.append(f"- {vid} {vv.get('label')} {vv.get('name') or ''} ({vv.get('status')})")
        for i in vv.get("iterations") or []:
            it = its.get(i, {})
            lines.append(f"  - {i} {it.get('title')} · step {it.get('step')}")
    parts.append("Versions and iterations:\n" + "\n".join(lines))
    issues = [x for x in L.entities("issues").values() if x.get("status") in ("open", "planned")]
    if issues:
        parts.append("Open issues:\n" + "\n".join(f"- {x['id']} ({x.get('status')}): {x.get('text')}" for x in issues))
    import iterations as _it
    if _it.pending_note():
        parts.append(_it.pending_note().strip())
    pend = [x for x in L.entities("decisions").values() if x.get("status") == "open"]
    if pend:
        parts.append("Decisions waiting for the user:\n" + "\n".join(f"- {x['id']} {x.get('title')} ({x.get('iteration')})" for x in pend))
    parts.append("How the project works (documented blocks):\n" + iterations.docs_digest(3000))
    kn = list(L.entities("knowledge").values())
    if kn:
        parts.append("Knowledge already recorded:\n" + "\n".join(
            f"- {k['id']} [{k.get('topic') or 'general'}] {k.get('title')}" + (" (this version)" if k.get("version") == cur else "")
            for k in kn[-80:]))
    return "\n\n".join(parts)


def about(ref):
    """The part that depends on what the question is about."""
    import iterations
    parts = []
    kind = L.kind_of(ref) if ref and not ref.startswith(("docs:", "RUN-")) else None
    if ref and ref.startswith("docs:"):
        bid = ref[5:]
        idx = L.load_yaml(L.p("docs", "index.yaml")) if os.path.exists(L.p("docs", "index.yaml")) else {}
        b = next((x for x in idx.get("blocks") or [] if x.get("id") == bid), None)
        if b:
            parts.append("The block asked about:\n" + _yaml(b))
            md = L.p("docs", b.get("doc") or f"{bid}.md")
            if os.path.exists(md):
                parts.append(open(md, encoding="utf-8").read()[:5000])
    elif ref and ref.startswith("RUN-"):
        run, _, agent = ref.partition("/")
        meta = L.load_yaml(os.path.join(L.run_dir(run), "run.yaml"))
        pipe = L.load_yaml(os.path.join(L.run_dir(run), "pipeline.snapshot.yaml"))
        parts.append(f"Run {run} of {meta.get('iteration')} · state {L.run_state(run)}")
        ev = L.events(run)
        trouble = [e for e in ev if e["kind"] in ("agent_failed", "budget_hit", "waiting_on_user", "owns_violation", "run_finished")
                   or (e["kind"] == "check_result" and not e.get("ok"))]
        if trouble:
            parts.append("Stops and failures:\n" + "\n".join(
                f"- {e['kind']} {e.get('agent', '')} {e.get('reason') or e.get('message') or e.get('result') or ''} "
                f"{('failed: ' + ', '.join(map(str, e.get('failed') or e.get('missing') or [])))[:300] if e['kind'] == 'check_result' else ''}"
                for e in trouble[-12:]))
        if agent:
            blk = next((b for b in (pipe.get("agents") or []) + (pipe.get("checks") or []) if b["id"] == agent), {})
            parts.append("The block asked about:\n" + _yaml(blk))
            mine = [e for e in ev if e.get("agent") == agent]
            parts.append("Its recent activity:\n" + "\n".join(
                f"- {e['ts'][11:19]} {e['kind']} {e.get('text') or e.get('reason') or e.get('failed') or ''}" for e in mine[-25:]))
            rdir = os.path.join(L.run_dir(run), "results")
            reps = sorted(f for f in os.listdir(rdir) if f.startswith(agent + "-loop") and f.endswith(".report.yaml")) \
                if os.path.isdir(rdir) else []
            if reps:
                parts.append("Its last report:\n" + _yaml(L.load_yaml(os.path.join(rdir, reps[-1]))))
            logs = sorted(glob.glob(os.path.join(L.run_dir(run), "logs", f"{agent}-loop*.stderr")))
            if logs and os.path.getsize(logs[-1]):
                parts.append("Its error output (last lines):\n" + "".join(open(logs[-1], errors="replace").readlines()[-15:]))
        else:
            parts.append("Events:\n" + "\n".join(f"- {e['kind']} {e.get('agent', '')}" for e in ev[-40:]))
    elif kind == "dec":
        d = L.get(ref)
        parts.append("The decision asked about:\n" + _yaml(d))
        if d.get("iteration"):
            it = L.get(d["iteration"], {})
            parts.append(f"Its iteration {it.get('id')} {it.get('title')}:\n{iterations.fmt_design(it)}")
    elif kind == "req":
        r = L.get(ref.split(".")[0])
        parts.append(iterations.fmt_req(r))
        if r.get("iteration"):
            parts.append(iterations.fmt_design(L.get(r["iteration"], {})))
    elif kind == "iter":
        it = L.get(ref)
        parts.append(f"Iteration {it['id']} {it.get('title')} · step {it.get('step')}")
        parts += [iterations.fmt_req(L.get(r)) for r in it.get("requirements") or []]
        parts.append(iterations.fmt_design(it))
        if it.get("explanation"):
            parts.append("How it was built:\n" + it["explanation"][:5000])
    elif kind == "version":
        vv = L.get(ref)
        parts.append(_yaml({k: vv.get(k) for k in ("id", "label", "name", "goal", "status", "iterations", "out_of_scope")}))
    elif kind in ("issue", "note", "know"):
        parts.append(_yaml(L.get(ref)))
    earlier = notes_about(ref)
    if earlier:
        parts.append("Earlier consultations about it:\n" + "\n".join(f"- {n['id']}: {n.get('summary')}" for n in earlier[-8:]))
    return "\n\n".join(p for p in parts if p)


def context_pack(ref=None):
    """What a question about `ref` is sent: the project record (in the system prompt, cached on its own)
    and the part about `ref` (in the message)."""
    tail = about(ref) if ref else ""
    return "The project record:\n\n" + project_record() + (f"\n\n---\nThe question is about {ref}:\n\n{tail}" if ref else "")


def message_for(ref, text, extra=""):
    tail = about(ref) if ref else ""
    return (f"The question is about {ref}:\n\n{tail}\n\n---\n" if ref else "") + extra + f"The user asks:\n{text}"


# ---------------------------------------------------------------- ask and close
def logged_in():
    """True/False from `claude auth status` (no model call); None when unknown."""
    cli = L.cli_command()
    if not cli:
        return None
    try:
        r = subprocess.run(cli + ["auth", "status", "--json"], capture_output=True, text=True, timeout=20)
        return bool(json.loads(r.stdout or "{}").get("loggedIn"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def ask(text, ref=None, consult=None):
    import runner
    text = (text or "").strip()
    if not text:
        raise ForgeError("the question is empty")
    cfg = L.config()
    d = (cfg.get("defaults") or {}).get("chat") or {"model": "sonnet", "effort": "low"}
    if consult:
        c = load(consult)
        mine = list(dict.fromkeys(k for t in c["turns"] for k in t.get("knowledge") or []))
        prompt = text + (f"\n\n(Knowledge recorded in this consultation so far: {', '.join(mine)})" if mine else "")
        resume = c["session"]
    else:
        c = {"id": "C-" + uuid.uuid4().hex[:8], "ref": ref, "session": str(uuid.uuid4()), "turns": [],
             "started": L.now(), "usage": {}, "model": d.get("model", "sonnet")}
        prompt = message_for(ref, text)
        resume = None
    kit_area = (cfg.get("kit") or {}).get("area")
    system = SYSTEM.format(depth=L.depth_for(kit_area),
                           recommend="You may say which option you would pick, labelled as your view."
                           if (cfg.get("peer") or {}).get("recommend") else
                           "Where the user has a decision to make, lay out the trade-offs without picking one.")
    # the record goes in the system prompt: it has its own cache breakpoint, so other questions reuse it
    system += "\n\n---\nThe project record:\n\n" + project_record()
    try:
        data, usage, session = runner.claude_once(prompt, d.get("model", "sonnet"), d.get("effort", "low"), schema=SCHEMA,
                                                  system=system, session=None if resume else c["session"], resume=resume,
                                                  cwd=L.code_root())
    except ForgeError:
        if resume:  # the session expired: start again with the context and the summary so far
            prompt = message_for(c.get("ref"), text, f"So far in this consultation: {c['summary']}\n\n" if c.get("summary") else "")
            c["session"] = str(uuid.uuid4())
            data, usage, session = runner.claude_once(prompt, d.get("model", "sonnet"), d.get("effort", "low"),
                                                      schema=SCHEMA, system=system, session=c["session"], cwd=L.code_root())
        else:
            raise
    turn = {"q": text, "a": data.get("answer", ""), "ts": L.now()}
    acts = [{"type": x.get("type"), "params": x.get("params") or {}, "why": x.get("why") or "", "status": "proposed"}
            for x in data.get("actions") or [] if x.get("type") in ACTIONS]
    if acts:
        turn["actions"] = acts
    kn = record_knowledge(c, data.get("knowledge") or [], text)
    if kn:
        turn["knowledge"] = kn
    c["turns"].append(turn)
    c["summary"] = data.get("summary") or c.get("summary")
    c["effect"] = data.get("effect") or c.get("effect")
    c["usage"] = L.add_usage(c.get("usage"), usage)
    save(c)
    return c


def close(cid, summary=None):
    c = load(cid)
    if not c.get("turns"):
        os.remove(cpath(cid))
        return None
    nid = L.next_id("note")
    text = " ".join(t["q"] + " " + t["a"] for t in c["turns"])
    refs = sorted(set(ID_RE.findall(text)) | ({c["ref"]} if c.get("ref") else set()))
    ref = c.get("ref")
    iteration = version = None
    if ref:
        if ref.startswith("IT-"):
            iteration = ref
        elif ref.startswith("RUN-"):
            iteration = L.load_yaml(os.path.join(L.run_dir(ref.split("/")[0]), "run.yaml")).get("iteration")
        elif L.kind_of(ref) in ("dec", "req", "issue"):
            iteration = L.get(ref.split(".")[0], {}).get("iteration")
    version = L.get(iteration, {}).get("version") if iteration else L.config().get("current_version")
    note = {"id": nid, "ref": ref, "refs": refs, "question": c["turns"][0]["q"][:500],
            "summary": (summary or c.get("summary") or c["turns"][-1]["a"][:300]).strip(),
            "effect": c.get("effect") or "none", "turns": len(c["turns"]), "model": c.get("model"),
            "usage": c.get("usage"), "iteration": iteration, "version": version, "date": L.today()}
    kn = list(dict.fromkeys(k for t in c["turns"] for k in t.get("knowledge") or []))
    applied = [f"{a['type']}: {a.get('result') or ''}".strip() for t in c["turns"] for a in t.get("actions") or [] if a.get("status") == "applied"]
    if kn:
        note["knowledge"] = kn
    if applied:
        note["applied"] = applied
        if note["effect"] == "none":
            note["effect"] = "; ".join(applied)[:300]
    L.save(note)
    for k in kn:
        e = L.get(k, {})
        if e:
            e["note"] = nid
            L.save(e)
    os.remove(cpath(cid))
    L.ledger_commit(f"{nid}: consultation" + (f" about {ref}" if ref else ""))
    return note


def edit_note(nid, summary=None, effect=None):
    n = L.get(nid)
    if summary:
        n["summary"] = summary.strip()
    if effect:
        n["effect"] = effect.strip()
    n["edited"] = L.today()
    L.save(n)
    L.ledger_commit(f"{nid} edited")
    return n


# ---------------------------------------------------------------- knowledge
def record_knowledge(c, items, question):
    """Write what an answer taught as KN entries, straight away (an unclosed consultation keeps them too)."""
    cfg = L.config()
    cur = cfg.get("current_version")
    ref = c.get("ref")
    iteration = ref if ref and ref.startswith("IT-") else (L.get(ref.split(".")[0], {}).get("iteration")
                                                            if ref and L.kind_of(ref) in ("dec", "req", "issue") else None)
    out = []
    for it in items:
        title, body = (it.get("title") or "").strip(), (it.get("body") or "").strip()
        if not title or not body:
            continue
        old = L.get(it["id"], {}) if str(it.get("id") or "").startswith("KN-") else {}
        if old and old.get("version") == cur:  # extend this version's entry; older versions stay as they were taught
            old.setdefault("history", []).append({k: old.get(k) for k in ("title", "body", "date")})
            old.update({"title": title[:120], "body": body, "topic": (it.get("topic") or old.get("topic") or "").strip()[:40],
                        "date": L.today(), "consult": c["id"]})
            L.save(old)
            out.append(old["id"])
            continue
        kid = L.next_id("know")
        L.save({"id": kid, "title": title[:120], "topic": (it.get("topic") or "").strip()[:40] or "general", "body": body,
                "version": cur, "iteration": iteration, "ref": ref, "question": question[:300], "consult": c["id"],
                "date": L.today(), "by": "claude"})
        out.append(kid)
    if out:
        L.ledger_commit(f"{', '.join(out)}: knowledge from a consultation")
    return out


def edit_knowledge(kid, title=None, body=None, topic=None):
    k = L.get(kid)
    if title:
        k["title"] = title.strip()[:120]
    if body:
        k["body"] = body.strip()
    if topic:
        k["topic"] = topic.strip()[:40]
    k["edited"] = L.today()
    L.save(k)
    L.ledger_commit(f"{kid} edited by the user")
    return k


def delete_knowledge(kid):
    src = L.path_of(kid)
    if not os.path.exists(src):
        raise ForgeError(f"{kid} not found")
    os.makedirs(L.p("trash", "knowledge"), exist_ok=True)
    os.replace(src, L.p("trash", "knowledge", os.path.basename(src)))
    L.ledger_commit(f"{kid} removed by the user")


# ---------------------------------------------------------------- actions the chat proposes
ACTIONS = ("new_version", "new_iteration", "edit_requirement", "reopen_decision", "withdraw_decision", "set_budget", "resume_run",
           "drop_iteration")


def describe_action(a):
    p = a.get("params") or {}
    return {"new_version": lambda: f"New version {p.get('label')}: {p.get('name') or ''}",
            "new_iteration": lambda: f"New iteration: {p.get('title')}",
            "edit_requirement": lambda: f"Edit {p.get('id')}",
            "reopen_decision": lambda: f"Reopen {p.get('id')}",
            "withdraw_decision": lambda: f"Withdraw {p.get('id')}",
            "set_budget": lambda: "Budget: " + ", ".join(f"{k.replace('usd_', '').replace('_', ' ')} ${v}" for k, v in p.items()),
            "resume_run": lambda: f"Continue {p.get('run')}",
            "drop_iteration": lambda: f"Drop {p.get('id')}"}.get(a.get("type"), lambda: a.get("type"))()


def apply_action(cid, turn, index, execute):
    """Apply one proposed action through `execute(type, params)` (the board's own handlers), then record it."""
    c = load(cid)
    try:
        a = c["turns"][int(turn)]["actions"][int(index)]
    except (IndexError, KeyError, ValueError):
        raise ForgeError("no such action")
    if a.get("status") != "proposed":
        raise ForgeError(f"that action was already {a.get('status')}")
    res = execute(a["type"], a.get("params") or {}) or {}
    a["status"] = "applied"
    a["result"] = res.get("id") or res.get("run") or describe_action(a)
    a["applied"] = L.now()
    save(c)
    return a


def discard_action(cid, turn, index):
    c = load(cid)
    a = c["turns"][int(turn)]["actions"][int(index)]
    if a.get("status") == "proposed":
        a["status"] = "discarded"
        save(c)
    return a


def cmd_chat(a):
    L.need_ledger()
    if a.sub == "ask":
        c = ask(a.text, a.ref, a.consult)
        print(c["turns"][-1]["a"])
        print(f"\n[{c['id']} · {L.total_tokens(c['usage']) // 1000}k tokens so far · close with "
              f"`forge.py chat close {c['id']}`]")
    elif a.sub == "close":
        n = close(a.consult, a.summary)
        print(f"{n['id']} recorded: {n['summary']}" if n else "nothing to record")
    elif a.sub == "list":
        for c in open_consultations():
            print(f"{c['id']} · {c.get('ref') or 'project'} · {len(c['turns'])} question(s) · {c.get('summary') or ''}")
        for n in L.entities("notes").values():
            print(f"{n['id']} · {n.get('ref') or 'project'} · {n.get('summary')}")
    elif a.sub == "apply":
        import board_server
        x = apply_action(a.consult, a.turn, a.index, board_server.chat_action)
        print(f"applied: {describe_action(x)} → {x.get('result')}")
    elif a.sub == "knowledge":
        for k in L.entities("knowledge").values():
            if not a.version or k.get("version") == a.version:
                print(f"{k['id']} · {k.get('version')} · [{k.get('topic')}] {k.get('title')}")
    elif a.sub == "context":
        print(context_pack(a.ref))
    elif a.sub == "status":
        li = logged_in()
        print({True: "claude is logged in", False: "claude is not logged in: run `claude /login` once in a terminal",
               None: "no claude command found (set FORGE_CLAUDE_CLI or chat.cli)"}[li])


def cmd_note(a):
    L.need_ledger()
    n = edit_note(a.id, a.summary, a.effect)
    print(f"{n['id']}: {n['summary']}")


def register(sub):
    c = sub.add_parser("chat", help="consultations: ask, close, list, context, status").add_subparsers(dest="sub", required=True)
    s = c.add_parser("ask")
    s.add_argument("text")
    s.add_argument("--ref", help="what the question is about: REQ-…, DEC-…, IT-…, RUN-…/AG-…, docs:<block>, V-…")
    s.add_argument("--consult", help="continue an open consultation")
    s.set_defaults(fn=cmd_chat)
    s = c.add_parser("close")
    s.add_argument("consult")
    s.add_argument("--summary", help="replace Claude's summary with yours")
    s.set_defaults(fn=cmd_chat)
    s = c.add_parser("list")
    s.set_defaults(fn=cmd_chat)
    s = c.add_parser("apply", help="apply an action the chat proposed")
    s.add_argument("consult")
    s.add_argument("turn", type=int)
    s.add_argument("index", type=int)
    s.set_defaults(fn=cmd_chat)
    s = c.add_parser("knowledge", help="list what the chat has taught, by version")
    s.add_argument("--version", help="V-NN")
    s.set_defaults(fn=cmd_chat)
    s = c.add_parser("context", help="show the context pack a question about REF would get")
    s.add_argument("ref", nargs="?")
    s.set_defaults(fn=cmd_chat)
    s = c.add_parser("status", help="is the claude command logged in? (no tokens)")
    s.set_defaults(fn=cmd_chat)
    s = sub.add_parser("note", help="edit a consultation note's summary")
    s.add_argument("id")
    s.add_argument("--summary")
    s.add_argument("--effect")
    s.set_defaults(fn=cmd_note)
