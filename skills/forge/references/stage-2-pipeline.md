# Stage 2 · Pipeline

Goal: the user designs the graph of agents and validators that will build the version. Claude makes the costs and risks of each choice visible; the user places the blocks.

## 2.1 Tests come first: three kinds of block

| Block | Does | Can't |
|---|---|---|
| **Test writer** (agent, `role: tests`) | Turns the criteria into tests **before anything is built**, from the criteria alone | Build, or see any implementation |
| **Builder** (agent, `role: build`) | Writes the code | Change, delete or add test files |
| **Checker** (validator) | Runs the locked tests on one builder's work, reports per criterion | Change anything; if a test doesn't match its criterion it **disputes** it, and the user rules |

Wire them test writer → checker (`tests_by`) and checker → builder (`feeds`). A test writer writes tests for exactly the criteria its checkers check.

Why: whoever sets the goal posts never builds, and nobody but the user can move them. When the writer finishes, Forge locks the tests (hashes + a copy in each builder's worktree). Every checker result first compares the hashes; a changed test voids the result and sends the builder back with a flag.

Before builders run, the tests for every `check: test` criterion must exist and be reviewed by the user — they are the executable form of the acceptance criteria. Offer the user these options (as a decision):

| | Option | Pros | Cons |
|---|---|---|---|
| A | A test writer block writes them, the user reviews before they lock (`tests_review: user`, default) | Fast · consistent · protected by the lock | User has to read test code |
| B | The user writes them; checkers list them in `tests` | Full understanding | Slow if new to testing; no lock history |
| C | Claude writes them with the user, one criterion at a time | Teaches testing | More turns |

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

Ask about **extra instructions** (`instructions`) — anything the user wants that block to respect: style, comments, libraries to avoid, limits ("use no more than 3 API calls when testing this; raise a flag if not done by then"). They go word for word into that block's prompt. A checker reports a problem that belongs to no criterion as a flag on its own ID (`VAL-N`).

## 2.3 Checkers (validators)

One or more per builder. Each lists the criteria it `checks`, the `command` that runs the tests, the test writer it takes tests from (`tests_by`) or the existing test files it relies on (`tests`), and the builder it `feeds`. `kind: review` checkers have no command and no tests: a model reads the diff against the criteria (use for `check: review`).

## 2.4 Write and check

Write `pipelines/PIPE-Vnn.yaml` (see `ledger-schema.md`), then run `forge.py check PIPE-Vnn` and show the pipeline summary (`formats.md`) with the pre-flight result. Errors block the run; warnings need the user's acknowledgement.

If the pipeline was already used by a run, don't edit it: copy it to the next revision (`PIPE-V01-2`) and edit that, so old runs still point at what they ran.

## Gate → stage 3

- `forge.py check PIPE` passes with 0 errors.
- Tests exist for every `check: test` criterion and the user has reviewed them.
- The user says to start.
