---
tags: [dt, probes, harness]
---
# Harness probes

A probe gives isolated runtime evidence for one agent CLI, separately from [dt](./dt.md) status.

```sh
python3 -B ~/dotfiles/harness/<harness>_probe.py   # codex, claude, omp or opencode
```

## What it uses

- The installed CLI, a local scripted model, a disposable Git repository and a fresh profile holding only managed guards.
- No inherited credentials, user hooks, extensions, MCP servers, named-profile settings or remote and custom config sources.

## What it checks

It checks an allowed shell command and separate merge-gate and cc-safety-net denials.
This proves isolated CLI routing.
It does not verify the effective user profile, Codex hook trust, system policy, model credentials or executable health.
Codex trust is granted only inside the disposable probe profile; use `/hooks` in the real Codex profile to review its trust.

## Scope

The checks cover CLI shell tools.
They do not cover Desktop, nested code-mode calls, MCP tools or Devin.

*See also: [dt](./dt.md#harness-checks) · [guards](./guards.md) · [hooks](./hooks.md)*
