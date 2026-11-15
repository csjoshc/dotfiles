# Grilling: shared question-round rules

Used by planning skills (challenge) that interview the user to reach a shared understanding.
This is a reference file, not a skill.
Each skill keeps its own ledger, gates and question content; this file sets how a round is built and asked.

Adapted from Matt Pocock's `grilling` skill (MIT).

## The design tree

Map the plan as a design tree: every decision branches into the decisions that hang off it.
The **frontier** is every open decision whose prerequisites are already settled.
Those are the questions you can ask now without guessing at answers you haven't heard yet.

The tree is fog of war: you only see the nodes next to what is settled.
An answer can reveal new questions, make planned ones moot, or merge two into one.
So there is no fixed number of questions per round and no fixed number of rounds.
Do not ask a question just because it might matter; ask it when its prerequisites are settled and it still matters.
A question whose answer depends on another question still open belongs to a later round, even if you can guess the branch.

## Rounds

1. Compute the frontier.
2. Ask the whole frontier in one round, highest impact first.
   A round is as small as the frontier: one question is fine, and an empty frontier ends the interview.
   If the frontier is larger than the question tool's cap, ask the highest-impact ones and carry the rest.
3. Ask through the harness's structured question tool (Claude Code: `AskUserQuestion`; other harnesses: their equivalent).
   Fall back to numbered plain text only when the harness has none.
4. Put your recommended answer first, label it "(Recommended)", and make it the one a plain accept picks.
5. Wait for the answers, then recompute the frontier before asking anything else.
   Settled decisions push it outward and unblock what depended on them.

When a decision is genuinely open (no clearly better option), still recommend one, and give each option its trade-off in the option description.

### Structured prompt shape

- One tool call per round; one entry per frontier question, each with a short `header` (a chip of at most 12 characters), a full question that stands alone, and 2-4 options.
  Do not add an "Other" option: the tool provides it.
- Option label: 1-5 words.
  Option description: what it means, the trade-off, and the cost if wrong.
- Use multi-select only when the options are not mutually exclusive.
- Use previews only to compare concrete artifacts (layouts, snippets, configs).
- Never bundle an irreversible step (merge, push, delete) with another choice in one question.
- The user can type a different answer under "Other"; treat it as the answer, not as a failed prompt.
- State each load-bearing recommendation's reasoning in the option description, not in text above the prompt, so the user does not scroll.

## Facts are your job, decisions are the user's

When a frontier question needs a fact from the environment (code, config, docs, tools, runtime), look it up yourself.
Ask the user only for what you can't look up.
A lookup can run in a subagent when that pays off (see `~/dotfiles/skills/shared/SUBAGENTS.md`); inline is fine otherwise.

A pending lookup is an unsettled prerequisite.
Only the questions downstream of it wait; ask the rest of the frontier now.

Decisions belong to the user: put each one to them and wait for the answer.

## Done

The interview is done when the frontier is empty: every branch visited, nothing silently assumed.
If the user defers a decision, record the assumption you'll use and move on (the calling skill says where).
Act on the result only after the user confirms you've reached a shared understanding, or the calling skill's gate passes.
