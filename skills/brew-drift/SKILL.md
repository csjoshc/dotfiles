---
name: brew-drift
description: "Reports Brewfile packages that are not installed on this machine. Use when asked what drifted or whether this Mac matches the Brewfile."
---

# brew-drift

The Brewfile is the whole of what dotfiles installs through Homebrew.
`dt` checks only that, so work tools and hand installs are never reported and never become dotfiles' business.

## Run

```bash
dt --json
```

Run it from the primary checkout; a worktree has no ledger and reports `unknown`.
Read the `brew` component. Read-only.

- `state` is `drift` when a Brewfile entry is not installed, and `check_output` names each one (`... needs to be installed or updated`).
- An `outdated:` line in `check_output` is advice: the entry is installed, and an upgrade can wait.

## Act on a missing entry

1. Run `dt up --yes brew`: it runs `brew bundle --no-upgrade --file=packages/Brewfile` and records the result. Without `--yes brew` a session with no terminal skips the component.
2. If it persists, the formula or cask was renamed upstream: fix the Brewfile entry.
3. A cask installed by hand is reported missing too: `brew install --cask --adopt <name>` links the existing app without a reinstall.

## Never

- Run `brew bundle cleanup --force --file=packages/Brewfile`: it uninstalls everything the Brewfile lacks.
- Uninstall anything, or add a package to the Brewfile, unprompted.
