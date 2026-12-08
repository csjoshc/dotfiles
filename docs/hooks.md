---
tags: [hooks, harness, git]
---
# Hooks

Agent hook registrations and the merge gate.
Command blocking is in [guards](./guards.md).

## Harness hooks

Bootstrap writes agent hook registrations from `harness/managed.json`.
It saves `*.pre-bootstrap.<timestamp>` backups before overwriting files.

```sh
python3 harness/apply.py --check <hook-name>   # is it installed
python3 harness/apply.py                       # install or refresh
```

## Merge gate

`skills/hooks/merge-gate.py` blocks merges while unreviewed changes exist.
It reads the command text, so prose that names a blocked command can trip it.
Where a repo's `reference-transaction` hook runs `protect-refs` (`BOM.md#git-guards`), the gate leaves `git merge` and `git pull` on a protected branch to that hook, which refuses unreviewed work before git writes the tree.
A repo without the hook keeps the gate's text rule for both.
It registers in each repository's hooks per [hook principles](../skills/shared/HOOK_PRINCIPLES.md).
`/sync hooks` discovers, registers and reports coverage for all harness hooks.
Install from the approved checkout after merge, not from a feature worktree.
Verify blocking with local disposable repositories and a stubbed GitHub CLI, without contacting a real remote.
Report configuration presence separately from demonstrated enforcement.

## Git integration

| Item | Owner | Verify |
|---|---|---|
| Pre-commit and pre-push hooks | `git/`, `lib/tools/push_gate.py`, `lib/tools/apply_prepush_guard.py` | `dt` |
| `gh` guard link, `init.templateDir` | `BOM.md#git-guards`, `harness/apply.py` | `dt` |
| Merge gate registrations | `skills/hooks/merge-gate.py` | `/sync hooks` report |

*See also: [guards](./guards.md) · [Windows hooks](./windows/hooks-guards.md) · [setup](./setup.md)*
