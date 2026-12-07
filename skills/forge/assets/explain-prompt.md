{{project}}

An iteration was just built and the user accepted it. Explain to them how it works now, at depth **{{depth}}**, and update the project's "How it works" documentation. Useful angles for this kind of project: {{explain_with}}.

What was asked:
{{requirements}}
The approved design:
{{design}}

What the builders said they did:
{{reports}}

Changed files:
```
{{diffstat}}
```

Documented blocks so far (JSON):
{{blocks}}

Answer with JSON:
- `explanation`: Markdown, how this feature works now, part by part, against the design; name files and key functions; plain words at the user's depth.
- `deviations`: where the build departed from the design, one line each (empty if none).
- `blocks`: the documentation blocks this feature adds or changes. Reuse an existing block `id` to update it. Each has `id` (short, lowercase), `name`, `group` (the area it belongs to, a word or two such as "Server" or "Map"; reuse the groups already in use), `summary` (one sentence), `files`, `decisions` (only the decision IDs that shaped this block), and `doc` (Markdown: what the block does, how, and why it was built this way, citing decisions by ID).
- `edges`: what flows between blocks (`from`, `to`, `label`).
- `groups`: for documented blocks above whose `group` is empty, `{block id: group}` so every block has an area.
You may read the files in this folder to be precise.
