---
tags: [setup, bootstrap]
---
# Bootstrap setup

Install dotfiles with one bootstrap run, then use [dt](./dt.md) for everything after it: drift, apply, a setup rerun and the pack, repo, vault and hook actions.

## Bootstrap

```sh
./bootstrap.sh --dry-run   # show what would change
./bootstrap.sh             # apply changes
```

After the first run, `dt setup` reruns the script with the same options ([flags](./cli/dt-setup.md)).
Apps and cask pins live in `BOM.md#tools` and `BOM.md#apps`.
Bootstrap passes `--no-upgrade` to `brew bundle`; Homebrew may still upgrade required dependencies.
`dt setup --rex` adds the opt-in Rex frontend: its config link, app settings, a config reload and the themes; the ordered steps around it are in `BOM.md#rex-opt-in-mac`.
`dt setup --orca` sets Orca up as a host for the Herdr client: the app, the shortcut preset, Orca's agent hooks off and the forwarding plugin loaded; what stays by hand is in `BOM.md#orca-opt-in-mac`.
An existing WezTerm app is left alone; upgrade it deliberately:

```sh
brew upgrade --cask wezterm@nightly --greedy-latest
```

## Failures and backups

A bundle failure lets remaining setup continue but exits nonzero and marks the run incomplete.
Resolve reported failures before rerunning.
First launch may need right-click > Open.
Existing files are moved to `*.pre-bootstrap.<timestamp>`, never deleted.

## Skill sync

```sh
skillshare sync --dry-run  # check skill links
skillshare sync            # repair them; `dt` runs the same check
```

Skills live in `skills/` within this repository.
The harness writes permission rules into native agent configs via `harness/opencode.py`.

## Per-project notes

One Obsidian vault at `~/notes`; one folder per repo (`~/notes/<repo>`), reached from the checkout through a symlink.
Layout and link rule in `BOM.md#obsidian`; creation happens during skill sync step 0h.

*See also: [drift detection](./dt.md) · [hooks](./hooks.md) · [guards](./guards.md) · [secrets](./secrets-summary.md) · [layers](./layers.md)*
