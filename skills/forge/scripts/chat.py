"""Consultations: the one chat of a project, answered on demand by `claude -p`.

No session waits in the background. Each question is one headless call with a small
context pack Forge builds from the ledger (the element asked about, its docs and earlier
notes). Follow-ups resume the same call's session while it lasts. When a consultation is
closed only its summary is kept, as a note (NC-NNN) linked to what it was about; the
conversation itself is discarded.
"""
import json
import os
import re
import subprocess
import uuid

import ledger as L
from ledger import ForgeError

CHAT_DIR = "chat"  # in-progress consultations; ignored by the ledger's git
ID_RE = re.compile(r"\b(REQ-\d{3}(?:\.[a-z])?|DEC-\d{3}|IT-\d{3}|ISS-\d{3}|NC-\d{3}|RUN-\d{4}|V-\d{2})\b")

SYSTEM = """You answer questions about one project tracked by Forge. The user follows the development
closely and wants to understand how and why it was built this way. Answer the question directly,
grounded in the context given and in the project's files (you may read them; never change anything).
Name files, functions, decisions (DEC-…) and requirements (REQ-…) when they matter. Pitch it to the
user's depth: {depth}. Keep it under 250 words unless they ask for more. {recommend}
Return JSON: answer (Markdown), summary (one or two sentences: the question and the conclusion so far,
for the project record) and effect (what this changes, or "none")."""

SCHEMA = {"type": "object", "required": ["answer", "summary"], "properties": {
    "answer": {"type": "string"}, "summary": {"type": "string"}, "effect": {"type": "string"}}}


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


def context_pack(ref=None):
    """Deterministic context for a question about `ref` (or the project as a whole)."""
    import iterations
    parts = []
    cfg = L.config()
    v = L.get(cfg.get("current_version"), {})
    parts.append(f"Project {cfg.get('project')} · kit {(cfg.get('kit') or {}).get('name')} · version {v.get('label')}: "
                 f"{v.get('goal') or v.get('name') or ''}")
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
        parts.append(f"Run {run} of {meta.get('iteration')} · result {meta.get('result')}")
        ev = L.events(run)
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
        parts.append(_yaml({k: vv.get(k) for k in ("id", "label", "name", "goal", "status", "iterations")}))
        for i in vv.get("iterations") or []:
            it = L.get(i, {})
            parts.append(f"- {i} {it.get('title')} ({it.get('step')})")
    elif kind in ("issue", "note"):
        parts.append(_yaml(L.get(ref)))
    parts.append("How the project works (documented blocks):\n" + iterations.docs_digest(3000))
    earlier = notes_about(ref)
    if earlier:
        parts.append("Earlier consultations about it:\n" + "\n".join(f"- {n['id']}: {n.get('summary')}" for n in earlier[-8:]))
    return "\n\n".join(p for p in parts if p)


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
        prompt = text
        resume = c["session"]
    else:
        c = {"id": "C-" + uuid.uuid4().hex[:8], "ref": ref, "session": str(uuid.uuid4()), "turns": [],
             "started": L.now(), "usage": {}, "model": d.get("model", "sonnet")}
        prompt = "Context (from the project's Forge record):\n\n" + context_pack(ref) + f"\n\nThe user asks:\n{text}"
        resume = None
    kit_area = (cfg.get("kit") or {}).get("area")
    system = SYSTEM.format(depth=L.depth_for(kit_area),
                           recommend="You may say which option you would pick, labelled as your view."
                           if (cfg.get("peer") or {}).get("recommend") else
                           "Where the user has a decision to make, lay out the trade-offs without picking one.")
    try:
        data, usage, session = runner.claude_once(prompt, d.get("model", "sonnet"), d.get("effort", "low"), schema=SCHEMA,
                                                  system=system, session=None if resume else c["session"], resume=resume)
    except ForgeError:
        if resume:  # the session expired: start again with the context and the summary so far
            prompt = ("Context (from the project's Forge record):\n\n" + context_pack(c.get("ref"))
                      + (f"\n\nSo far in this consultation: {c.get('summary')}" if c.get("summary") else "")
                      + f"\n\nThe user asks:\n{text}")
            c["session"] = str(uuid.uuid4())
            data, usage, session = runner.claude_once(prompt, d.get("model", "sonnet"), d.get("effort", "low"),
                                                      schema=SCHEMA, system=system, session=c["session"])
        else:
            raise
    c["turns"].append({"q": text, "a": data.get("answer", ""), "ts": L.now()})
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
    L.save(note)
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
