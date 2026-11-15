# Notes store link

Companion to `onboard/SKILL.md` step 0h: link a repo to its folder in the Obsidian notes vault.
Run it only when the user asks for a notes vault.

Choose the vault before discovering the project's folder:

- Mac or Linux outside WSL: `~/notes`.
- WSL: the Windows user's `%USERPROFILE%\notes`, viewed through its Windows mount, for example `/mnt/c/Users/<user>/notes`.
  Confirm the Windows profile path; the WSL username may differ.
  Follow `docs/windows.md#obsidian-vaults` in the dotfiles repo for Windows setup.
  A WSL-home `~/notes` target fails `notes-store-check` with exit 4 unless it resolves into `/mnt/`.

List folders in that vault, then ask for the folder name if the repo name matches none.
Worktrees get no link of their own: `notes-store-check` resolves them through the primary checkout's link.

Register a vault that must survive machines once with the platform's dotfiles entry point:

- Mac or Linux outside WSL: `dt vault add ~/notes`.
- WSL or native Windows: run `./bootstrap.ps1 -AddVault 'C:\Users\<user>\notes'` from the Windows dotfiles checkout in native PowerShell, using the confirmed Windows path.
  Close Obsidian first; this native entry point also registers and verifies the Windows app's startup vault.

Set `notes_folder` for the current platform, replacing the placeholders.
On Mac or Linux outside WSL:

```sh
notes_folder="$HOME/notes/<repo>"
```

On WSL, use the confirmed Windows mount and chosen repo folder:

```sh
notes_folder='/mnt/c/Users/<user>/notes/<repo>'
```

Link it from the primary checkout only (the first entry of `git worktree list`):

```sh
primary=$(git worktree list --porcelain 2>/dev/null | sed -n '1s/^worktree //p')
mkdir -p "${primary:-.}/.agent-local"
ln -s "$notes_folder" "${primary:-.}/.agent-local/notes"
```

Stop and ask when `.agent-local/notes` is a real directory: replacing it discards notes that never reached the vault.
Reuse an existing link when it resolves to the chosen folder; compare any other target before changing it.
`git clean -xdf` removes the link and keeps the vault.
Name the chosen target and its platform path in the repo's `AGENTS.md` so the next agent recreates the link instead of writing a second copy.

Done when the primary checkout's `.agent-local/notes` is a symlink to the chosen vault folder, the WSL target resolves under `/mnt/`, and `AGENTS.md` names the target.
Run `notes-store-check` once when the helper is on PATH; it must exit 0.
Report an unavailable helper as a verification gap.
