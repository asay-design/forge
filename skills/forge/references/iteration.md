# The iteration

One feature, five steps. Each step leaves something in the ledger; nothing moves on without the user.

## 1 · Specification

- The user describes the feature (`forge.py it new "…"`, or *Next feature* on the board). Keep their words: they go into `description`.
- A problem they found becomes an issue (`ISS-…`); its fix is an iteration with `--fix ISS-…`.

## 2 · Design

- `forge.py it draft IT-…` makes one headless call (model `defaults.draft`) with a context pack Forge builds itself: kit, profile depth, version goal, requirements so far, the *How it works* digest, the product's file list, the issues it fixes. The answer is validated against a schema and written into the ledger:
  - requirement(s) with criteria marked `test`, `manual` or `review`;
  - the design: summary, approach, a diagram (nodes and edges), files, planned test names;
  - decisions: `user` ones open, `implementation` ones decided with a reason;
  - the pipeline, from one of the kit's templates (`pipelines/PIPE-IT-NNN.yaml`).
- The draft may **ask first** instead (`ask_first`): when one open choice would reshape the whole draft (one fixed thing or a switcher between several), it returns only that question (at most two, marked `pivotal`). The iteration stays at spec; answering it on the board starts the draft, from the CLI run `it draft` again. Each open user decision records the option the draft `assumed`; another answer flags the iteration for a redraft, and a redraft never asks an answered question again.
- In a chat session you may help the user read the draft. If they want changes, edit through the board or adjust the YAML, then run `forge.py check PIPE-IT-NNN`. To redraft, run `it draft` again.
- The user decides open decisions (`forge.py decide DEC-… KEY --why "their words"`). Only record what they said.
- `forge.py it approve IT-…` (or *Approve and build*): requirements become approved, the step becomes build.

## 3 · Build (the runner)

`forge.py run exec IT-…` (the board starts it in the background). The runner:

- walks the pipeline: an agent starts when the agents in its `after` are done; independent agents run in parallel;
- gives each agent its own worktree (outside the product folder), branched from its predecessors' work;
- launches `claude -p` with the block's model and effort, a prompt from `assets/`, and a PreToolUse hook (`forge.py guard`) that refuses writes outside `owns` (and builders' writes to the test writer's files). It also diffs afterwards and undoes anything that slipped through;
- records live activity (`agent_activity`) and split token usage, and stops an agent loop whose cost passes `runner.usd_block_cap` (dollars at API prices);
- runs the checks that judge each builder: `script` checks run the kit's commands (no tokens) and map `test_REQ_NNN_x_…` names to criteria; `review` checks ask a small model;
- loops a builder with only what failed, resuming its session;
- turns every new tool warning into an open `warning` decision (accept with a reason, or fix);
- pauses (`waiting_on_user`) when an agent asks a question or the next block would cross the iteration or version budget;
- at the end merges all branches into `forge/RUN-NNNN/integration` and moves the iteration to validation.

Resume after an answer, a budget change or a crash: `forge.py run exec --resume IT-…`.

- Each run keeps `pipeline.snapshot.yaml`, the pipeline exactly as it ran. The Pipeline view has a run picker; an older run is shown with its own snapshot, events, reports, prompts and cost, and says when the iteration's pipeline changed after it.

## 4 · Validation

- The user tries the build (the integration worktree path is on the board; the kit's `validation_media` says how).
- `--ok` merges the integration branch into their current branch (which must be clean) with the iteration's title as the message, then deletes the run's branches and worktrees.
- `--issue "…"` records `ISS-…`; a fix iteration follows.
- A fix is not proven by passing tests: the tests often replace the very service that failed. When accepting a fix,
  `--gone ISS-…` says the user saw the problem gone in the running build. Without it the issue becomes `unconfirmed`
  and waits on Status for "It is gone" (`forge.py issue confirm`) or "Still happens" (`forge.py issue reopen --text`).
  A reopened issue keeps its `attempts`, and the next fix's draft is told what was tried.
- Builders list in `needs` what the real thing depends on (an API key, an account). The validation dialog shows it;
  values for environment variables are kept in `~/.forge/env/<project>.json` (outside both repositories, mode 600)
  and passed only to Try it, never to the tests.

### Where the build lives until it is accepted

A build stays in its run's integration branch (`forge/RUN-NNNN/integration`, worktree under
`~/.forge/worktrees/`) until the user accepts it; the project folder only has accepted work. So:

- **Try it** (board, Validation) starts that build from its own folder with the kit's `try` command
  (web: the `serve` setting with `{port}`, else `serve.py PORT`, else a static server) on a free port.
  Never send the user to the project folder to try a build.
- **Builds stack.** One build at a time per version; a new build starts on top of the newest build still
  waiting for validation (`run.yaml → stacked_on`), so what the user tries contains everything before it.
  Accept in order: accepting a stacked build whose base is not accepted yet is refused. A build that
  conflicts with work accepted after it was built goes back with `it rebuild` (board: Rebuild on top).
- **Drafts and the chat read the newest build** (`ledger.code_root()`) and are told which iterations are
  built but not accepted, so they never conclude that pending work is missing.
- **What the tests cannot prove** is shown at validation: the criteria marked `manual`, and the outside
  services the build uses (reported by the test writer as `simulated`, plus every outside address in the
  files the run changed). The user ticks the manual criteria they checked; they are kept in the verdict.

## 5 · Technical review

`forge.py it review IT-…` (the board starts it after accepting): one call (model `defaults.review`) with the design, the builders' own explanations (they write them while their context is cached) and the diff summary. It writes the iteration's `explanation` and `deviations`, and updates `docs/index.yaml` and `docs/<block>.md`. The user asks anything in the chat.

## The chat

One chat per project. Every *Ask* button on the board opens it with that element as context (`ref`). Each question is one headless call (model `defaults.chat`) with a context pack; follow-ups resume the session. Closing keeps only the summary as `NC-NNN`, linked to what it was about.
