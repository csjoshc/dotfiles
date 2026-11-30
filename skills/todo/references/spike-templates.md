# Spike Templates

The subagent brief for a `Type: spike` ticket. `todo.py dispatch` fills it like
the briefs in execution-templates.md and sends the generated text unchanged;
it lives in a companion because the spike agent is the one reader that reaches
it, and every other role's context budget counts that file whole.

## spike-ticket

```
You are answering one ticket's question, in a time box, by reading only.
The ticket file is the source of truth, and it is read only to you.

**Ticket:** <absolute path to .agent-local/tickets/<NNN-slug>.md>
**Feature worktree:** <absolute path at its tip sha; the integrated code is checked out here>
**Note:** <absolute path of <id>-note.md under the plan's reports/; the ticket ends in it>
**Time box:** <the ticket's recorded Time-Box>
**PRD / DAG (if present):** <absolute paths>

1. Read the ticket and its Files - every one a VERIFY path, repo-relative to
   Feature worktree - plus the PRD and DAG named above.
2. Answer the question by reading only: grep, read, and run git for reads
   alone in Feature worktree. Run no build and edit nothing there or anywhere
   else. Throwaway files go to the system's temporary folder, never into a
   worktree. Never edit a ticket or plan file: the orchestrator is their only
   writer.
3. Stop inside the Time box: what it leaves unanswered is part of the answer.
   Write the note to Note: the question, what you found with the paths and
   lines that back it, and what stays open. An empty or missing note is no
   answer: the record of COMPLETE is refused without it.
4. End your final message, at most 8 lines of summary, with exactly one of
   these as its last line:
   RESULT: <id> COMPLETE <one-line answer>
   RESULT: <id> BUILD <one-line reason>
   Use COMPLETE only when the note is written and holds the answer.
   Also write that final message to `<result-file>`.

A spike ends in its note: it is never built, never reviewed, never landed.
```
