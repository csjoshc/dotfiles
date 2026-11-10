---
tags: [secrets, reference, template]
---
# Secrets reference

Blank template for consumer reconciliation entries, plus the known stores.
Never store credential values or references here.
The procedure is in [secrets overview](./secrets-summary.md#per-consumer-procedure).

## Consumer entry template

### Consumer: NAME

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
| Read credential | Returns expected value on expected account | log or handoff path |
| Reconcile twice | No further edits needed | diff output |

## Known stores

Existing consumers use `skills/shared/credential_exec.py` and the pack's `shell/example.zsh` pattern.
Reader details for MCP definitions are in `skills/sync/MCP.md`.

| Store | Path | Mode |
|---|---|---|
| Personal secrets | `~/.config/secrets/personal.env` | 600 |
| Work secrets | `~/.config/secrets/work.env` | 600 |
| Age key that unlocks both | `~/.config/sops/age/keys.txt` (or `SOPS_AGE_KEY_FILE`) | 600 |
| MCP definitions | `~/.secrets/mcp.json` | - |
| Private `mcp.d` | `<private-pack>/mcp.d/` | - |

## Rotation and retention

- Rotate credentials at the owning store; relaunch only affected consumers.
- Revoke old access after the new path is verified and approved.
- Keep deployed reader paths intact until replacements pass verification.
- Remove old shared imports before enabling private pack consumption for that consumer.
- Never retain credentials that failed verification; fix or remove them.
- Record command, outcome and any unproved boundary in the private BOM or local handoff.

*See also: [secrets overview](./secrets-summary.md)*
