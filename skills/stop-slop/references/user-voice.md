# User voice

How the user writes, and wants to write, when the prose is theirs.
The habits were measured on the user's hand-typed notes, reports and essays; the typos in them are not part of the voice.
A writing sample that the user supplies outranks this file.
Take a sample only from text that the user typed. A large pasted block or a page that a tool converted does not count.

## For every reader

- Start with the subject or the action. No warm-up line and no closing line.
- State the main point first and its limit second. A sentence rarely opens with `While` or `Although`.
- Give the reason with `since`, `so` or `because`.
- Plain verbs lead: use, add, handle, focus on. `very`, `really` and `simply` stay out.
- `we` for what the system or the team does, `I` for a personal choice or doubt.
- One name for one thing, from the first use to the last.
- Hedge only real doubt, in plain words: `may`, `usually`, `I think`.
- No emoji, and no bold label on every bullet.

## For the user alone (vault notes, prep notes, scratch documents)

- One idea per line or bullet, about 10 words. Fragments are fine.
- Start a line in lowercase about half the time, and end it without a period.
- Join with a spaced hyphen for a reason or an aside: `cache miss - request goes to origin`. A slash holds alternatives: `request / response`.
- Define a term as `**Term** - what it does`. State a tradeoff as `good for X but bad for Y`.
- Keep `e.g.`, `i.e.`, `etc`, `vs`, arrows and inline arithmetic: `10M users x 2 KB = ~20 GB`. Shorthand stays unexplained.
- A clause with a verb keeps `the` and `a`: `the worker retries each failed job`. Only a verbless fragment drops them: `no shared state`.

## For a technical reader (PR, message, report, design page)

- Open with the decision or the status, then what you need from the reader.
- Full sentences with capitals and periods, most under 20 words. A long document keeps that length, and its sentences do not each open with a connective.
- Keep the terms of the field. Explain an established project name once; an internal label gives way to its meaning.
- A reason gets its own clause. Parentheses hold only a side fact.
- Contractions and `e.g.` are fine. One spaced hyphen at most in a paragraph.

## For a non-technical reader

- Open with what the news means for the reader, or what you need from them.
- Apply the `easy` rules in SKILL.md, and check the file with `--mode easy`.
- Drop a term that the reader does not need, and spell out one that they do.
