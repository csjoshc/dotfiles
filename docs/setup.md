# Bootstrap setup

**Summary:** Install dotfiles, check drift with dt, and sync skills and packs. Commands are minimal; deeper rationale is in individual topic docs.

## Bootstrap

```sh
./bootstrap.sh --dry-run   # show what would change
./bootstrap.sh             # apply changes
```

Apps and cask pins live in `BOM.md#tools` and `BOM.md#apps`.

Bootstrap passes `--no-upgrade` to `brew bundle`; Homebrew may still upgrade required dependencies.

An existing WezTerm app is left alone; upgrade deliberately with `brew upgrade --cask wezterm@nightly --greedy-latest`.

A bundle failure lets remaining setup continue but exits nonzero and marks the run incomplete. Resolve reported failures before rerunning. First launch may need right-click > Open.

Existing files are moved to `*.pre-bootstrap.<timestamp>`, never deleted.

## Runtime toolchains

Node versions come from mise; choose a default with `mise use --global --pin node@<version>` or run `mise install` in a project that declares its versions. The shell also reads `.nvmrc` and `.node-version` through mise, without loading nvm. Python environments stay with uv.

## Skill sync

```sh
python3 ~/dotfiles/skills/sync/sync.py --audit  # check permissions and links
python3 ~/dotfiles/skills/sync/sync.py           # repair them
```

Skills live in `skills/` within this repository. The harness writes permission rules into native agent configs via `harness/opencode.py`.

## Per-project notes

One Obsidian vault at `~/notes`; one folder per repo (`~/notes/<repo>`), reached from the checkout through a symlink. Layout and link rule in `BOM.md#obsidian`; creation happens during skill sync step 0h.

---

*See also: [drift detection](./dt.md) · [hooks and guards](./hooks-guards.md) · [secrets summary](./secrets-summary.md)*
