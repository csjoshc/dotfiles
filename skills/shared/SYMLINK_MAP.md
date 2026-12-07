# Symlink map

Authoritative symlink mapping for all AI coding agents. Used by `onboard` and `sync`.

## Global Symlinks

Native skill roots are real directories containing per-skill links to the versioned skills tree at `~/dotfiles/skills`.
skillshare writes them from `~/dotfiles/config/skillshare.yaml`, one target per skill root below; ChatGPT is a manual copy.
Private pack skills stay in their owning packs and approved native consumer roots.
Before any manual link or copy below, run `skillshare sync --dry-run` and read its plan; `skillshare sync` applies it.
Pinned upstream skills are real copies recorded in `~/dotfiles/skills/.metadata.json`, so they link like any other skill ([sync/SKILLS.md](../sync/SKILLS.md)).

| Tool / Platform | Global Path | Target |
| :--- | :--- | :--- |
| **Shared skills source** | `~/dotfiles/skills` | (Versioned in the dotfiles repo) |
| **Codex** | `~/.codex/skills/<name>` | `~/dotfiles/skills/<name>` (per-skill, see note) |
| **Cursor (Skills)** | `~/.cursor/skills/<name>` | `~/dotfiles/skills/<name>` |
| **Claude Code** | `~/.claude/skills/<name>` | `~/dotfiles/skills/<name>` |
| **OpenCode** | `~/.config/opencode/skills/<name>` | `~/dotfiles/skills/<name>` |
| **OMP** | `~/.omp/agent/skills/<name>` | `~/dotfiles/skills/<name>` (OMP-local skills stay in place) |
| **Freebuff** | `~/.agents/skills/<name>` | `~/dotfiles/skills/<name>` (skillshare's `universal` target) |
| **Copilot / VS Code** | `~/.copilot/skills/<name>` | `~/dotfiles/skills/<name>` |
| **Devin CLI** | `~/.config/devin/skills/<name>` | `~/dotfiles/skills/<name>` (per-skill, see Devin note) |
| **ChatGPT** | `~/Documents/ChatGPT/CustomInstructions` | `~/dotfiles/skills` (manual sync) |

**Note:** If a path does not exist, create parent directories before symlinking.

**Devin note:** Devin CLI scans `~/.config/devin/skills` (also `~/.agents/skills`); its `.claude` import covers commands, subagents and hooks, not skills, so `~/.claude/skills` is invisible to it. Per-skill links keep the root `.md` files out of its loader.

### Codex exception: per-skill symlinks

Codex installs system-managed skills (`imagegen`, `openai-docs`, `plugin-creator`, `skill-creator`, `skill-installer`, `slides`, `spreadsheets`) directly into `~/.codex/skills/`, marked by `~/.codex/skills/.system/.codex-system-skills.marker`. These are not portable to other agents.

To preserve codex-only content while still syncing shared skills, `~/.codex/skills/` is a real directory containing **per-skill symlinks** to `~/dotfiles/skills/<name>/`. Codex-managed skills coexist as plain directories.

Use skillshare for Codex links so `.system/` and native skills survive:

```bash
skillshare sync --dry-run
skillshare sync
```

The dry run reports drift without writing.
Repair adds missing per-skill links and removes stale managed links; the config's `mode: merge` keeps every entry skillshare did not create, so Codex-only skills are untouched.
The config names `~/.codex/skills` explicitly because skillshare's default root for Codex is `~/.agents/skills`.

## Global Memory File

`~/AGENTS.md` is the single source. Every harness reads it through a symlink or import.

| Tool / Platform | Path | Method |
| :--- | :--- | :--- |
| **Master** | `~/AGENTS.md` | (Authoritative, real file) |
| **Claude Code** | `~/.claude/CLAUDE.md` | `@<absolute home path>/AGENTS.md` import (Claude Code reads only a project-level AGENTS.md, and only when no CLAUDE.md or CLAUDE.local.md is in that folder or above) |
| **Codex** | `~/.codex/AGENTS.md` | Symlink |
| **OpenCode** | `~/.config/opencode/AGENTS.md` | Symlink |
| **Freebuff** | `~/.AGENTS.md` | Symlink (Freebuff reads only the home dot-file, never `~/AGENTS.md`; created by bootstrap, not skillshare) |
| **Devin CLI** | `~/.claude/CLAUDE.md` | Devin imports the Claude file, so it loads `~/AGENTS.md` through it; no link of its own, because a second one made Devin load the rules twice |
| **Cursor / Copilot** | (none) | No global file; use project `AGENTS.md` |

Projects inherit `~/AGENTS.md` from the home directory; keep project-specific rules in the repo root `AGENTS.md` without a symlink to the global file.

## Project-Level Symlinks

| Tool / Platform | Project Path | Target | Method | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **Universal** | `.agents/skills/<name>` | `~/dotfiles/skills/<name>` | `skillshare project add --target universal` + `skillshare sync` | General discovery (primary onboarding output) |
| **Claude Code** | `.claude/skills/<name>` | `~/dotfiles/skills/<name>` | `skillshare project add --target claude --skills-mode copy` + `skillshare sync` | A copy, because Claude Desktop's sandbox cannot follow symlinks out of the workspace |
| **Cursor** | `.cursor/rules/master` | `~/dotfiles/skills` | Symlink | .mdc indexing |
| **VS Code / Copilot** | `.vscode/skills` | `~/dotfiles/skills` | Symlink | Copilot workspace settings |
| **Aider** | `.aider.conf.yml` | (Refers to AGENTS.md) | Config | Config-based |
| **Windsurf** | `.windsurfrules` | (Refers to AGENTS.md) | Shim file | Shim file |
| **Cline** | `.clinerules` | (Refers to AGENTS.md) | Shim file | Shim file |

**Note:** Add `.agents/skills/` and `.claude/skills/` to the project's `.gitignore` and `.cursorignore` by hand; skillshare does not touch either file.
The global directory of per-skill links (`~/.claude/skills/<name>` to `~/dotfiles/skills/<name>`) is unaffected.

## Setup: Project skill links

When onboarding a project, register it with skillshare on this machine only, then sync; the committed config stays clean (state in `~/.local/state/skillshare/projects/`).
Run from the project root:

```bash
skillshare project add "$PWD" --target universal --machine-local
skillshare sync
```

Claude Desktop gets its copy the same way, with `--target claude --skills-mode copy`; rerun `skillshare sync` when the shared skills tree changes.
Do not create a whole-store `.skills` symlink: it hides native entries and cannot be reported as a conflict.
Windows is unverified; the same commands apply once skillshare reads the checkout's `config/skillshare.yaml` ([sync/SKILLS.md](../sync/SKILLS.md)).

## Repairing a link

A tool that recreates its own installed name proves the link is its before replacing it: resolve the destination and accept it only when the nearest `.git` above it is this checkout or one of its worktrees, so a nested clone stays foreign.
A real file or a link into another checkout is reported and left alone, with the command that would replace it named for the user.
Replace by writing a temporary link and renaming it over the old one, so a failed repair never leaves the name missing.
Only the primary checkout repairs the installed name; a linked worktree is a normal edit loop and must not claim it.
