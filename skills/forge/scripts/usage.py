"""Where the tokens went, by phase: planning, building, explaining and questions.

Forge records its own calls (drafts, agents, reviews, chat). Planning done in a Claude Code session opened in
the project folder is not a Forge call, so it is read from Claude Code's own transcripts
(~/.claude/projects/<project path>/*.jsonl, no tokens spent) and kept in .forge/usage/sessions.yaml, because
Claude Code deletes old transcripts. Each message is placed by its time: in the version current then, and in
the iteration whose planning was open then (from creation until its design was approved or it was dropped).
Forge's own headless calls (entrypoint sdk-cli) are skipped: they are already counted.
"""
import datetime as dt
import glob
import json
import os
import re

import ledger as L

PHASES = ("planning", "building", "explaining", "questions")
SESSIONS = ("usage", "sessions.yaml")


def transcripts_dir():
    base = os.environ.get("FORGE_CLAUDE_PROJECTS") or os.path.expanduser("~/.claude/projects")
    root = os.path.dirname(os.path.abspath(L.F))
    return os.path.join(base, re.sub(r"[^A-Za-z0-9]", "-", root))


def when(ts):
    try:
        return dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def timeline():
    """From the ledger's own history: when each version became current and when each iteration was being planned."""
    out = L.git("log", "--reverse", "--format=%cI%x09%s", cwd=L.F) or ""
    versions, windows = [], {}
    for line in out.splitlines():
        ts, _, subj = line.partition("\t")
        t = when(ts)
        if not t:
            continue
        if not versions:
            versions.append((t, "V-01"))
        m = re.match(r"(V-\d+) .*created$", subj)
        if m:
            versions.append((t, m.group(1)))
        m = re.match(r"(IT-\d+) (created|design approved|dropped)", subj)
        if m:
            iid, what = m.groups()
            if what == "created":
                windows[iid] = [t, None]
            elif iid in windows and windows[iid][1] is None:
                windows[iid][1] = t
    return versions, windows


def place(t, versions, windows):
    vid = None
    for vt, v in versions:
        if vt <= t:
            vid = v
    open_its = [(w[0], iid) for iid, w in windows.items() if w[0] <= t and (w[1] is None or t <= w[1])]
    return vid or L.config().get("current_version"), (max(open_its)[1] if open_its else None)


def import_sessions():
    """Read the project's Claude Code transcripts and update the per-session usage. Returns True if anything changed."""
    path = L.p(*SESSIONS)
    data = L.load_yaml(path) if os.path.exists(path) else {}
    if data.get("v") != 2:  # before dollars: read every transcript again to price each message at its model
        data = {"v": 2}
    data.setdefault("sessions", {})
    data.setdefault("files", {})
    cfg = L.config()
    d = transcripts_dir()
    files = sorted(glob.glob(os.path.join(d, "**", "*.jsonl"), recursive=True)) if os.path.isdir(d) else []
    changed = False
    versions, windows = None, None
    for f in files:
        st = os.stat(f)
        sig = [int(st.st_mtime), st.st_size]
        rel = os.path.relpath(f, d)
        if data["files"].get(rel) == sig:
            continue
        if versions is None:
            versions, windows = timeline()
        msgs, sid, entry, first, last = {}, None, None, None, None
        for line in open(f, encoding="utf-8", errors="replace"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            sid = sid or e.get("sessionId")
            entry = entry or e.get("entrypoint")
            if e.get("type") != "assistant":
                continue
            m = e.get("message") or {}
            t = when(e.get("timestamp"))
            if not t:
                continue
            msgs[m.get("id") or len(msgs)] = (t, L.usage_of(m.get("usage")), m.get("model"))  # chunks repeat its usage
            first, last = first or t, t
        data["files"][rel] = sig
        changed = True
        if entry == "sdk-cli" or not msgs:  # Forge's own headless calls: already counted where they were made
            continue
        buckets, costs = {}, {}
        for t, u, model in msgs.values():
            vid, iid = place(t, versions, windows)
            key = f"{vid}/{iid or '-'}"
            buckets[key] = L.add_usage(buckets.get(key), u)
            costs[key] = L.usd(costs.get(key, 0) + L.cost_of(u, model or "opus", cfg))
        # one record per transcript file (a session's subagents have their own files)
        data["sessions"][rel] = {"session": sid, "entrypoint": entry, "first": first.isoformat(), "last": last.isoformat(),
                                 "messages": len(msgs), "buckets": buckets, "usd": costs}
    if changed:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        L.dump_yaml(path, data)
        L.ledger_commit("Claude Code session usage imported")
    return changed


def _add(acc, phase, part, u, cost=0.0):
    if not u and not cost:
        return
    acc[phase]["usage"] = L.add_usage(acc[phase]["usage"], u)
    acc[phase]["usd"] += cost or 0.0
    pr = acc[phase]["parts"].setdefault(part, {"usage": {}, "usd": 0.0})
    pr["usage"] = L.add_usage(pr["usage"], u)
    pr["usd"] += cost or 0.0


def _empty():
    return {ph: {"usage": {}, "usd": 0.0, "parts": {}} for ph in PHASES}


def chat_phase(n):
    """A consultation that changed the plan (applied actions) was planning; the others were questions."""
    return "planning" if n.get("applied") else "questions"


def breakdown(vid=None):
    """Tokens of a version by phase and by iteration, with the parts each phase is made of."""
    cfg = L.config()
    vid = vid or cfg.get("current_version")
    v = L.get(vid, {})
    total, per_it = _empty(), {}
    for iid in v.get("iterations") or []:
        it = L.get(iid, {})
        acc = per_it[iid] = _empty()
        toks = it.get("tokens") or {}
        _add(acc, "planning", "drafts", toks.get("draft"), L.part_cost("draft", toks.get("draft"), cfg))
        for k, u in toks.items():
            if k != "draft":
                _add(acc, "explaining", k, u, L.part_cost(k, u, cfg))
        for run in it.get("runs") or []:
            if os.path.isdir(L.p("runs", run)):
                _add(acc, "building", "agents", L.run_usage(run), L.run_cost(run, cfg))
    notes = L.entities("notes").values()
    for n in notes:
        if n.get("version") != vid:
            continue
        acc = per_it.get(n.get("iteration")) or total
        _add(acc, chat_phase(n), "chat", n.get("usage"), L.note_cost(n, cfg))
    import chat
    for c in chat.open_consultations():  # still open: not a note yet, but already spent
        ref = c.get("ref") or ""
        iid = ref if ref.startswith("IT-") else (L.get(ref.split(".")[0], {}).get("iteration")
                                                  if L.kind_of(ref or "x") in ("dec", "req", "issue") else None)
        if not iid and ref.startswith("RUN-"):
            iid = L.load_yaml(os.path.join(L.run_dir(ref.split("/")[0]), "run.yaml")).get("iteration")
        if (L.get(iid, {}).get("version") if iid else L.config().get("current_version")) != vid:
            continue
        applied = any(a.get("status") == "applied" for t in c.get("turns") or [] for a in t.get("actions") or [])
        _add(per_it.get(iid) or total, "planning" if applied else "questions", "chat", c.get("usage"),
             L.cost_of(c.get("usage"), c.get("model") or L.role_model("chat", cfg), cfg))
    path = L.p(*SESSIONS)
    sessions = (L.load_yaml(path) if os.path.exists(path) else {}).get("sessions") or {}
    for s in sessions.values():
        for key, u in (s.get("buckets") or {}).items():
            bv, _, biid = key.partition("/")
            if bv != vid:
                continue
            acc = per_it.get(biid) if biid != "-" else None
            _add(acc or total, "planning", "Claude Code sessions", u, (s.get("usd") or {}).get(key, 0.0))
    for acc in per_it.values():  # the version's totals include every iteration's
        for ph in PHASES:
            for part, x in acc[ph]["parts"].items():
                _add(total, ph, part, x["usage"], x["usd"])

    def shape(acc):
        return {ph: {"usage": acc[ph]["usage"], "usd": L.usd(acc[ph]["usd"]), "total": L.total_tokens(acc[ph]["usage"]),
                     "parts": {k: {"usd": L.usd(x["usd"]), "total": L.total_tokens(x["usage"]), "usage": x["usage"]}
                               for k, x in acc[ph]["parts"].items()}}
                for ph in PHASES}
    return {"version": vid, "phases": shape(total), "iterations": {i: shape(a) for i, a in per_it.items()},
            "sessions": len(sessions), "transcripts": transcripts_dir()}


def cmd_usage(a):
    L.need_ledger()
    if a.import_sessions:
        print("imported" if import_sessions() else "no new session activity")
    b = breakdown(a.version)
    print(f"Spend of {b['version']} by phase, in dollars at API prices (no charge with a subscription) · all tokens:")
    for ph in PHASES:
        x = b["phases"][ph]
        parts = ", ".join(f"{k} ${p['usd']:.2f}" for k, p in x["parts"].items())
        print(f"  {ph:<11} ${x['usd']:>7.2f} · {x['total'] // 1000:>6}k   {parts}")
    for iid, acc in b["iterations"].items():
        print(f"  {iid}: " + " · ".join(f"{ph} ${acc[ph]['usd']:.2f}" for ph in PHASES))
    print(f"Claude Code sessions read from {b['transcripts']} ({b['sessions']} recorded)")


def register(sub):
    s = sub.add_parser("usage", help="tokens by phase (planning, building, explaining, questions), incl. Claude Code sessions")
    s.add_argument("--version", help="V-NN (default: the current one)")
    s.add_argument("--import", dest="import_sessions", action="store_true",
                   help="first read the project's Claude Code transcripts (no tokens)")
    s.set_defaults(fn=cmd_usage)
