---
tags: [windows, hooks, guards, parity]
---
# Windows hooks and guards

Native Windows agents get neither the [cc-safety-net guard](../guards.md#cc-safety-net) nor the [merge gate](../hooks.md#merge-gate).
Run agents inside WSL to get both.

## Agent hook installation

`-AgentHooks` writes notify hooks only, from `harness/managed.json`.
It installs no command guard and no merge gate.

```powershell
pwsh -File windows\install-wezterm.ps1 -AgentHooks
```

In WSL, `--agent-hooks` merges Claude and Codex notification hooks through `harness/apply.py`, with backups.
Native `install-wezterm.ps1` writes only `~/.claude/settings.json`.
Pack profiles in `~/.config/bootstrap/harness.d/` are a macOS and WSL feature, because packs do not install on native Windows.
Other clients can call the common notification helper; client-specific event integration and Windows toasts are not claimed.
OMP's missing-only profile defaults are retained.
Claude and OpenCode CLI authentication and desktop-to-WSL MCP routing stay separate client setup.
OpenCode Desktop is outside the Windows scope.

## Commits

Pre-commit hooks need a Linux-side runtime; see [commits](./commits.md).

*See also: [hooks](../hooks.md) · [guards](../guards.md) · [Windows index](../windows.md)*
