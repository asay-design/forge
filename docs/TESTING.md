# Forge v2 — manual test plan

Steps marked **◆** spend tokens from your Claude plan. Everything else is free.

## A · Automated

```bash
cd path/to/forge && .venv/bin/pytest
```
- [ ] A1 · All tests pass (3 skipped unless `FORGE_TOOL_TESTS=1`; the v1 migration test needs `FORGE_V1_PROJECT=path/to/a/v1/project`).
- [ ] A2 · `FORGE_TOOL_TESTS=1 .venv/bin/pytest -k real_tool`: Vivado synthesis, Unity EditMode and Blender checks run for real.

## B · The demo board (free)

`tools/demo.sh`, then http://127.0.0.1:7777.

| # | Do | Expect |
|---|---|---|
| B1 | Status | IT-002 at Design; 3 actions: DEC-003, warning DEC-004, approval |
| B2 | Decisions → DEC-003 → pick an option, write why → Decide | "You chose …" with your words; Status loses that action |
| B3 | Plan → IT-002 → **Approve and build** | Toast "the build started" |
| B4 | Pipeline | AG-1 active, then AG-2 with live activity ("ran python -m pytest…"); the edge animates; tokens grow; run log fills |
| B5 | Status → **Try it and decide** → Accept | Merged; after a few seconds IT-002 is Done |
| B6 | How it works | Slugify, Post URLs and Reading time blocks; each with files, decisions and the iterations that built it |
| B7 | How it works → **As of v1.0** | Only what existed when 1.0 closed |
| B8 | Any **Ask** → ask → **Close and keep summary** | The answer appears; the note shows under the element's Consultations |
| B9 | Detail: Basic → Expert | Plan shows files, tests and the pipeline table only at Expert |
| B10 | Versions | 1.0 closed with tag and product commit; Decisions of 1.0; How it worked in 1.0 |
| B11 | Phone width | No sideways scroll; the menu becomes a strip; the chat is a bottom sheet |

## C · A real project ◆

```bash
claude /login      # once, if `forge.py chat status` says it isn't logged in
mkdir -p /tmp/forge-real && cd /tmp/forge-real && git init -q && echo x > README.md && git add -A && git commit -qm start
python3 ~/.claude/skills/forge/scripts/forge.py init --kit web --goal "A slugify helper"
python3 ~/.claude/skills/forge/scripts/forge.py board --port 7790
```
Set `defaults.agent` to `haiku · low` in `.forge/forge.yaml` to keep it cheap.

- [ ] C1 ◆ · Status → Next feature: "slugify(title) for URLs, dropping punctuation" → Create and draft. Expect a requirement, a design with files, decisions and a pipeline within a minute or two.
- [ ] C2 ◆ · Approve and build. Watch the Pipeline. Expect pass or a clear failure; the tokens per block are real.
- [ ] C3 ◆ · Accept; the explanation appears in Plan and How it works.
- [ ] C4 ◆ · Ask about a decision; close; the note is linked.
- [ ] C5 · `git log` in the product: the merge has the iteration's title and no Forge IDs; `git -C .forge log` has the ledger's history.

## D · Migrate a v1 project (free)

```bash
cd path/to/your-v1-project && python3 ~/.claude/skills/forge/scripts/forge.py migrate
python3 ~/.claude/skills/forge/scripts/forge.py migrate --apply && python3 ~/.claude/skills/forge/scripts/forge.py board --port 7778
```
- [ ] D1 · The dry run lists the changes and changes nothing.
- [ ] D2 · After `--apply`: `check` passes; Versions → History from Forge v1 lists IT-001 with RUN-0001; the decisions keep their choices.
