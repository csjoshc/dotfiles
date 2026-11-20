---
tags: [windows, packs, git, secrets]
---
# Windows packs, secrets and Git

## Packs

Linux packs retain ordered shared drop-ins.
Add `packages.linux` with one Ubuntu apt package per line, and optionally `pack.linux.sh` for Linux actions.
Linux never runs a pack's Mac `pack.sh` or Brewfile.
Shared `.zsh`, MCP overlays and Obsidian assets retain overlay ordering/ownership.
Private skill definitions remain in the pack for approved native consumers; legacy shared skill imports block setup until their readers are migrated and the imports are retired.
Unregistering prunes owned links and preserves sources.

Register a pack from Linux, or a Windows-readable pack from PowerShell:

```sh
dt pack add ~/private-pack --order 35
```

```powershell
./bootstrap.ps1 -AddPack C:\Projects\private-pack -Order 35
```

Shared skills are versioned under `~/dotfiles/skills`; pack setup follows the checked-out repo, then skill/MCP sync runs.

## Secrets

`secrets edit work` creates the Linux `~/.config/secrets/work.env` when missing, and `secrets lint` reports loose 700/600 modes.
`sops` and `age` come from `wsl/packages.tsv`, so `secrets encrypt work` seals the Linux store as it does on macOS.
Values are never printed.
Source secrets only in the process/launcher that needs them, following the pack template.
Native apps do not inherit Linux secrets automatically.

## Git

Git configuration stays a physical local file with a shared include.
Configure native Windows and Linux identities/credentials separately; no identity/signing key is guessed.
Git LFS and ShellCheck are in the Linux package base.
`dt hooks` / `-GitHooks` opt into pre-commit installation with working gitleaks.
The WSL installer also enables the read-only `dt` report after merges and rebases.
It installs no pre-push hook, unlike macOS and native Linux, so the push gate and the pre-push syntax and coupling checks do not run on a WSL push.
Git for Windows can share the hooks directory, and the hook records its installer's Python path (`docs/windows/commits.md`).
WSL is recognised by `microsoft` or `wsl` in the kernel release, the test the rest of the repo uses, so a WSL distro on a custom kernel without those strings is treated as native Linux and gets the pre-push hook.
Installation failures fail setup.

### Guards and templates

`bootstrap-wsl.sh` links the shared Git guards (branch, ref, main-checkout and agent-attribution) and the Git hook template into Linux `~/.config/git/` on every setup, independently of `dt hooks`.
It also links `git tidy` as `~/.local/bin/git-tidy`, as on macOS.
It leaves `init.templateDir` and existing repository hooks for manual reconciliation.
With no existing custom template, select it; preserve a different template and integrate its hooks after review:

```sh
git config --global init.templateDir ~/.config/git/template
```

New repositories then inherit every executable stub in `git/template/hooks/`.
For existing repositories, integrate those stubs without overwriting existing hooks, including pre-commit; run each before an existing terminal `exec` or `exit`.
The `gh` guard (`~/.local/bin/gh`) stays an agent step, as on macOS (`BOM.md#git-guards`), because shadowing `gh` changes every call.
Until an agent links it, `gh pr` bodies skip the agent-attribution check and only the harness merge gates stop an agent merge.

Committing across Windows and WSL is in [commits](./commits.md).
