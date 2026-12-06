# Forge ledger — schema v0.1

> Status: **v0.1 accepted** (2026-12-05). Decisions Q1–Q6 are recorded at the end.

The ledger is the single source of truth for a project managed with Forge.
Skills, agents, hooks and the board only **read and write these files**; none of them keeps state of its own.

---

## 1. Principles

| # | Rule | Why |
|---|---|---|
| P1 | Every entity has a **stable ID**, never reused or renumbered | You can always answer "what was REQ-014?" months later |
| P2 | Plain text only: **YAML** for things you edit, **JSONL** for things that happen | Readable in git diffs, editable by hand, no database |
| P3 | Lives in `.forge/` **inside the project repo** | Ledger history = commit history |
| P4 | Runs are **append-only** and snapshot their inputs | A run can be explained and repeated exactly |
| P5 | Only the **user** can set a decision's `chosen` or approve a requirement | Claude proposes; you decide |
| P6 | Every one-line field (`title`, `summary`, `goal`) has a hard length limit | Keeps the board readable at any scale |

---

## 2. Folder layout

```
.forge/
├── forge.yaml                  # project config, defaults, budgets
├── profile.yaml                # optional override of ~/.forge/profile.yaml (Q2)
├── versions/
│   └── V-01.yaml
├── requirements/
│   └── REQ-001.yaml
├── decisions/
│   └── DEC-001.yaml
├── pipelines/
│   ├── PIPE-V01.yaml           # agents, validators, wiring
│   └── PIPE-V01.layout.json    # board positions only (kept apart so moves don't pollute diffs)
├── runs/
│   └── RUN-0001/
│       ├── run.yaml            # summary, written when the run ends
│       ├── pipeline.snapshot.yaml
│       ├── events.jsonl        # live progress, appended by hooks + orchestrator
│       ├── prompts/            # the exact prompt each block received, per loop
│       ├── results/            # validator JSON results
│       └── logs/               # raw test output, referenced by flags
├── discussions/
│   └── REQ-004.jsonl           # append-only debate on one requirement or decision (§5.9)
├── trash/                      # what the user deleted on the board, same layout; IDs here are never reused
└── flags.jsonl                 # append-only flag events (see Q3)
```

---

## 3. IDs

| Entity | Format | Example | Scope |
|---|---|---|---|
| Version | `V-NN` | `V-03` | project |
| Requirement | `REQ-NNN` | `REQ-014` | project (survives across versions) |
| Acceptance criterion | `REQ-NNN.x` | `REQ-014.b` | requirement |
| Decision | `DEC-NNN` | `DEC-007` | project |
| Pipeline | `PIPE-Vnn[-k]` | `PIPE-V03-2` | version (`-k` = revision) |
| Agent block | `AG-N` | `AG-2` | pipeline |
| Validator block | `VAL-N` | `VAL-1` | pipeline |
| Run | `RUN-NNNN` | `RUN-0412` | project |
| Flag | `FLAG-NNNN` | `FLAG-0091` | project |

Next free number = highest existing + 1. IDs of deleted items are never reused.

---

## 4. Shared vocabularies

**Status colours on the board** — every entity maps to one of these five:

| Board state | Meaning |
|---|---|
| ⚪ `idle` | Not started / draft |
| 🔵 `active` | Being worked on right now |
| 🟢 `pass` | Done and validated |
| 🟡 `warn` | Done, with warnings or open questions |
| 🔴 `fail` | Failing, blocked, or budget exhausted |

**Models** — aliases in files you edit: `haiku` · `sonnet` · `opus` · `fable`.
Runs record the resolved model ID (e.g. `claude-sonnet-5-5`) for reproducibility.

**Effort** — `low` · `medium` · `high` · `xhigh` · `max`.

**Stages** — `strategy` (0) · `prerequisites` (1) · `implementing` (2) · `validation` (3).

---

## 5. Entities

### 5.1 `forge.yaml` — project config

| Field | Type | Req. | Notes |
|---|---|---|---|
| `schema` | string | ✔ | Ledger schema version, e.g. `"0.1"` |
| `project` | string | ✔ | Display name |
| `current_version` | Version ID | ✔ | What the board opens on |
| `defaults.agent` | `{model, effort}` | ✔ | Pre-filled when you drop a new agent block |
| `defaults.validator` | `{model, effort}` | ✔ | Same for validators |
| `defaults.orchestrator` | `{model, effort}` | ✔ | The session that runs the loop |
| `budget.max_loops` | int | ✔ | Per agent, per run |
| `budget.max_tokens` | int | — | Per run; run stops and reports when hit |
| `peer.recommend` | bool | ✔ | May Claude state a preferred option? (see Q1) |
| `models` | alias → model ID | — | Recorded in each run; defaults to the current Claude 5 IDs |

### 5.2 `profile.yaml` — experience profile (output of the interview)

Lives in `~/.forge/profile.yaml`; a project file overrides it field by field.

| Field | Type | Notes |
|---|---|---|
| `areas[]` | `{area, level, notes}` | `level`: `none` · `basic` · `working` · `expert` |
| `depth` | enum | How deep proposals go: `guided` · `standard` · `terse` |
| `explain` | list | Topics you want explained when they come up |
| `skip` | list | Topics you don't need explained |

### 5.3 Version — `versions/V-NN.yaml`

A version is **what this iteration is chasing**: a goal plus a frozen set of requirements.

| Field | Type | Req. | Notes |
|---|---|---|---|
| `id` | Version ID | ✔ | |
| `name` | string ≤ 40 | ✔ | Short label: "Offline mode" |
| `goal` | string ≤ 120 | ✔ | One line: what "done" means for this version |
| `status` | enum | ✔ | `planning` → `frozen` → `implementing` → `validating` → `released` · or `abandoned` |
| `requirements` | REQ IDs | ✔ | Frozen once `status ≥ frozen` |
| `decisions` | DEC IDs | — | Decisions taken for this version |
| `pipeline` | PIPE ID | — | Current pipeline revision |
| `out_of_scope` | list of strings | — | Explicitly *not* in this version |
| `dates` | `{created, frozen, released}` | ✔ | ISO dates |
| `budget` | `{max_tokens}` | — | Ceiling for the whole version: all runs + Claude's discussion replies. The board warns at 80% |

### 5.4 Requirement — `requirements/REQ-NNN.yaml`

Shown on the board as a **bullet** (`title`) that expands to `description` + criteria.

| Field | Type | Req. | Notes |
|---|---|---|---|
| `id` | REQ ID | ✔ | |
| `title` | string ≤ 60 | ✔ | The bullet |
| `description` | text | ✔ | The expanded view; short paragraphs or bullets |
| `acceptance[]` | `{id, text, check}` | ✔ | Testable criteria; `check` = how it will be verified (`test` · `manual` · `review`) |
| `priority` | enum | ✔ | `must` · `should` · `could` |
| `status` | enum | ✔ | `draft` → `reviewed` → `approved` → `building` → `passing` · or `failing` · `dropped` |
| `version` | Version ID | ✔ | Version it currently belongs to |
| `depends_on` | REQ IDs | — | Ordering hint for the pipeline |
| `touches` | path globs | — | Files it is expected to change; drives the hazard map and the overlapping-agent checks |
| `group` | string ≤ 30 | — | Label that groups requirements on the board; a whole group can be dragged onto an agent |
| `model_hint` | `{model, effort?, reason}` | — | Suggested model for the work. Pre-flight **warns** when the agent building it uses another model |
| `hazards[]` | `{level, with, files, summary, fix, source, resolution}` | — | Claude's analysis of conflicts with other requirements. `level`: `warning` · `critical`. `resolution` is written by you |
| `review[]` | `{date, kind, note, resolution}` | — | Claude's peer review. `kind`: `question` · `risk` · `suggestion`. `resolution` is written by you |
| `decisions` | DEC IDs | — | Decisions that shaped it |

Rule: a requirement can only reach `approved` when every `review[]` item and every **critical** `hazards[]` item has a `resolution`. A version can't be frozen while `forge.py hazards` reports an open critical (including overlaps nobody has analyzed yet).

Criterion IDs never change once given: editing keeps them, and a new criterion takes the next free letter.

### 5.5 Decision — `decisions/DEC-NNN.yaml`

Each options table Claude shows you is saved as a decision, whatever you end up choosing.

| Field | Type | Req. | Notes |
|---|---|---|---|
| `id` | DEC ID | ✔ | |
| `title` | string ≤ 60 | ✔ | The question being decided |
| `stage` | stage | ✔ | |
| `context` | text ≤ 3 lines | ✔ | Why this needs deciding |
| `options[]` | `{key, name, summary, pros[], cons[], effort}` | ✔ | 2–4 options; `effort`: `S` · `M` · `L` |
| `recommendation` | `{key, reason}` | — | Only if `peer.recommend: true` |
| `status` | enum | ✔ | `open` → `decided` · or `superseded` |
| `chosen` | option key | when decided | **Set by user only** |
| `rationale` | text | when decided | In your words |
| `supersedes` | DEC ID | — | When a later decision replaces this one |
| `history[]` | `{chosen, rationale, date, reopened}` | — | Earlier choices, kept when the user reopens a decided decision |
| `date` | ISO date | ✔ | |

### 5.6 Pipeline — `pipelines/PIPE-Vnn.yaml`

The graph you build on the board. Editing a pipeline after a run has used it creates a **new revision** (`-2`, `-3`…), so old runs keep pointing at what they actually ran.

**Agent block**

| Field | Type | Req. | Notes |
|---|---|---|---|
| `id` | `AG-N` | ✔ | |
| `name` | string ≤ 30 | ✔ | |
| `role` | enum | — | `build` (default, a **builder**) · `tests` (a **test writer**: writes the tests checkers run, before any build; they are then locked) |
| `model`, `effort` | alias, enum | ✔ | Defaults from `forge.yaml` |
| `requirements` | REQ IDs | ✔ | What this agent builds |
| `owns` | path globs | — | Files it may change; others are read-only to it |
| `isolation` | enum | ✔ | `worktree` (default) · `shared` |
| `instructions` | string ≤ 1500 | — | Extra instructions from you, added word for word to the block's prompt (older pipelines: `directives`, a list) |
| `max_loops` | int | — | Overrides the budget for this agent |

**Validator block**

| Field | Type | Req. | Notes |
|---|---|---|---|
| `id` | `VAL-N` | ✔ | |
| `name` | string ≤ 30 | ✔ | |
| `kind` | enum | ✔ | `unit` · `integration` · `e2e` · `lint` · `review` |
| `model`, `effort` | alias, enum | ✔ | Usually `haiku` / `low` |
| `checks` | criterion IDs | ✔ | e.g. `REQ-001.a` |
| `command` | string | if not `review` | What actually runs |
| `tests` | path globs | — | Other test files it relies on (already reviewed by you); builders may not own them |
| `tests_by` | AG IDs | — | Test writers whose locked tests it runs. Their `owns` are added to the protected files |
| `feeds` | AG IDs | ✔ | The builder that receives its flags (exactly one in v0.1; never a test writer) |
| `instructions` | string ≤ 1500 | — | Extra instructions from you, word for word in its prompt |

**Pipeline-level**

| Field | Type | Req. | Notes |
|---|---|---|---|
| `id`, `version` | | ✔ | |
| `budget` | `{max_loops, max_tokens}` | — | Overrides `forge.yaml` |
| `tests_review` | enum | — | `user` (default: you review new tests before they lock) · `auto` |
| `on_budget_exhausted` | enum | ✔ | `stop_and_report` (decided) |

**Checks the board runs before you can start a pipeline**

| Check | Level |
|---|---|
| Every `approved` requirement of the version is assigned to an agent | 🔴 error |
| Every `acceptance` criterion with `check: test` is covered by a validator | 🔴 error (see Q5) |
| Two agents' `owns` / `touches` overlap while both use `shared` isolation | 🔴 error |
| Overlap with `worktree` isolation (will need a merge) | 🟡 warning |
| An agent with no validator feeding it | 🟡 warning |
| A builder owns files listed in a validator's `tests` | 🔴 error |
| A validator feeds more than one agent (not supported in v0.1) | 🔴 error |
| A checker feeds a test writer, or names a `tests_by` that isn't one | 🔴 error |
| A test writer without `owns` | 🔴 error |
| A test writer no checker uses · a checker of test criteria with no test writer | 🟡 warning |

### 5.7 Run — `runs/RUN-NNNN/`

**`run.yaml`** (summary, written at the end; the board computes the same numbers live from events while running)

| Field | Notes |
|---|---|
| `id`, `version`, `pipeline` | |
| `pipeline_hash` | Hash of `pipeline.snapshot.yaml` |
| `commits` | `{base, end}`; `end` is per agent branch |
| `worktrees` | Agent → worktree path (`.forge-worktrees/RUN/AG-N`, branch `forge/RUN/AG-N`) |
| `models` | Alias → resolved model ID actually used |
| `started`, `ended`, `duration_s` | |
| `result` | `pass` · `fail` · `budget` · `aborted` |
| `agents[]` | `{id, loops, tokens, result}` |
| `validators[]` | `{id, executions, tokens, passed, failed}` |
| `flags` | `{opened: [...], resolved: [...], still_open: [...]}` |
| `tokens` | `{total, by_model}` (see Q4) |

**`events.jsonl`** — one line per event; this is what drives live progress.

```json
{"ts":"2026-12-05T10:02:11Z","kind":"agent_started","agent":"AG-1","loop":1}
```

| `kind` | Extra fields |
|---|---|
| `run_started` / `run_finished` | `result` |
| `agent_started` / `agent_finished` | `agent`, `loop`, `tokens` |
| `validator_started` / `validator_result` | `validator`, `passed[]`, `failed[]`, `warned[]`, `log`, `tokens` |
| `flag_opened` / `flag_resolved` / `flag_carried` | `flag` |
| `loop` | `agent`, `loop`, `reason` (which flags it is fixing) |
| `warning` | `message` |
| `budget_hit` | `limit` (`loops` · `tokens`), `agent?` |
| `tests_locked` | `agent` (the writer), `version`, `files` |
| `tests_reopened` | `agent`, `reason` (the user's words) |
| `tests_tampered` | `validator`, `agent`, `files` (`changed\|deleted\|added path`); that result is void |
| `test_disputed` / `dispute_upheld` | `flag`, `criterion`, `validator?` |

**`tests.lock.json`** — the locked tests, per test writer: `{version, locked, globs, commit, files: {path: sha256}, copies: {builder: commit}, history: [{version, locked, files, reason}], upheld: [{criterion, reason, flag}], reopen?: {ts, reason, flags}}`.

### 5.8 Flag — `flags.jsonl`

A flag is a problem raised by a validator and handed back to an agent.

| Field | Notes |
|---|---|
| `id` | `FLAG-NNNN` |
| `event` | `opened` · `resolved` · `wontfix` · `reopened` · `carried` (still failing in a later run: same flag, new `run`) |
| `run`, `loop` | Where it happened |
| `validator`, `agent` | Who raised it / who must fix it |
| `criterion` | e.g. `REQ-002.b`; `locked-tests` when a builder changed locked tests; a `VAL-N` ID for a problem that belongs to no criterion |
| `test` | On disputes: the test in question |
| `severity` | `error` · `warning` · `info` · `dispute` (a checker thinks a locked test doesn't match its criterion; `agent` is the test writer, and only the user resolves it) |
| `summary` | ≤ 100 chars: *why* it failed, in plain words |
| `log` | Path into `runs/RUN-NNNN/logs/` |

The current state of a flag = its latest event. "What failed last week?" = filter `opened` events by date.

### 5.9 Discussion — `discussions/<REQ-NNN|DEC-NNN>.jsonl`

A debate between the user and Claude about one requirement or decision, kept so the *why* behind an edit survives.

| Field | Notes |
|---|---|
| `ts` | ISO timestamp |
| `by` | `user` · `claude` |
| `kind` | `message` · `settled` (the user's conclusion; Claude then proposes the edits it implies) |
| `text` | Markdown; Claude keeps to bullets, < 180 words |
| `model`, `tokens` | On Claude's replies, when known; tokens count toward the version budget |

A thread is **waiting for Claude** when its last line is a user `message`. `forge.py status` lists those threads across all versions.

---

## 6. How the board answers your three worries

| Question | Where it comes from |
|---|---|
| *Which feature am I really implementing?* | `forge.yaml → current_version` → version `goal` + its requirements |
| *What failed last week?* | `flags.jsonl` filtered by date, grouped by requirement |
| *What is this version chasing?* | Version `goal`, `requirements`, `out_of_scope` |
| *Where is the run right now?* | Last lines of the active run's `events.jsonl` |

---

## 7. Decisions (2026-12-05)

| # | Question | Decided |
|---|---|---|
| **Q1** | May Claude say which option it would pick? | **No**: pros and cons only (`peer.recommend: false`), changeable per project |
| **Q2** | Profile per project or global? | **Global** `~/.forge/profile.yaml`, with an optional project `.forge/profile.yaml` override |
| **Q3** | Flag storage | **One append-only `flags.jsonl`** |
| **Q4** | Token counts per agent | **Best effort**: `null` when unavailable; to verify in the hooks step |
| **Q5** | Missing validator coverage for a `check: test` criterion | **Hard error**: the pipeline can't start |
| **Q6** | Requirement changes version | **Moves and keeps its ID** |

## 8. Additions from the skill draft (2026-12-05)

| Change | Why |
|---|---|
| Agent `role: build \| tests` and validator `tests` globs | Tests are written and reviewed before builders run; builders can't edit them |
| `forge.yaml → models` | Runs record the real model ID behind each alias |
| Run `worktrees`, per-agent `commits.end`, `prompts/`, `results/` | Each agent works on its own branch; every prompt that ran is kept for replay |
| Flag event `carried` | A criterion still failing in a later run keeps its flag ID, so its history stays in one place |
| Validators feed exactly one agent | Integration validators across several agents need a merge step; deferred |


## 9. Additions from board feedback (2026-12-05)

| Change | Why |
|---|---|
| `discussions/*.jsonl` + `forge.py discuss` | Debate a requirement or decision with Claude and keep the history next to it |
| Version `budget.max_tokens` | See token use per run and accumulated per version against a ceiling |
| Board: instant replies only through a logged-in `claude` CLI (`forge.yaml → discuss.cli`, or `FORGE_CLAUDE_CLI`) | Otherwise Claude answers in the user's session, which also has the code and conversation context |

## 10. Additions: groups, model hints, hazards (2026-12-05)

| Change | Why |
|---|---|
| Requirement `group` | Organize and assign related requirements together |
| Requirement `model_hint` + pre-flight warning | The model the work needs is judged while the requirement is fresh; the pipeline is checked against it |
| `forge.py hazards` + requirement `hazards[]` | Find agents that would collide on the same files *before* the pipeline exists; Claude suggests fixes, you resolve |
| Pre-flight: overlapping requirements on different agents (warning), open critical hazards (error) | Carries the hazard analysis into stage 2 |
| Stable criterion IDs on edit | Validators and flags reference criteria by ID |

## 11. Additions: test writers, checkers, locked tests (2026-12-06)

| Change | Why |
|---|---|
| Board block types: **Test writer** (agent `role: tests`), **Builder**, **Checker** (validator) wired test writer → checker → builder | Whoever writes the goal posts never builds, and whoever builds never touches them |
| `tests_by` on checkers, `forge.py tests lock` + `tests.lock.json` | Tests are hashed and copied into each builder's worktree before it starts |
| Every checker result first verifies the hashes (`tests_tampered`, flag `locked-tests`) | A builder that edits, deletes or adds a test file gets a void result and a flag, never a pass |
| Flag severity `dispute` + `forge.py tests uphold \| reopen` (board: Flags) | A checker can't move the goal posts either: it asks, and only the user changes the tests, with a reason the writer receives |
| `instructions` on every block | Extra instructions for one agent or checker (limits, things to flag), word for word in its prompt |
| Requirements editable in any status until their version is frozen; review answers matched by note text | Editing was limited to some statuses; answers typed in other notes were lost when one was saved |
| Answers on an approved requirement can't be cleared | An approved requirement always has every note answered and every critical hazard resolved; unapprove it first |

## 12. Additions: taking things back (2026-12-06)

| Change | Why |
|---|---|
| Board **Undo** (header button, `u`, Ctrl+Z, and the toast after each action) | Every board change can be taken back right after. The board keeps a copy of the files an action changed and restores it only while those files are exactly as the action left them, so it never overwrites what Claude or a run wrote. The list lives in memory (last 50); a board restart clears it |
| Undo respects the locks | It won't bring back a requirement change while that version is frozen ("Unfreeze it first"), a version state a run has already used, or a pipeline a run has used |
| **Change my choice** on a decided decision (`history[]` keeps the old choice) | Decisions are never final; the reason you gave before stays readable |
| **Delete** for decisions and requirements → `.forge/trash/` | For mistakes. Refused when the item is part of a frozen or later version's record, or something uses it (a pipeline, another requirement, a flag); `next-id` skips trashed IDs |
| **Unfreeze** a frozen version until its first run | Freezing is a step you can take back until something has been built against it |
| **Change** a resolved hazard; **Withdraw** your last discussion message (or conclusion) until Claude answers it | The remaining one-way steps before a run |
| Not undoable on purpose | Runs, test rulings during a run, and releasing a version: they are the record of what happened |
| `validator-result … --tokens T`; `validators[].tokens` in `run.yaml` | Checkers cost tokens too: they count toward the run and version budgets, and the pipeline shows each block's cost after a run |
