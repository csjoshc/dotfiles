---
tags: [index, hub]
---
# Docs index

Start here.
Each page covers one topic and links to the sections it depends on.

## Setup

- [Bootstrap setup](./setup.md#bootstrap): install and failure handling.
- [dt](./dt.md): [run](./dt.md#run), [apply](./dt.md#apply), [settings migration](./dt.md#settings-migration), [probes](./dt-probes.md).
- [CLI reference](../utils/tools/generated/cli/index.md): flags for each command, generated from `--help`.
- [Layers](./layers.md#bootstrap-phases) and [packs](./packs.md#pack-rules).
- [Secrets](./secrets-summary.md) and [reference](./secrets-reference.md#known-stores).
- [VS Code](./vscode-setup.md#settings-locations) and [line endings](./line-endings.md).

## Agents

- [Agent status](./agent-status.md#pane-notifications): notifications, [click and select](./agent-status.md#agent-click-and-select-behavior).
- [Hooks](./hooks.md) and [guards](./guards.md#cc-safety-net).
- [Global agent memory](./agent-memory.md).
- [.agent-local](./agent-local.md): what each folder holds and the [prune command](../utils/tools/generated/cli/agent-local-prune.md).

## Terminals

- [Terminals index](./terminals.md): [WezTerm](./terminals/wezterm.md), [iTerm2](./terminals/iterm2.md), [keybindings](../utils/tools/generated/terminal-bindings/index.md), [fresh editor](./fresh.md).

## Platforms

- [Windows and WSL](./windows.md): [setup](./windows/setup.md), [terminal](./windows/terminal.md), [verification](./windows/verification.md).
- [Native Linux host](./linux-native.md): [plan](./linux-native-plan.md).

## Project

- [Decisions](./decisions.md) and [footguns](./footguns.md).
- [Test-impact operations](./test-impact-operations.md): retain bounds, store limits, capacity classes, pinned evidence basis.

## Where facts live

| Fact type | Owner |
|---|---|
| What is installed and linked | `BOM.md` (apps, tools, links) |
| Terminal behavior gaps | `PARITY.md` |
| Agent config key ownership | `harness/managed.json` |
| Component footguns | per-component README, e.g. `wezterm/docs/api-gotchas.md` |
| Agent memory | [agent memory](./agent-memory.md) |
