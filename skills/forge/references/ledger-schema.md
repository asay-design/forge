# Ledger schema 2

`.forge/` holds everything Forge knows about a project. It is a git repository of its own: every `forge.py` command and board action commits it, and closing a version tags it `v<label>`. The product repository excludes it in `.git/info/exclude`, so a client who gets the product never sees it.

Principles: IDs are stable and never reused (deleted items keep theirs); YAML for things people edit, JSONL for things that happen; only the user decides `user` and `warning` decisions; scripts write events and token counts, never a model.

## Layout

```
.forge/
  forge.yaml                 project settings
  profile.yaml               (optional) overrides ~/.forge/profile.yaml
  kit/<name>/, kit/_lib/     the pinned kit
  versions/V-NN.yaml
  iterations/IT-NNN.yaml
  requirements/REQ-NNN.yaml
  decisions/DEC-NNN.yaml
  issues/ISS-NNN.yaml
  notes/NC-NNN.yaml          consultation summaries (with the knowledge and applied actions they produced)
  knowledge/KN-NNN.yaml      what the chat taught: title, topic, body, version, iteration, question, consult, note, history
  docs/index.yaml, docs/<block>.md      How it works
  pipelines/PIPE-IT-NNN.yaml
  runs/RUN-NNNN/             run.yaml, events.jsonl, pipeline.snapshot.yaml, prompts/, logs/, results/
  chat/                      open consultations (not committed)
  discussions/, flags.jsonl  v1 history, read only
```

## forge.yaml

| Field | Meaning |
|---|---|
| `schema` | `"2"` |
| `project`, `project_id` | Name; a random id that names the worktree folder |
| `current_version` | `V-NN` |
| `kit` | `{name, version, sha, area, settings}`: the pinned kit and the project's settings for it |
| `defaults` | `{agent, review, draft, chat}: {model, effort}` |
| `budget` | `{usd_per_iteration, usd_per_version, max_loops}`: dollars at API list prices (no charge with a subscription); a version's own `budget.usd` overrides `usd_per_version`. Older ledgers in tokens are converted once at the agent model's input price |
| `chat.cli` | The `claude` command, if not on PATH (`FORGE_CLAUDE_CLI` overrides; the desktop app's bundled CLI is found too) |
| `try_files` | Files the product reads but git ignores (e.g. a key file), linked from the project folder into Try it and Run folders |
| `runner` | `{worktrees_dir, usd_block_cap}` (dollars per agent loop); worktrees default to `~/.forge/worktrees/<project_id>/` |
| `tools` | Overrides for kit tool paths |
| `peer.recommend` | Whether Claude may say which option it prefers on user decisions |
| `models` | Alias → model id |
| `migrated_from` | Set by `migrate` |

## profile.yaml

`areas: [{area, level: none|basic|working|expert, notes}]`, optional `detail: basic|intermediate|expert` (forces the depth), plus `explain`/`skip` lists. Depth for a project = `detail`, else the level of the area matching the kit's `area` (none/basic → basic, working → intermediate, expert → expert).

## Version

`id`, `label` (e.g. "3.2"), `name`, `goal`, `status: planning|active|closed|abandoned`, `iterations`, `out_of_scope`, `budget: {max_tokens}`, `dates: {created, closed}`, `product_commit` (product HEAD when closed).

## Iteration

| Field | Meaning |
|---|---|
| `id`, `version`, `title`, `description` | `description` keeps the user's words |
| `step` | `spec → design → build → validate → review → done`, or `dropped` |
| `requirements`, `decisions` | IDs |
| `design` | `{summary, approach, diagram: {nodes[{id,label}], edges[{from,to,label}]}, files[{path, change: new|modify|delete, note}], tests[]}` |
| `pipeline`, `runs` | `PIPE-IT-NNN`; run IDs |
| `questions` | `[{id: Q-n, agent, run, text, answer, answered}]` from agents |
| `issues`, `fixes` | Issues found here; issues this iteration fixes |
| `verdict` | `{ok, by, date, note}` from validation |
| `explanation`, `deviations` | From the technical review |
| `commits` | Product commits it produced (the merge) |
| `tokens` | `{draft, review}` usage of those calls |
| `legacy` | true for history migrated from v1 |

## Requirement

`id`, `title`, `description`, `acceptance: [{id: REQ-NNN.x, text, check: test|manual|review}]`, `priority: must|should|could`, `status: draft|approved|building|passing|failing|dropped`, `version`, `iteration`, `drafted_by`. Criterion IDs never change.

## Decision

| Field | Meaning |
|---|---|
| `kind` | `user` (changes what is observable from outside, or a kit `user_decisions` topic) · `implementation` (how it is done) · `warning` (a tool warning to accept or fix) |
| `status` | `open · decided · superseded` |
| `title`, `context`, `options[{key, name, summary, pros[], cons[]}]` | |
| `chosen`, `rationale`, `decided_by: user|claude`, `date` | `user` and `warning` decisions: only `decided_by: user` |
| `iteration`, `version`, `affects[]` | Where it came from and what it touches |
| `warning` | `{tool_id, file, line, text, severity}` for `kind: warning` |
| `expires` | For an accepted warning: the version label at which it counts as new again |
| `superseded_by`, `history[]` | Earlier choices, with who decided and any reopen reason |

Reopening an `implementation` decision turns it into a `user` one.

## Issue

`id`, `iteration` (found in), `version`, `text`, `status: open|planned|unconfirmed|fixed|wontfix`, `fixed_by`, `date`, `confirmed{by,date}`, `attempts[{iteration, status, still, date, by}]` (fixes that did not work), `closed{reason,by,date}`. Iterations may carry `needs[{what, env?, why, agent, run}]` from their builders.

## Consultation note

`id`, `ref` (what was asked about: an ID, `RUN-NNNN/AG-N` or `docs:<block>`), `refs` (every ID mentioned), `question` (the first one), `summary`, `effect`, `turns`, `model`, `usage`, `iteration`, `version`, `date`, `edited`.

## How it works

`docs/index.yaml`: `blocks: [{id, name, summary, files[], iterations[], decisions[], doc: <id>.md}]`, `edges: [{from, to, label}]`. Each block's Markdown explains what it does, how and why (citing decisions). The technical review updates them; git history keeps every earlier state.

## Pipeline

```yaml
id: PIPE-IT-003
iteration: IT-003
template: feature              # from the kit
agents:
  - id: AG-1
    name: Tests
    role: tests                # tests | build
    assignee: claude           # claude | user
    model: sonnet
    effort: medium
    requirements: [REQ-007]
    owns: ["tests/**"]
    after: []                  # agents that must be done first
    instructions: ""
    max_loops: 3               # optional
checks:
  - id: CHK-1
    name: Tests
    kind: script               # script (kit checks, no tokens) | review (model reads the change)
    run: [tests]               # kit check names
    criteria: [REQ-007.a, REQ-007.b]
    feeds: AG-2                # the builder it judges and loops
```

`forge.py check PIPE-…` checks: enums, unique IDs, known kit checks, existing criteria, no cycles in `after`, every requirement built, every `test` criterion covered, parallel agents owning different files. v1 pipelines are kept with `legacy: true`.

## Runs

`run.yaml`: `id, iteration, version, pipeline, kit, commits: {base, end}, started, ended, result: running|pass|fail, runner_pid, integration: {branch, worktree}, tokens`.

`events.jsonl` (one JSON per line, `ts` and `kind`):

| Kind | Fields |
|---|---|
| `run_started`, `runner_started`, `runner_resumed`, `runner_exited`, `run_finished` | `result`, `reason` |
| `agent_started` | `agent, loop, model, session` |
| `agent_activity` | `agent, loop, text, live_tokens` |
| `agent_finished` | `agent, loop, usage {input, output, cache_read, cache_write}, commit, notes, error` |
| `agent_feedback` | `agent, loop, feedback` (only what failed) |
| `agent_done`, `agent_failed` | `agent, loop / reason` |
| `agent_question`, `agent_unblocked` | `agent, question` |
| `owns_violation` | `agent, files` (undone) |
| `check_started`, `check_result` | `check, agent, loop, ok, criteria, failed, missing, errors, metrics, warnings, new_warnings, usage` |
| `warning_new` | `decision, tool_id` |
| `budget_hit`, `waiting_on_user` | `message`, `reason: question|budget` |
| `merged` | `branch, commit, worktree` |

`results/` holds each agent's report per loop (`changed_files, notes, questions, explanation`) and each check's normalised result; `prompts/` every prompt sent; `logs/` the raw stream of each agent loop and each check's output.

## Tokens

Usage is always split into `input`, `output`, `cache_read`, `cache_write`. Spend and budgets are dollars at the API list prices of the model that made each call (`ledger.PRICES`, overridable per family in `forge.yaml → pricing`); raw tokens are kept as detail.


## Knowledge (KN-NNN)

Written as soon as a chat answer teaches something the user will want to find again (a concept, a
technology, where something comes from). Fields: `title`, `topic`, `body` (Markdown), `version` (when it was
taught), `iteration`/`ref` (what the question was about), `question`, `consult`, `note` (the NC written when
the consultation closed), `date`, `by: claude`, optional `edited` and `history` (earlier wordings; only entries
of the current version are extended, older versions keep what they taught). Removed entries move to
`trash/knowledge/` and their IDs are never reused.

## Chat actions

A chat answer may carry proposed `actions` (`new_version`, `new_iteration`, `edit_requirement`,
`reopen_decision`, `set_budget`, `resume_run`, `drop_iteration`). They are stored in the open consultation
with `status: proposed` and change nothing until the user applies one, which runs the same handler as the
board's button. Deciding the user's decisions, approving, building and accepting are never actions.


## Decision status `withdrawn`

A decision that no longer applies (`forge.py withdraw DEC-… --reason`, the board's "No longer applies", or the
chat's proposed `withdraw_decision`). Nothing is deleted: `withdrawn{reason, by, date}` and the earlier state in
`history`. Dropping an iteration withdraws its open decisions (`by: forge`). A redraft never deletes or reuses
IDs: earlier draft requirements move to `trash/requirements/`, Claude's earlier decisions become `superseded`
with `replaced_by_redraft_of`, and the user's own decisions stay with the iteration and are given to the redraft.

## usage/sessions.yaml

Tokens of Claude Code sessions opened in the project folder, read from Claude Code's transcripts
(`~/.claude/projects/<folder>/*.jsonl`; `FORGE_CLAUDE_PROJECTS` overrides the base) by `forge.py usage --import`
and by the board every minute. One record per transcript file: `session`, `entrypoint`, `first`, `last`,
`messages`, `buckets` (`V-NN/IT-NNN` or `V-NN/-` → usage, by the time of each message: the version current then
and the iteration being planned then, from its creation to its design approval). Forge's own headless calls
(`entrypoint: sdk-cli`) are skipped. `forge.py usage` shows a version's tokens by phase: planning (drafts, chat
that applied changes, these sessions), building (agents), explaining (reviews), questions (other chat).
