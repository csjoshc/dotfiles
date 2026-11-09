# Setup overview

**Summary:** Commands and links organized by topic. Each section below is a standalone reference. Full details live in `docs/` files; this page points at them.

- **Bootstrap:** [setup](./setup.md) — install, check drift, sync layers.
- **Agent interactions:** [agent-status](./agent-status.md) — notifications, click/select behavior, service-mode caveats.
- **Hooks and guards:** [hooks-guards](./hooks-guards.md) — harness hooks, command guards, merge gate.
- **Packs and secrets:** [packs](./packs.md) · [secrets-summary](./secrets-summary.md) · [secrets-reference](./secrets-reference.md)
- **VSCode settings:** [vscode-setup](./vscode-setup.md) — settings migration, extension install, line endings.
- **Windows parity diffs:** [terminals/](./terminals/) — Windows-specific deviations mapped to each topic.

## Where facts live

| Fact type | Owner | Reference |
|---|---|---|
| What is installed and linked | `BOM.md` | BOM.md (apps, tools, links sections) |
| Terminal behavior gaps | `PARITY.md` | PARITY.md |
| Agent config key ownership | `harness/managed.json` | docs/overview#agent-config-keys |
| Component footguns | per-component README | e.g., docs/dt, wezterm/docs/api-gotchas.md |
| Per-machine agent memory | `~/AGENTS.md` · `doc/.agent-local/memory.md` | AGENTS.md / memory skill |
