---
name: stop-slop
description: "Edits or audits prose to remove formulaic AI patterns while keeping the writer's meaning and voice; its `easy` and `ste` modes make text simple to parse, and `me` writes in the user's own voice. Use when asked to de-slop text, explain technical work in plain language, write easy-to-read or Simplified Technical English prose, or draft prose the user will present as their own."
---

# Stop slop

Edit prose so that it says what the writer means, in the writer's voice, for this reader.
Fix missing substance before surface patterns.

## Modes

| Mode | Use it for | Output |
|---|---|---|
| Edit (default) | Any prose | The smallest set of edits that satisfies the points |
| Detect | An audit without a rewrite | The piece-level diagnosis, then each offending passage quoted with its pattern and a short fix. Separate a material error from a likely improvement and from taste. No replacement draft and no guess about who wrote the text. |
| `easy` | An explanation or report for a reader who is new to the subject, tired or not a native speaker | Edit, plus the `easy` rules |
| `ste` | A procedure, runbook or reference page | Edit, plus the `ste` rules |
| `me` | Prose that the user will present as their own | Edit, plus [user voice](references/user-voice.md) |

Apply `easy`, `ste` or `me` when the user or the calling skill names it. Apply `me` also to prose that the user will present as their own.
Where a mode rule and a point differ, the mode rule wins.

**`easy` rules**

- One idea per sentence, 20 words at most.
- Keep `that`, `which` and `who`.
- At most two nouns in a row.
- Give a thing a verb that a thing can do: `the parser fails`, not `the parser chokes`.
- Use the ordinary word, and spell out shorthand at first use: `time to live (TTL)`.

**`ste` rules**

Follow ASD-STE100: its procedure rules for instructions and its descriptive rules for explanation.
Commands and technical names stay exact.
Keep the ordinary wording where the STE dictionary would give an odd pairing ("every four hours").
Say in your reply, never in the text, that the dictionary was not checked.

## Points

1. **Keep the truth.** Add no fact, name, number, quote or causal claim, and keep each hedge and attribution.
2. **Mark a gap with `[TK: question]`** when only the writer has the fact. Cut the sentence instead when the user wants only the final text.
3. **Fix the largest problem first:** missing substance, wrong register, weak development, then surface patterns. Tell the user when a draft is hollow, and ask up to three questions that would fill it. If the user still wants the rewrite, deliver it and say what editing could not repair.
4. **Make the smallest edit that works.** A pattern is a reason to look, not a ban ([patterns](references/patterns.md)). Voice, humor and doubt stay, and a writing sample sets the voice.
5. **Cut words that carry nothing:** throat-clearing, emphasis, puffery, empty adverbs and chat residue.
6. **Replace formula with the point:** staged openers, false contrasts, forced triads and dramatic fragments.
7. **Say the relation** with `because`, `although` or `so`. If that would invent the link, there was none.
8. **Name the actor and the mechanism.** People act and abstractions do not. A vague claim gives way to the fact or file that the source gives.
9. **Fit the register.** An argument owes a position, an explanation a mechanism, docs correct steps in a repeated structure, and a message the request and the next action. Keep what the medium needs: headings, numbered steps, code, warnings and tables in docs, and the expected politeness in a message. The user's requirements and house style outrank these points.
10. **End on the last new point,** with no recap or closing line.
11. **Keep artifacts self-contained.** A codename or ticket id gives way to its meaning in prose, commit messages and PR text ([naming guidance](../spec/references/artifact-hygiene.md)). A code comment is one or two lines beside its code that give the reason; longer rationale goes in a design document or the commit message.

## Steps

1. **Read the whole text.** Done when you can name the reader, what the reader must know or do, the register and the mode.
2. **Edit by the points,** largest problem first. In Detect mode, report by them and stop.
3. **Check a file with [prose_check.py](scripts/prose_check.py),** two runs at most:
   `python3 ~/dotfiles/skills/stop-slop/scripts/prose_check.py --mode <default|easy|ste> <file>` (`me` checks as `default`, or as `easy` for a non-technical reader; `-` reads stdin).
   A code that ends in `?` is a guess. Fix the real problems, rerun with `--final`, and report what that run still lists. Done when a run prints `clean` or the `--final` run has printed.
4. **Compare with the source once.** Done when every claim, number, name, condition and link is still there and no stronger, no removed pattern is back under other punctuation, and the text still sounds like its writer. Then stop: more passes flatten the prose.
5. **Return the requested form.** Pasted text gets the rewrite, a brief note and the `[TK]` questions. A file gets prose-only edits and a summary. Text for a PR, commit message or document comes alone, and a note on the check goes in your reply.

## References

- [Examples](references/examples.md) show edits before and after.
- [Plain vernacular explainers](references/plain-vernacular-explainers.md): follow it when you explain technical work to a reader outside the codebase.

Safeguards, register and diagnosis order adapted from https://github.com/addyosmani/clarity @ e27ceef (MIT).
The `easy` rules counter the features that https://arxiv.org/abs/2610.29162v1 measures in AI text.
ASD-STE100 is free on request from ASD; this skill copies none of its text or dictionary.

## License

MIT
