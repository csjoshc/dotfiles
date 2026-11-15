# Cursor Files

## Contents

- core-agent-behavior.mdc
- .cursorignore

## core-agent-behavior.mdc

Create **`.cursor/rules/core-agent-behavior.mdc`** with exactly this content:

```markdown
---
description: Points Cursor at AGENTS.md
alwaysApply: true
---

Read and follow `AGENTS.md` in the project root for all project conventions, context exclusions, and operational rules.
```

Style and tone rules belong in `AGENTS.md`, not here; a second copy drifts and pulls agents two ways.
Replace an existing `core-agent-behavior.mdc` that carries its own directives with this pointer, after moving any directive the old template did not ship into `AGENTS.md`.

If `.cursor/rules/` does not exist, create it.

---

## `.cursorignore` — use only the blocks for detected stacks

Cursor reads **`.cursorignore`** at the project root for indexing and `@` context. It is **not** `.gitignore`; duplicate patterns when needed. Most other tools only respect `.gitignore`, which is why `AGENTS.md` embeds the exclusion list directly.

**Always include** the **Universal** block. **Add npm block** if npm/Node detected. **Add Python block** if Python detected.

When merging into an existing `.cursorignore`: keep user lines; append missing patterns; deduplicate exact lines; preserve section comments.

Verbatim Universal / npm / Python blocks live in [CURSORIGNORE_BLOCKS.md](CURSORIGNORE_BLOCKS.md). Copy what applies to the detected stack.
