
# Skills sync

**Version:** 2.0.0

## Contents

- Windows and Mac use the same entry point
- Context
- Objectives
- Execution Steps (audit and repair, ingest, pins, project links)
- Output Format
- Forbidden
- Quick Reference

## Windows and Mac use the same entry point

The shared skills source is the `skills/` subtree of the dotfiles checkout; skillshare (https://github.com/runkids/skillshare) links it into every agent's skill root.
The config is `config/skillshare.yaml`, linked to `~/.config/skillshare/config.yaml` by `bootstrap.sh` and `bootstrap-wsl.sh`; it is hand-written, never the output of `skillshare init`.
It is not under a `skillshare/` directory because skillshare reads `<cwd>/skillshare/config.yaml` as a project config, so every command run from the repo root would fail to parse it.

| Action | Command |
|---|---|
| Audit | `skillshare sync --dry-run` |
| Repair | `skillshare sync` |

Bootstrap (phase 4), `bootstrap-wsl.sh` (`lib/platform/agents.sh`) and `dt` run `utils/lib/skills.sh` instead: `status` is the drift check behind `utils/lib/check.sh skills`, and `apply` is the repair behind `dt up`.
`status` exits 1 when a target is unsynced, a pinned entry is missing, a symlink or changed, or a pinned file holds zero-width, bidi or tag characters (a FAIL line naming the file); `apply` refuses that last case too, removes a stale pin copy, rehydrates it with `skillshare install`, reads the pins again, then runs `skillshare sync`.
`apply` needs the checkout's git: it refuses to remove a directory git tracks, so a `REPO` that is not a checkout never has a stale pin removed.
Both also cover the extra agent profiles a pack lists in `~/.config/bootstrap/harness.d/*.json`: each installed profile's `skills` directory is a target of a second skillshare call.
`utils/lib/skills.sh` writes that call's config itself, because `config/skillshare.yaml` is the same file on every machine and cannot name a pack's profiles.
The call adds the shared links, removes a link whose skill is gone and keeps what the pack or the user put there.
Mode is `merge`: one symlink per skill, absolute path, and entries the tool itself installs stay, so Codex's `.system/` survives every run.
Mac installs skillshare from the Brewfile, WSL from `wsl/packages.tsv` (0.28.2 or newer).
Windows: install the binary from a GitHub release (https://github.com/runkids/skillshare/releases) and point `SKILLSHARE_CONFIG` at the checkout's `config/skillshare.yaml`, or copy it to `%AppData%\skillshare\config.yaml`; this path is unverified.

## Context

The dotfiles repo stores shared skills in its `skills/` subtree, the source for reusable agent behavior, tool definitions and SOPs.
Pinned upstream skills sit beside them as real copies that `skills/.metadata.json` records and git ignores.

## Objectives

1. Audit: `skillshare sync --dry-run` names every target with drift and writes nothing.
2. Repair: `skillshare sync` adds missing links and removes stale managed ones, keeping native entries.
3. Ingest: a skill written in a native root moves into `skills/` with `skillshare collect <target>`.
4. Pins: a pinned skill is at the commit `skills/.metadata.json` names, on every machine.

## Execution Steps

### Step 1: Audit and repair

Run `skillshare sync --dry-run` and read the per-target plan; `utils/lib/skills.sh status` is the same check with the pins added and an exit code `dt` reads.
Exit codes carry no drift: `sync --dry-run` exits 0 either way and `diff` exits 1 even when in sync, so read the output, or the per-target `synced` in `diff --json`.
Run `skillshare sync` to repair, or `utils/lib/skills.sh apply` when a pin is also missing or stale.
`skillshare doctor` reports every `../shared/` reference as `reference-escapes-root`; that is noise for this tree, and nothing here runs it.

### Step 2: Ingest a skill from a native root

A skill written straight into `~/.claude/skills/<name>` or another root is shared only once it is in `skills/`.
`skillshare collect <target>` (`claude`, `codex`, ...) copies that root's unmanaged skills into the source and asks before writing; `--dry-run` previews.
Then lint it (`python3 -B skills/skillsmith/scripts/skill_audit.py skills`), commit on a branch and run `skillshare sync`.
Private pack skills stay in the pack and its approved native roots; do not collect them.

### Step 3: Pinned upstream skills

`skills/.metadata.json` is the pin: one entry per upstream skill with its repository, commit and a sha256 per file.
No skill is pinned today.
A pinned `skills/<name>/` is the install skillshare makes from it, gitignored with no `.git` and passed to `skill_audit.py --ignore <glob>`; `skills/.skillignore` hides a machine's old `.vendor/` clone until it is deleted.
`skillshare install` with no argument rehydrates every missing entry at its pinned commit.
skillshare's audit blocks only its CRITICAL class (tag-character payloads): bidi and zero-width characters are HIGH and install, and the no-arg rehydrate prints no audit line at all (reproduced in the aggregate review, 2026-11-08).
The gate for pinned skills is `utils/lib/skills.sh status|apply`: both refuse a pinned file with zero-width, bidi or tag characters, the same rule `skill_audit.py` applies to owned skills, and `apply` checks again after the rehydrate so a freshly installed pin never reaches `sync`.
A pin bump is a PR: `skillshare uninstall -g <name>`, then `skillshare install -g <repo-url>/<subdir> --branch <sha> -y`, then commit the metadata (`-g` is explicit global, so a project config in the cwd cannot redirect the install).
Never `install --force` or `update --force`: `--force` skips the audit block, and `update <name>` refuses a changed copy anyway.
A rehydrate rewrites `installed_at` in the metadata; `utils/lib/skills.sh apply` says so when it happens, and that one-line diff is discarded, not committed.

### Step 4: Project links

From the project root, `skillshare project add "$PWD" --target universal --machine-local` registers the project on this machine only (state in `~/.local/state/skillshare/projects/`, the committed config untouched), and `skillshare sync` links the shared skills into `.agents/skills/`.
Claude Desktop is sandboxed and cannot follow symlinks out of the workspace, so it gets a copy: `skillshare project add "$PWD" --target claude --skills-mode copy --machine-local`, then `skillshare sync` writes `.claude/skills/`.
Add `.agents/skills/` and `.claude/skills/` to the project's `.gitignore` by hand; skillshare does not touch it.

## Start modes

`utils/lib/skills.sh` runs every skillshare call with `-g`, so the cwd an agent starts in does not change the result.
`tests/bootstrap/skills_sh_test.py` runs `status` and `apply --dry-run` against a stub skillshare from six cwds and requires one identical answer: a plain folder, a git repo, a linked worktree, the (sandboxed) home, a folder holding `skillshare/config.yaml`, and one holding `.skillshare/`.
The stub answers from a project config when `-g` is missing, so a call that loses `-g` fails the tests.
The skills root is the checkout holding the script, never the cwd.

Covered: the script above, from those six cwds.
Unverified: what each harness does with the links after sync (they read `~/.claude/skills` and the other roots in `config/skillshare.yaml`, not the cwd), and a bare `skillshare` run by hand, which does read a project config from the cwd.

## Output Format

Report one line per target: in sync or repaired (links added or removed), then the pin state from `utils/lib/skills.sh status`.
A missing root is drift, not a skip: skillshare reports it and `apply` creates it, so a tool not installed on this machine gets an empty link root (a follow-up decides whether to disable targets per machine).
Name every stale or foreign entry left in place; removing anything outside the managed links needs approval.

## Forbidden

Never run or script these; each reason is a trial finding (2026-11-08).

- `skillshare init`: not read-only; it syncs into every tool it detects (gemini, pi and windsurf included) and sets `sources.agents` to `~/dotfiles/agents`. The config is hand-written and linked.
- `init --all-targets`: adds every detected tool as a target; the eight roots are chosen in `config/skillshare.yaml`.
- `skillshare pull`, `push`, `commit`: they run git in the source, which is this checkout; its branch and PR workflow owns every commit.
- `skillshare sync --all`: also syncs agents, extras, MCP and hooks; MCP bindings are reconciled per consumer ([MCP.md](MCP.md)) and hooks belong to `harness/apply.py`.
- `skillshare sync agents`: there is no `sources.agents`; `agents/` holds the global notes and this config, not agent definitions.
- `install --force`, `update --force`: `--force` skips the audit block; the pin bump is uninstall then install.

## Quick Reference

- Roots and project paths: [shared/SYMLINK_MAP.md](../shared/SYMLINK_MAP.md)
- What a machine runs and when: the header of `utils/lib/skills.sh`, and `BOM.md#agents-and-skills`
- opencode's `~/dotfiles/skills/*` read rules: `harness/apply.py` owns them (`docs/hooks.md`)
