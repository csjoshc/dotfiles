# Secrets reference

**Summary:** Outline for future consumer reconciliation entries. Fill in concrete steps as new consumers appear. Do not use this file to store any credential values or references.

## Consumer reconciliation template

### Consumer: <name>

- Launcher path:
- Configuration roots:
- Account identity:
- Credential backend (current / target):
- Permitted tools and scopes:
- Verification command (read-only):
- Synthetic test command (fail-closed):
- Known boundaries or gaps:

| Step | Expected outcome | Evidence location |
|---|---|---|
| Install link | Consumer reads config without launching | `dt --json` |
| Read credential | Returns expected value on expected account | `<log or handoff path>` |
| Reconcile twice | No further edits needed | diff output |

## Legacy consumer migration tracker

Fill in each legacy consumer and mark decommissioned when proven.

| Consumer | Old reader path | Target backend | Status | Proven date |
|---|---|---|---|---|
| example.zsh pattern | `skills/shared/credential_exec.py` | <target> | In progress | — |

## Known stores and locations

| Store | Path | Mode | Purpose |
|---|---|---|---|
| Personal secrets | `~/.config/secrets/personal.env` | 600 | Legacy; migrate to native backend |
| Work secrets | `~/.config/secrets/work.env` | 600 | Legacy; merge into private pack BOM |
| MCP definitions | `~/.secrets/mcp.json` | — | Per-consumer tool configs |
| Private `mcp.d` | `<private-pack>/mcp.d/` | — | Employer tool definitions |

## Retention and rotation rules

- Revoke old credential after new path is verified and approved.
- Remove old shared imports before enabling private pack consumption for that consumer.
- Never retain credentials that failed verification tests; fix or remove them immediately.
- Record command, outcome, and any unproved boundary in the private BOM or local handoff.
