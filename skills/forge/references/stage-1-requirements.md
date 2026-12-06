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

Fill `touches` (expected file globs) once the decisions make the file layout clear — the hazard map and the pipeline checks depend on it.

While reviewing, also offer two optional fields (the user confirms each):

- **`group`** — a short label ("Search", "Settings") so related requirements sit together on the board and can be dragged onto one agent. Reuse existing group names.
- **`model_hint: {model, effort?, reason}`** — the model you'd expect the work to need, with a one-line reason the user can judge ("date maths across time zones" → opus; "rename a field" → haiku). It is advice: pre-flight warns when the agent the requirement lands on uses another model. Use the guide in `stage-2-pipeline.md`.

## 1.3b Hazards

"Forge: analyze hazards V-NN" from the board, or open overlaps on the status card (`HAZARD` line), means:

1. Run `forge.py hazards V-NN`. It lists what the script found mechanically: requirements whose `touches` overlap (**critical** when nothing orders them, **warning** when `depends_on` does), broken or circular `depends_on`, requirements without `touches`, and clusters that share files.
2. Analyze each one as a peer. Read the code when it helps: shared hub files (`package.json`, routers, API clients, global styles) collide more than leaf files; two changes to the same file can still be independent (different functions), and two different files can still conflict (a shared type).
3. Record your verdict on one of the requirements (normally the later one), naming the other in `with`:

   ```yaml
   hazards:
     - level: critical          # critical: parallel agents would break each other · warning: worth a look
       with: [REQ-004]
       files: ["src/api/client.*"]
       summary: Both change how the client requests temperatures   # ≤ 100 chars, plain words
       fix: "Same agent for both, or depends_on: [REQ-004]"       # 1–2 concrete options, never applied by you
       source: claude
   ```

   You may downgrade a detected overlap to `warning` (explain why in `summary`) or add hazards the script can't see. Don't record anything for pairs that are genuinely fine. Instead, tell the user why.
4. Show the result as a table (level · requirements · files · fix). The user resolves each hazard on the board or in chat. Write their words into `resolution`. If they pick a fix that changes a requirement (`depends_on`, `touches`, a merge of two requirements), make that edit **only after they confirm it**.

An open **critical** hazard blocks approving the requirement it is recorded on, and freezing the version. Warnings never block.

## 1.4 Approve and freeze

- A requirement can be `approved` only when every review note has a resolution and the user says so. Ask per requirement or as one list ("Approve all 3?").
- When every requirement of the version is `approved` or `dropped`, ask to freeze the version: set `status: frozen` and `dates.frozen`. From then on, new ideas go to the next version (Q6: a requirement can be moved and keeps its ID).
- Until the first run starts, the user can unfreeze it (board: Requirements → Unfreeze, or ask you: set `status: planning`, remove `dates.frozen`). After a run, changes go to the next version.

Run `forge.py check` after writing.

## Gate → stage 2

- Version `status: frozen`.
- No open critical hazards (`forge.py hazards` shows 0).
- Every `must` requirement has at least one acceptance criterion with `check: test`.
