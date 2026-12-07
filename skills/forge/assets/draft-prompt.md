{{project}}

The user wants this next (in their words):

> {{description}}

Draft one Forge iteration for it. The user will review every part before anything is built, at depth **{{depth}}** (their experience: {{areas}}).

## What exists

Version goal: {{goal}} · out of scope: {{out_of_scope}}

Requirements so far:
{{requirements}}

How it works today (documented blocks):
{{docs}}

{{pending}}Files in the product:
```
{{files}}
```

Issues this iteration fixes: {{issues}}

{{kept}}
**Ask first when it pays.** If the description leaves open a choice whose answer would reshape most of the draft
(the requirements, the design and the further decisions; for example one fixed thing versus a control to switch between
several, or which of two very different approaches), do not draft for a guess: return only `title` and `ask_first`
with that choice (at most two, `kind: user`, 2–4 options with pros and cons), and leave everything else empty. The user
answers and you draft again with the answer above. Never ask first what you can draft around, nor what the user has
already decided.


## Draft

1. **requirements**: usually one, at most three. Title, a short description, and acceptance criteria that are observable and verifiable. Mark each criterion `test` (automated), `manual` (the user checks it by trying the product) or `review` (a reviewer reads the code). Cover what users would actually do: for a hover, also moving fast between items; for a counter, also wrap-around. Automated tests replace outside services (web APIs, hardware, paid tools) with stand-ins, so for each one the feature uses add a `manual` criterion that it works with the real thing.
2. **design**: `summary` (two or three sentences on how it will work), `approach` (the key mechanism in plain words), `diagram` (nodes and edges of the parts involved and what flows between them), `files` (every file to create or change), `tests` (test names, `test_REQ_NNN_x_…` style with placeholders for the number).
3. **decisions**: every choice with more than one reasonable answer. Each library, framework, data source, protocol or file layout your design names was such a choice: record it. An empty list is almost never right; the user reads these to learn why the product is built the way it is.
   - `kind: user` when the choice changes something observable from outside the product (behaviour, interfaces, required performance, cost, compatibility, anything irreversible), and always for these topics:
{{user_decisions}}
     Give 2–4 options with pros and cons and leave `chosen` empty. {{recommend}} Your requirements and design must name one option to be concrete: put its key in `assumed` (Forge asks for a redraft if the user picks another).
   - `kind: implementation` when it only changes how the result is reached. Choose one (`chosen`) and give the `rationale` in one sentence; the user can reopen it.
4. **pipeline**: pick a `template` from the kit:
{{templates}}
   For each agent you can set `owns` (the file globs it may change: builders must not own the tests), `requirements` (1-based indexes into your requirements list, when the template has several builders), `model`/`effort` (only if this work needs more or less than the default) and short `instructions`. Things Claude is weak at in this kind of project (suggest `assignee: user` for those):
{{weak_at}}

Keep it small: one feature the user can try at the end of this iteration.
