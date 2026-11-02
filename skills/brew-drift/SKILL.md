---
name: brew-drift
description: "Reports Brewfile packages that are not installed on this machine. Use when asked what drifted or whether this Mac matches the Brewfile."
---

# brew-drift

The Brewfile is the whole of what dotfiles installs through Homebrew.
This audit checks only that, so work tools and hand installs are never reported and never become dotfiles' business.

## Run

```bash
~/dotfiles/skills/brew-drift/scripts/brew-drift.sh
```

Read-only. Exit 0 is clean, 1 is drift, 2 means it could not audit.

## Act on `MISSING`

`MISSING` means a Brewfile entry is not installed.

1. Run `brew bundle --no-upgrade --file=Brewfile`.
2. If it persists, the formula or cask was renamed upstream: fix the Brewfile entry.
3. A cask installed by hand reports `MISSING` too: `brew install --cask --adopt <name>` links the existing app without a reinstall.

## Never

- Run `brew bundle cleanup --force`: it uninstalls everything the Brewfile lacks.
- Uninstall anything, or add a package to the Brewfile, unprompted.
