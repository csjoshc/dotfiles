---
name: brew-drift
description: "Reports Homebrew packages that drifted from the Brewfile and BOM.md, then triages each one. Use when asked what drifted, whether the Brewfile is current, or after installing something by hand."
---

# brew-drift

`brew bundle` only adds, so a hand-installed tool works here and is missing on the next machine.

## Run

```bash
~/dotfiles/skills/brew-drift/scripts/brew-drift.sh
```

Read-only. Exit 0 is clean, 1 is drift, 2 means it could not audit.
Only `brew leaves --installed-on-request` and installed casks count, so dependencies never appear.
`brew install` lines in `BOM.md` (optional tools) count as declared.

| Label | Meaning | Default action |
|---|---|---|
| `UNDECLARED` | installed on purpose, in neither the Brewfile nor BOM.md | triage below |
| `MISSING` | in the Brewfile, not installed | `brew bundle --no-upgrade --file=Brewfile`; if it persists, the formula or cask was renamed upstream |

## Triage each `UNDECLARED` item

One at a time, and ask the user when the call is theirs.
There is no ignore list, so say that an item left alone is reported again.

1. Does it duplicate a tool already in the Brewfile (for example `nvm` next to `mise`)? Name the conflict; do not add a second tool for one job.
2. Would a fresh machine be broken without it? Add it to the `Brewfile`, in the matching group.
3. Optional or reference-workstation only? Add it to the matching `brew install` line in `BOM.md` instead.
4. Unwanted? Propose `brew uninstall <name>` and wait for the user's yes.

Adding a package to every future machine is the user's call, so propose the line and wait.
Done when the script exits 0, or each remaining item has a user decision.

## Never

- Run `brew bundle cleanup --force`: it uninstalls everything the Brewfile lacks, the opposite of codifying it.
- Uninstall anything unprompted.
