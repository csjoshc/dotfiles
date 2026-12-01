# Prompt Templates

Fill slots from detected state. Used when starting challenge or spec,
or when a halt needs a follow-up prompt. BUILD briefs live in
execution-templates.md.

## Contents

- challenge-start
- spec-direct
- challenge-resume
- spec-next
- pr-create
- handoff

### challenge-start (fresh; risky, contested or large)

```
Invoke challenge for this feature:

**Feature:** <feature description>
**Working directory:** <pwd>
**Artifact dir:** .agent-local/plan/

Let challenge pick its mode (quick check by default). If it escalates to Plan, write
ledger.md, PRD.md and task-sequence.md into .agent-local/plan/ and stop at the
checkpoint. Do not emit fleshed ticket bodies.
```

### spec-direct (fresh; a defined feature, Lite)

```
Invoke spec for this defined feature (no challenge PRD):

**Feature:** <feature description>
**Working directory:** <pwd>

Write one ticket per independently testable slice to .agent-local/tickets/NNN-slug.md.
Each ticket follows ~/dotfiles/skills/shared/TICKET_CONTRACT.md with Stage: NEW.
Do not write .agent-local/plan/.
```

### challenge-resume

```
Resume challenge. Treat these as approved inputs; do not re-derive them:

- <existing .agent-local/plan/ files with absolute paths>

Continue from <detected phase>.
```

### spec-next (dag-done)

```
Invoke spec.

**Inputs:**
- <the DAG's folder>/PRD.md
- <the DAG's path>
- <the DAG's folder>/ledger.md (if present)

For every stub in the DAG, write one .agent-local/tickets/NNN-slug.md following
~/dotfiles/skills/shared/TICKET_CONTRACT.md. Stage: NEW. One coherent behavior per ticket,
including its implementation files, tests, and required consumer updates.
```

### pr-create

```
Invoke pr-create in <the DAG's Feature-Worktree>, through <PR | merge-ready>.
End your final message with the PR URL.
```

### handoff

Write `.agent-local/handoff/<slug>.md` via the handoff skill. Reply with its absolute
path and 2-4 sentences. Do not paste the file.
