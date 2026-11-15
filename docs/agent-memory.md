---
tags: [memory, agents]
---
# Global agent memory

Durable facts live in plain `AGENTS.md` files that every harness already loads.
Harness-private memory is not used.
The rules and format are in the [memory skill](../skills/memory/SKILL.md).

## Where a fact goes

| Fact | Home |
|---|---|
| How the user works, across projects | `~/AGENTS.md` |
| Team knowledge for a repo you own | that repo's `AGENTS.md` |
| Decision with history | [decisions](./decisions.md) |
| Specific to this machine or employer | `~/.agent-local/memory.md` |
| About a repo you do not own | `.agent-local/memory.md` in its root |

## Save and prune

Ask the memory skill to save or prune entries.
Update or delete an overlapping line instead of appending.

*See also: [decisions](./decisions.md) · [secrets layout](./secrets-summary.md#layout)*
