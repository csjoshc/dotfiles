---
name: sync
description: "Syncs and audits skills, MCP configs and guard hooks across agent harnesses."
disable-model-invocation: true
---

# sync

For a named mode, read its file below.

| Task | Read | Source |
|---|---|---|
| Sync, audit or ingest skills; fix broken or stale links | [SKILLS.md](SKILLS.md) (run `skillshare sync`) | `~/dotfiles/skills` |
| Reconcile, toggle or onboard one native MCP consumer | [MCP.md](MCP.md) | `~/.secrets/mcp.json` and private-pack `~/.secrets/mcp.d/` definitions |
| Rotate or add a token or API key | [MCP.md#rotating-a-token](MCP.md#rotating-a-token) | The binding's declared work or personal credential store |
| Sync or audit guard hooks (`/sync hooks`) | [../shared/HOOK_PRINCIPLES.md#guard-sync](../shared/HOOK_PRINCIPLES.md#guard-sync) | `skills/hooks/` and the dotfiles `BOM.md` |

Run `dt` first (`dt --json` for agents): its `skills`, `harness`, `packs` and `secrets` components name the link, hook and MCP drift this skill repairs.
With no mode specified, include the guard audit alongside skill-link discovery.
Hook reconciliation is agent-assisted; skillshare does not install hooks.
Per-repo Git hooks belong to `/onboard` (step 0g); sync installs them only in the dotfiles repository.
An audit writes nothing; repair preserves unrelated settings and asks before replacing conflicting configuration.
Report registration separately from live enforcement, and leave unverified harnesses explicit.
Sync does not authorize commits, pushes, merges, service restarts or removal of old history.
MCP changes use the named-consumer reconciliation workflow, not bulk generation.
Track wrapper profiles separately from their base agents and retain old dependencies until every reader has moved.

Shared path table: [../shared/SYMLINK_MAP.md](../shared/SYMLINK_MAP.md).
Pinned upstream skills: `skills/.metadata.json`; `utils/lib/skills.sh apply` installs these before harness link repair.
Keep hook implementations in `~/dotfiles/skills/hooks/`; reconcile registrations rather than copying scripts into each harness.
