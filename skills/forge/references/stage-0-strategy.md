# Stage 0 · Strategy

Goal: know who you're working with, and turn the big open choices into recorded decisions before anyone writes a requirement.

## 0.1 Interview (once per user, refreshed per project)

Check `~/.forge/profile.yaml`. If it exists, show a one-line summary and ask only about areas this project touches that the profile doesn't cover. If it doesn't exist, run the interview.

Keep it short — 3 to 6 questions, one at a time or batched with AskUserQuestion:

1. What are you building, in one sentence? (This becomes the first version's `goal` draft.)
2. For each technical area the project will need (pick from the idea, e.g. frontend, mobile, APIs, databases, deployment, testing): `none` · `basic` · `working` · `expert`?
3. How much detail do you want in proposals: `guided` (explain as we go) · `standard` · `terse`?
4. Anything you specifically want to learn on this project? → `explain`
5. Anything you never want explained? → `skip`

Write the global profile; put project-only differences in `.forge/profile.yaml`. Show the result as a small table and let the user correct it.

**Why:** the profile sets the depth of every later explanation and the complexity of options you offer. A `none` in mobile means you don't offer a native app as option A without saying what it costs to learn.

## 0.2 Shape the first version

Draft `V-01` with the user:

- `name` (≤ 40) and `goal` (≤ 120) — the goal is the test for "is this in scope?" for the rest of the version.
- `out_of_scope` — ask explicitly: "What are you *not* building in V-01?" Users rarely volunteer this, and it's what stops scope creep later.

## 0.3 Strategic decisions

List the choices that shape everything else (platform, language/framework, data source, hosting, storage). For each:

1. Ask whether the user already has a preference. If yes and it's reasonable, record it as a decision with that option chosen and the user's reason — no table needed.
2. Otherwise build an options table (`formats.md`), pitched to the profile. Include the option the user is least familiar with only if you explain its learning cost in its cons.
3. Save as `DEC-NNN` (`stage: strategy`, `status: open`), then ask.
4. When the user answers, set `chosen`, `rationale` (their words), `status: decided`, and add the ID to the version's `decisions`.

Don't batch more than ~3 decisions in one turn; each one deserves a moment of thought.

## Gate → stage 1

- Profile exists.
- `V-01` has `name`, `goal`, `out_of_scope`.
- No strategy decision is left `open` (or the user has said to leave it for later).

Say the gate is closed, show the status card, and ask whether to move to requirements.
