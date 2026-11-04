
# Skills sync

**Version:** 1.1.0

## Contents

- Windows and Mac use the same entry point
- Context
- Objectives
- Companion Files
- Execution Steps (discovery, shared-tree sync, symlink verification, project-level setup)
- Output Format
- Quick Reference

## Windows and Mac use the same entry point

The shared skills source is the `skills/` subtree of the dotfiles checkout. Set `REPO` to the checkout root; the default layout is `~/dotfiles`. Python and Git are the only sync prerequisites; no harness CLI or account is needed. Use Windows Python 3.12+ for junction detection (the Windows setup installs 3.13); Mac/Linux support Python 3.10+.
In PowerShell, set it with `$REPO = Join-Path $HOME 'dotfiles'`. In sh or zsh, set it with `REPO="$HOME/dotfiles"`.

| Action | Windows PowerShell | Mac/Linux shell |
|---|---|---|
| Audit | `python "$REPO/skills/sync/sync.py" --audit` | `python3 "$REPO/skills/sync/sync.py" --audit` |
| Repair | `python "$REPO/skills/sync/sync.py"` | `python3 "$REPO/skills/sync/sync.py"` |

The audit writes no log or configuration, performs no downloads, and exits nonzero for unresolved source, link or installed-harness permission problems. Repair installs pinned sources, repairs links, then verifies them. Missing harness parent directories are skipped; start/install a harness before syncing it. The `PLATFORMS` table in `sync.py` owns the harness paths.

Windows first tries directory symlinks, then local-volume junctions when symlink privileges are unavailable. Both refer to the same files, so edits are immediately visible through every linked harness. Every native skill root uses individual skill links, preserving physical overrides and private links. A foreign whole-store link requires deliberate reconciliation. Only stale links into the shared store are removed. Codex's existing `.system` remains reachable when converting a whole-store link to the current shared store.

Windows and WSL have separate homes. Run sync with the interpreter for the consuming OS; Windows clients receive Windows paths. Git checkout updates are separate from link repair. Sync provides discovery; sandbox access and each skill's runtime still depend on the consuming harness and machine. Native MCP projection is a separate Windows gap; running the current Mac MCP sync against Windows configs is not part of this skill-link flow.

The dotfiles BOM lists the native prerequisites and the same sync commands; no Windows installer or wrapper is required.

## Context

The dotfiles repo stores shared skills in its `skills/` subtree. This versioned subtree is the source for reusable agent behavior, tool definitions, and SOPs.

## Objectives

1. **Identify New Skills:** Scan the current working directory and common skill locations for any `.md` files that are NOT yet present in `$REPO/skills`.
2. **Ingest:** If a new shared skill is found, copy it to `$REPO/skills` after confirming with the user.
3. **Audit Symlinks:** Verify per-skill links to shared definitions in `$REPO/skills`, preserving native private entries.
4. **Propagate Removals (Audit Stale):** 
   - Identify broken symlinks in platform paths (pointing to deleted shared skills).
   - Identify files in "Local-only" platforms that have been deleted from the checkout's `skills/` tree.
   - Propose removal to keep all tools in sync with the authoritative state.

## Companion Files

Before running the sync audit, review these companion files for authoritative symlink mappings:

- **[shared/SYMLINK_MAP.md](../shared/SYMLINK_MAP.md)** — Table of global and project-level symlinks for each agent/IDE. Use this to set up or verify syncing.

## Execution Steps

### Step 0: Pinned upstream skills

The shared tree contains reusable definitions, including pinned upstream packages under `skills/.vendor/`.
Private pack skills stay in the pack and are linked only into approved native consumer roots.
Before any sync or project-link action, `sync.py` refuses external skill imports still present in the shared store.
Reconcile their permitted native readers, verify those readers, then obtain approval to remove the old shared imports and any disallowed consumer links.
Keep Codex personal-only and preserve native private links outside the shared store.

Run `python3 "$REPO/skills/sync/sync.py"` to install missing pinned sources before repairing harness links.
Run it with `--audit` for a read-only check that performs no clone, fetch or checkout.
Both commands fail with a nonzero exit when a source cannot be verified; platform repair stops until that source is resolved.

[`skill-sources.json`](skill-sources.json) records each upstream repository, full commit SHA and package path.
The installer clones into ignored `$REPO/skills/.vendor/<name>/`, checks out the pin detached, and creates an ignored `$REPO/skills/<name>` symlink to the package inside that clone.
For Archify, the package path is `archify`, so the skill link resolves to `.vendor/archify/archify/`.
Keep the manifest and installer tracked; keep upstream checkouts and their root skill links ignored.
This manifest replaces the former Archify bundle; the upstream Archify source replaces the vendored bundle.

An ordinary run uses the recorded pin, never upstream's latest branch.
To update, explicitly choose a new upstream commit, change the manifest through a PR, run sync and verify the skill.
The installer refuses dirty checkouts, conflicting directories, unexpected origins, and attached branches when a pin change would move them.
It also refuses a package holding zero-width, bidi-control or tag characters, in sync and audit alike, and removes the skill link so no harness loads it until the pin is reviewed.
The skills tree's own lint skips pinned packages, so this is their only hidden-Unicode scan.
Resolve local work before retrying; do not reset or delete it to make sync pass.
Removing a source requires removing its manifest entry, root skill link and corresponding per-skill harness links together.
Retain its ignored checkout until any local work is saved, then run sync to audit the remaining skills.

Tests: `python3 -I "$REPO/skills/sync/test_skill_sources.py"` uses real local Git repositories to exercise fresh installs, pin changes, read-only audits, hidden-Unicode refusal and protection of local work.

### Step 1: Discovery & Audit

- List all files in the current agent's local skill repository.
- Compare filenames and checksums against `$REPO/skills`.
- Report any "untracked" (new) skills or "stale" (removed from the shared tree but still local) skills.

### Step 2: Sync Shared Skills

- **New Skills:** Offer to add a missing shared skill to `$REPO/skills`; private definitions remain in their owning pack or native consumer root.
- **Stale Skills:** If a skill is missing from `$REPO/skills` but still exists in a local-only or non-symlinked folder, offer to `rm` it.
- **Broken Links:** If a symlink exists but its target in `$REPO/skills` is gone, offer to remove the broken link.

### Step 3: Symlink Verification (The Bridge)

For global symlinks, refer to [shared/SYMLINK_MAP.md](../shared/SYMLINK_MAP.md) for the complete list of paths to audit.

For each path:
1. Check whether it is a **symlink** (and where it points) or a **regular directory/file**
2. Expect a real native directory containing per-skill links; a whole-store symlink needs migration.
3. Reconcile shared definitions from `$REPO/skills`; preserve private definitions in approved native roots rather than moving them into the shared tree.

**Codex exception (per-skill symlinks):** `~/.codex/skills/` is a real directory containing per-skill symlinks because Codex installs system-managed skills under `.system/` (`imagegen`, `openai-docs`, `slides`, `spreadsheets`, etc.). Do NOT replace it with a single symlink to `$REPO/skills` — that shadows `.system` and `sync.py` must never `rmtree` it.

`sync/sync.py` uses per-skill links for every supported consumer.
Repair converts a whole-tree link only when it points to the checkout's `skills/` subtree, then adds or fixes shared skill links while preserving native entries and Codex's `.system/`.
A foreign root is a reconciliation blocker, not permission to replace it.

OMP reads skills from `~/.omp/agent/skills`. Shared skills are linked individually from `$REPO/skills`; OMP-local skills remain in place. Run `python3 "$REPO/skills/sync/sync.py" --audit` to inspect the path and `python3 "$REPO/skills/sync/sync.py"` to repair it.

Use the canonical sync command for Codex so the shared-tree ownership check runs before linking:

```bash
python3 "$REPO/skills/sync/sync.py"
```

If `.system/` is missing, open Codex Desktop or run the Codex CLI once — it reinstalls embedded system skills automatically.

### Step 4: Project-Level Link Setup

Refer to [shared/SYMLINK_MAP.md](../shared/SYMLINK_MAP.md) to determine:
- Whether the current project requires project-level symlinks
- Which symlinks to create (VS Code is recommended; others are optional)
- How to handle project-specific (non-synced) skills vs. master-synced skills

For universal project discovery, run `sync.py --project` from the project root.
It creates a real `.skills/` directory with relative links for shared skills, preserving local entries and converting only a whole-store link to the current shared store.
Do not create a whole-store `.skills` symlink.

**Claude Code (project-level) — copy, not symlink:** Claude Desktop is sandboxed and cannot follow symlinks outside the workspace. Use the filtered copy below instead of a symlink (about 2 MB; a plain `cp -r` drags in `.git`, eval runs and mirrors, over 30 MB).

```bash
python3 "$REPO/skills/sync/sync.py" --audit &&
  rsync -aL --exclude='.git' --exclude='.vendor' --exclude='.backup' --exclude='synced' --exclude='.trash' --exclude='__pycache__' --exclude='evals/runs' --exclude='*.log' --exclude='/master' "$REPO/skills/" .claude/skills/
```

Run it from the project root.
During sync, compare the managed copies against `$REPO/skills`; remove stale copies only with approval, preserving project-private content.
Global `~/.claude/skills` remains a separate directory of per-skill links.
`-L` materializes upstream skill links inside the sandboxed project copy; excluding `.vendor` keeps the upstream repository and Git metadata out.

For VS Code workspaces specifically:
- Global Copilot skills are available via native `~/.copilot/skills`; `~/.vscode/skills` is not a native personal discovery root.
- Project-level `.vscode/skills` can provide local overrides or discovery
- Use `.vscode/settings.json` to prioritize: `"github.copilot.advanced": { "instructionsPath": ".vscode/skills" }`

## Output Format

Always provide a **Sync Status Report** table with the following structure:

| Agent / Platform | Global Status | Project Status | Notes |
| :--- | :--- | :--- | :--- |
| Cursor | Synced / Out of Sync / Missing | Setup / Missing / N/A | Refer to shared/SYMLINK_MAP.md |
| Claude Code | Synced / Out of Sync / Missing | Setup / Stale / Missing / N/A | Project-level uses `cp -r` (not symlink) |
| Codex | Synced / Out of Sync / Missing | N/A | Global `~/.codex/skills` is a real directory with per-skill links and native `.system` content |
| VS Code | Synced / Out of Sync / Missing | Setup / Missing / N/A | Project-level discovery recommended |
| *[Others]* | Synced / Out of Sync / Missing | Setup / Missing / N/A | See shared/SYMLINK_MAP.md |

Add a **Stale/Broken Links** section below if any removals are required to propagate state from the shared skills tree.

## Permissions column

The audit's Permissions column says whether a tool can read the shared skills path without asking.

| Value | Meaning |
|---|---|
| OK | Nothing to configure (workspace trust), or the allow rule is present. |
| Missing | opencode only: no allow rule for `~/dotfiles/skills`. A repair run adds one. |
| Unmanaged | Codex: no managed config exists. Nothing is written, and it is not a failure. |

opencode v2 takes a `permissions` rule array in `~/.config/opencode/opencode.json`.
The repair adds two rules and leaves every other key and the file mode alone:

```json
{ "action": "external_directory", "resource": "~/dotfiles/skills/*", "effect": "allow" }
{ "action": "read", "resource": "~/dotfiles/skills/*", "effect": "allow" }
```

`*` also matches `/`, so one rule covers the whole tree.
The older `permission.external_directory` object is still recognised by the audit.
Without the rules, an `ask` default rejects the read in a non-interactive `opencode run`, which was seen in a test.
`test_sync_permissions.py` covers the audit and repair.

## Quick Reference

For detailed setup instructions and platform-specific paths:
- **Setting up symlinks** → See [shared/SYMLINK_MAP.md](../shared/SYMLINK_MAP.md)
