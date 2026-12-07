# Answering why

Answer from the record, not from the shape of the code.
Use for "why does X work this way", "why did we pick Y", a data-backed threshold, or a regression whose cause is a past decision.

## 1. Find the record

Read the sources the topic touches:

- The repo's decision records: `docs/decisions.md` is the index and `docs/decisions/` holds one file per topic (a repo may keep only one of the two).
- `git log --follow -p -- <path>` finds the commit that introduced the code, and `git log -S'<symbol>'` the one that introduced a behaviour.
- `gh pr list --search '<topic>' --state all`, then `gh pr view <number> --comments`, holds the discussion a commit message dropped.
- The repo's facts and parity docs (here `BOM.md`, `PARITY.md`) and the area's own doc carry constraints that shaped the choice.

Done when every source is either read or ruled out, and the answer says which one carried the reason.

## 2. Separate the record from your reading

- Quote what the authors wrote, with a link: commit SHA, PR number, or `file:line`.
- Mark your own inference as inference.
- When the trail is silent, say so and name the closest evidence; a plausible motive with no source is a guess.

Done when every sentence is either cited or labelled inference.

## 3. Answer

- Lead with the decision in one sentence, then the constraint that forced it, then what it costs today.
- Name the rejected alternative and why, when the record gives one.
- Close with what the record does not answer, including a later commit that contradicts the recorded reason. That drift is a finding, not a footnote.

Done when the reader knows what was decided, by whom, on what evidence, and where the trail stops.

## Guards

- For runtime behaviour, read the code: this answers a choice, not a mechanism.
- A recorded reason outranks a reason you derived from the code, even when the code suggests a better one.
- Report drift as drift. Do not silently update the record or the code in the same run.
