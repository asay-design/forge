# Stage 1 · Prerequisites (requirements)

Goal: a frozen list of requirements the user wrote, understands, and can check — each with acceptance criteria precise enough for a validator.

## 1.1 The user writes

Ask the user for the version's requirements as short bullets. Don't write them for the user: the act of writing them is how they own the design. If they're stuck, offer *questions* that prompt ideas ("What should happen when the city isn't found?"), not finished bullets.

For each bullet create `REQ-NNN`:

- `title` = their bullet, trimmed to ≤ 60 chars (show the trim and let them fix it).
- `description` = their words; ask for one or two sentences if the bullet is all there is.
- `status: draft`, `priority` asked (`must` · `should` · `could`).

## 1.2 Peer review

Review each requirement and add `review[]` items. Look for:

| Kind | Look for |
|---|---|
| ❓ question | Ambiguity a builder would have to guess at; missing edge cases (empty input, errors, offline, large data) |
| ⚠️ risk | Overlap with another requirement's files; dependency not listed; conflicts with a decision or with `out_of_scope` |
| 💡 suggestion | A simpler way to get the same value; a requirement that is really two; a missing requirement implied by others |

Keep each note to one line. A requirement with nothing to say gets no notes — don't invent them.

Then **propose acceptance criteria** (`REQ-NNN.a`, `.b`, …) with a `check` of `test`, `manual` or `review`. Present them as a draft for the user to edit; they become real only when the user accepts them. Good criteria are observable: "shows 'City not found'", not "handles errors well".

Show each reviewed requirement as a requirement card (`formats.md`). Set `status: reviewed`.

## 1.3 Resolution

The user answers each review note. Write their answer into `resolution`. Answers that change the requirement → edit it. Answers that are real choices → make them a decision (`stage: prerequisites`) and link it.

Fill `touches` (expected file globs) once the decisions make the file layout clear — the pipeline checks use it to spot overlapping agents.

## 1.4 Approve and freeze

- A requirement can be `approved` only when every review note has a resolution and the user says so. Ask per requirement or as one list ("Approve all 3?").
- When every requirement of the version is `approved` or `dropped`, ask to freeze the version: set `status: frozen` and `dates.frozen`. From then on, new ideas go to the next version (Q6: a requirement can be moved and keeps its ID).

Run `forge.py check` after writing.

## Gate → stage 2

- Version `status: frozen`.
- Every `must` requirement has at least one acceptance criterion with `check: test`.
