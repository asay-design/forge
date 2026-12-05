# Stage 2 · Pipeline

Goal: the user designs the graph of agents and validators that will build the version. Claude makes the costs and risks of each choice visible; the user places the blocks.

## 2.1 Tests come first

Validators can only check what tests exist for. Before builders run, the tests for every `check: test` criterion must exist and be reviewed by the user — they are the executable form of the acceptance criteria, so they're part of the design, not an implementation detail.

Offer the user these options (as a decision):

| | Option | Pros | Cons |
|---|---|---|---|
| A | A test-author agent writes them, the user reviews | Fast · consistent | User has to read test code |
| B | The user writes them | Full understanding | Slow if new to testing |
| C | Claude writes them with the user, one criterion at a time | Teaches testing | More turns |

A test-author is an agent block with `role: tests`. It owns only the test globs. Builders (`role: build`) never own test files, so they can't make a test pass by changing it.

## 2.2 Agents

Help the user split requirements across agents. Things to make visible (as facts, not as a recommendation):

- **Overlap:** requirements whose `touches` overlap are cheaper in one agent; separate agents will need a merge.
- **Independence:** agents with no shared files can run in parallel.
- **Model and effort:** show the guide below; the user picks. Defaults come from `forge.yaml`.

| Work | Typical model · effort |
|---|---|
| Mechanical (config, storage glue, renames) | haiku · low |
| Normal feature code | sonnet · medium |
| Tricky logic, unfamiliar APIs, concurrency | sonnet · high or opus · medium |
| Architecture-heavy, many files | opus · high |
| Running tests and reading results (validators) | haiku · low |

Higher effort and bigger models cost more tokens per loop and usually need fewer loops. Say that; let the user weigh it.

Ask about `directives` — anything the user wants every line of that agent's code to respect (style, comments, libraries to avoid).

## 2.3 Validators

One or more per agent. Each lists the criteria it `checks`, the `command` that runs the tests, the `tests` globs it relies on, and which agents it `feeds`. `kind: review` validators have no command: a model reads the diff against the criteria (use for `check: review`).

## 2.4 Write and check

Write `pipelines/PIPE-Vnn.yaml` (see `ledger-schema.md`), then run `forge.py check PIPE-Vnn` and show the pipeline summary (`formats.md`) with the pre-flight result. Errors block the run; warnings need the user's acknowledgement.

If the pipeline was already used by a run, don't edit it: copy it to the next revision (`PIPE-V01-2`) and edit that, so old runs still point at what they ran.

## Gate → stage 3

- `forge.py check PIPE` passes with 0 errors.
- Tests exist for every `check: test` criterion and the user has reviewed them.
- The user says to start.
