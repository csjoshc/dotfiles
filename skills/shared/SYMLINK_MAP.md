# Symlink map

Authoritative symlink mapping for all AI coding agents. Used by `onboard` and `sync`.

## Global Symlinks

Native skill roots are real directories containing per-skill links to the versioned skills tree at `~/dotfiles/skills`.
Private pack skills stay in their owning packs and approved native consumer roots.
Before any manual link or copy below, run `python3 ~/dotfiles/skills/sync/sync.py --audit` successfully.
An external skill import blocks sync until its native readers are verified and its shared import is retired with approval.

| Tool / Platform | Global Path | Target |
| :--- | :--- | :--- |
| **Shared skills source** | `~/dotfiles/skills` | (Versioned in the dotfiles repo) |
| **Codex** | `~/.codex/skills/<name>` | `~/dotfiles/skills/<name>` (per-skill, see note) |
| **Cursor (Skills)** | `~/.cursor/skills/<name>` | `~/dotfiles/skills/<name>` |
| **Claude Code** | `~/.claude/skills/<name>` | `~/dotfiles/skills/<name>` |
| **OpenCode** | `~/.config/opencode/skills/<name>` | `~/dotfiles/skills/<name>` |
| **Freebuff** | `~/.agents/skills/<name>` | `~/dotfiles/skills/<name>` |
| **Copilot / VS Code** | `~/.copilot/skills/<name>` | `~/dotfiles/skills/<name>` |
| **Devin CLI** | `~/.config/devin/skills/<name>` | `~/dotfiles/skills/<name>` (per-skill, see Devin note) |
| **ChatGPT** | `~/Documents/ChatGPT/CustomInstructions` | `~/dotfiles/skills` (manual sync) |

**Note:** If a path does not exist, create parent directories before symlinking.

**Devin note:** Devin CLI scans `~/.config/devin/skills` (also `~/.agents/skills`); its `.claude` import covers commands, subagents and hooks, not skills, so `~/.claude/skills` is invisible to it. Per-skill links keep the root `.md` files out of its loader.

### Codex exception: per-skill symlinks

Codex installs system-managed skills (`imagegen`, `openai-docs`, `plugin-creator`, `skill-creator`, `skill-installer`, `slides`, `spreadsheets`) directly into `~/.codex/skills/`, marked by `~/.codex/skills/.system/.codex-system-skills.marker`. These are not portable to other agents.

To preserve codex-only content while still syncing shared skills, `~/.codex/skills/` is a real directory containing **per-skill symlinks** to `~/dotfiles/skills/<name>/`. Codex-managed skills coexist as plain directories.

Use the sync script for Codex links so it preserves `.system/` and native skills:

```bash
python3 ~/dotfiles/skills/sync/sync.py --audit || exit 1
python3 ~/dotfiles/skills/sync/sync.py
```

The audit reports drift without writing. Repair adds missing per-skill links and removes stale managed links; Codex-only skills are untouched.

## Global Memory File

`~/AGENTS.md` is the single source. Every harness reads it through a symlink or import.

| Tool / Platform | Path | Method |
| :--- | :--- | :--- |
| **Master** | `~/AGENTS.md` | (Authoritative, real file) |
| **Claude Code** | `~/.claude/CLAUDE.md` | `@<absolute home path>/AGENTS.md` import (Claude Code reads only a project-level AGENTS.md, and only when no CLAUDE.md or CLAUDE.local.md is in that folder or above) |
| **Codex** | `~/.codex/AGENTS.md` | Symlink |
| **OpenCode** | `~/.config/opencode/AGENTS.md` | Symlink |
| **Freebuff** | `~/.AGENTS.md` | Symlink (Freebuff reads only the home dot-file, never `~/AGENTS.md`; created by bootstrap, not `sync.py`) |
| **Devin CLI** | `~/.config/devin/AGENTS.md` | Symlink (Devin does not walk up to `~/AGENTS.md`); created by bootstrap, not `sync.py` |
| **Cursor / Copilot** | (none) | No global file; use project `AGENTS.md` |

Projects inherit `~/AGENTS.md` from the home directory; keep project-specific rules in the repo root `AGENTS.md` without a symlink to the global file.

## Project-Level Symlinks

| Tool / Platform | Project Path | Target | Method | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **Universal Shim** | `.skills/<name>` | `~/dotfiles/skills/<name>` | Relative per-skill links inside a real `.skills/` directory | General discovery (primary onboarding output) |
| **Claude Code** | `.claude/skills` | `~/dotfiles/skills` | **Filtered copy** (see sync/SKILLS.md) | Materializes upstream skill links for sandboxed projects |
| **Cursor** | `.cursor/rules/master` | `~/dotfiles/skills` | Symlink | .mdc indexing |
| **VS Code / Copilot** | `.vscode/skills` | `~/dotfiles/skills` | Symlink | Copilot workspace settings |
| **Aider** | `.aider.conf.yml` | (Refers to AGENTS.md) | Config | Config-based |
| **Windsurf** | `.windsurfrules` | (Refers to AGENTS.md) | Shim file | Shim file |
| **Cline** | `.clinerules` | (Refers to AGENTS.md) | Shim file | Shim file |

**Note:** All project-level skill folders (`.skills/`, `.claude/skills/`, etc.) MUST be added to the project's `.gitignore` and `.cursorignore`.
Claude Desktop is sandboxed and cannot follow symlinks outside the workspace; use the filtered `rsync -aL` command in [sync/SKILLS.md](../sync/SKILLS.md) and re-copy when the shared skills tree changes.
The global directory of per-skill links (`~/.claude/skills/<name> → ~/dotfiles/skills/<name>`) is unaffected.

## Setup: Project `.skills` Link

When onboarding a project, use `sync.py --project` to create a real `.skills/` directory containing one relative link per shared skill.
This preserves the universal skill discovery path without a whole-store symlink.

### macOS / Linux

```bash
python3 ~/dotfiles/skills/sync/sync.py --project "$PWD"
```

### Windows PowerShell

```powershell
python "$HOME/dotfiles/skills/sync/sync.py" --project (Get-Location).Path
```

It preserves existing physical entries inside `.skills`, adds or repairs shared per-skill links, and converts an existing whole-store link only when it points to the old or current shared skill store.
Foreign whole-store links are preserved and reported as conflicts.
Global repair uses `python "$HOME/dotfiles/skills/sync/sync.py"`; append `--audit` for a check without writes.
Each OS uses its own home and interpreter.
