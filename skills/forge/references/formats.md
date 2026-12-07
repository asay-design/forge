# Output formats

## Status card

Print `forge.py status` as it comes. If actions wait on the user, end with one question about the first of them.

## Options table (a user decision)

```
**DEC-004 · How should the app store the last city?**
Context: one line on why this needs deciding.

| | Option | Pros | Cons |
|---|---|---|---|
| A | localStorage | No setup · works offline | Lost if user clears data |
| B | Cookie | Sent to the server too | Size limit · privacy banner |
```

- 2–4 options; pros and cons 1–3 items each, a few words, joined with ` · `.
- Record the user's choice with `forge.py decide DEC-004 A --why "their words"`.

## A draft, for the user to review

```
**IT-003 · Hover highlight** (design, waiting for you)

REQ-005 · Hover shows the country
- REQ-005.a border lights up on hover · test
- REQ-005.b it goes away on leave, also moving fast · test

How it will work: one or two sentences, then the files (+ new, ~ changed).
Decisions: DEC-007 (yours, open) · DEC-008 implementation: <choice>, <reason>
Pipeline `feature`: AG-1 tests (sonnet·medium) → AG-2 build (sonnet·medium) → CHK-1 tests (script)
Estimated: ~100k tokens
```

Pitch the detail to the user's depth: basic users get the requirement, the design summary and their decisions; experts get files, tests and the pipeline too.

## Build progress

Read `forge.py run show IT-…`; summarise as one line per agent: state, loop, last activity, tokens. Never restate raw events.
