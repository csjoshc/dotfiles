---
tags: [windows, git, hooks]
---
# Committing from Windows and WSL

## Shared hooks

A checkout shared by Windows and WSL also shares its Git hooks, including across linked worktrees.
`pre-commit install` records the installing environment's Python path; installing it in one environment does not make the hook portable to the other.
`dt hooks` in WSL installs a shared pre-push dispatcher: WSL Git runs the WSL push gate, while Git for Windows keeps the hook it had before installation (or no pre-push hook if it had none).
The existing Windows hook is kept in the shared hooks directory and is not run by WSL.
Repeat installs preserve the dispatcher and the existing hook; `dt hooks --dry-run` does not write either.
Run WSL commits with `pre-commit` and the configured hook tools available there.
Use the same worktree and staged changes:

```sh
cd /mnt/c/Users/Me/Projects/example-project  # or the path to your worktree
git status
git commit -m "your message"
```

## Linked worktrees from Windows Git

If WSL Git reports `not a git repository` in a linked worktree created by Windows Git, its `.git` file may contain a Windows path.
Translate that path and scope the overrides to each Git command:

```sh
git_meta=$(wslpath -u "$(sed 's/^gitdir: //' .git)")
git --git-dir="$git_meta" --work-tree="$PWD" status
git --git-dir="$git_meta" --work-tree="$PWD" commit -m "your message"
unset git_meta
```

Do not export these overrides into test runners: fixtures that create repositories would operate on the source repository instead.
Run those suites from a worktree created by the Git installation running the tests.

## Static gate

Run the full Python static gate in WSL: native Windows mypy reports missing POSIX APIs in the Mac test harnesses.
The Lua hook builds Selene in pre-commit's Rust environment on first use; it needs no system Selene install.
If a Windows commit fails with `pre-commit not found`, leave the staged changes in place and retry the commit in that worktree from WSL as above.
Run `pre-commit install` in WSL to select its interpreter before retrying.
Reinstalling changes the hook for all worktrees sharing that hooks directory; preserve any existing hook integrations when doing so.
Do not bypass the hook.
The Windows runtime gate still runs natively; see [verification](./verification.md).

