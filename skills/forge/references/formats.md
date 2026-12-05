# Output formats

Use these layouts so every Forge conversation looks the same and is quick to scan.

## Options table (any decision)

```
**DEC-004 · How should the app store the last city?**
Context: one line on why this needs deciding.

| | Option | Pros | Cons | Effort |
|---|---|---|---|---|
| A | localStorage | No setup · works offline | Lost if user clears data | S |
| B | Cookie | Sent to server if we add one | Size limit · privacy banner | S |
| C | IndexedDB | Room to grow (forecast cache) | More code to understand | M |
```

- 2–4 options. If there's really only one sensible path, say so and ask for a yes/no instead.
- Pros and cons: 1–3 items each, a few words each, joined with ` · `.
- Then ask the user to choose. Save as `DEC-NNN` with `status: open` before asking.

## Requirement card (review)

```
**REQ-002 · Clear error messages** — must · reviewed
> Unknown cities, network failures and rate limits each show a specific message.

| Criterion | Check |
|---|---|
| REQ-002.a Unknown city shows "City not found" | test |
| REQ-002.b Network failure shows a retry button | test |

| Review | Note | Resolution |
|---|---|---|
| ❓ question | Retry automatically or only on click? | *waiting for you* |
| ⚠️ risk | Shares `src/api/client` with REQ-001 | Same agent builds both |
```

## Pipeline summary

```
**PIPE-V01** · 2 agents · 2 validators · budget 3 loops

| Block | Model · effort | Covers | Feeds / fed by |
|---|---|---|---|
| AG-1 Search & errors | sonnet · medium | REQ-001, REQ-002 | ← VAL-1 |
| AG-2 Persistence | haiku · low | REQ-003 | ← VAL-2 |
| VAL-1 Search & error tests | haiku · low | 5 criteria | → AG-1 |

Pre-flight: 🟢 4 passed · 🟡 1 warning · 🔴 0 errors
```

## Run report

```
**RUN-0001** · 🔴 budget · 15m 51s · 208k tokens

| Block | Loops | Result |
|---|---|---|
| AG-1 | 3/3 | 🔴 1 flag open |
| AG-2 | 1/3 | 🟢 |

| Open flag | Criterion | Why |
|---|---|---|
| FLAG-0002 | REQ-002.c | HTTP 429 treated as a generic error |
```

Then the options for what to do next (see stage 3).

## Status card

`forge.py status` prints it; paste it as-is at the end of the turn.

## Icons

⚪ idle · 🔵 active · 🟢 pass · 🟡 warn · 🔴 fail — the same five states the board uses. Don't introduce others.
