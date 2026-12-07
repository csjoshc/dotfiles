---
tags: [decisions, skills, harness]
---
# Decisions: skills and harness

## DRY-002 - Work MCP servers repo-scoped, rendered by one writer (2026-11-08)

Work MCP servers lived in every user-scope config, so a personal repo paid ~2.5k tokens of MCP route index on each turn.

**Decision:** packs mark `"scope": "repo"`; `harness/repo_mcp.py` renders it into project-local MCP files for repos registered with `bootstrap.sh --add-repo` (since 2026-11, `dt repo add`).
A `~/.config/bootstrap/repos.d/` registry drives re-render when paths change.

Rejected: per-harness launcher (Devin has no config-dir override), committed project MCP files (team repos, machine paths), per-repo hand edits (stale after first path change).

Amended 2026-11-10: the cutover left both servers in `~/.cursor/mcp.json`, which Devin imports, so every Devin session still loaded them, and nothing reported it.
The same week a uv upgrade moved its index cache and the `uvx`-launched server failed offline in every harness.
`dt` now reports both through `repo_mcp.py --check` (the `packs` component): a repo-scoped name in a user-scope config, and a rendered command that is missing or launches through `uvx` or `npx`.
Claude Desktop and VS Code are left out of the first report: no project file is rendered for them, and the owner rarely uses MCP servers there.
A registered folder need not be a git repo, so a parent directory of repos that agents start in can be registered too.
Devin's OpenCode import is off (`devin.imports`): it read the V2 `mcp.servers` map as one server named `servers`.
Not checked: user-scope configs of pack profiles (a gateway `CLAUDE_CONFIG_DIR`), and `devin.imports` on WSL.

## DRY-012 - Skill links are per-skill, not whole-store (2026-11-02)

A harness skill root is real directories of per-skill links to `~/dotfiles/skills/<name>`.
A whole-store link hides native entries (Codex `.system/`) and cannot report conflicts.
`shared/` and `lib/` are not skills; consumers load helpers directly from `~/dotfiles/skills/shared/` and `lib/credential_exec.py`.
A helper sits outside a skill root because skillshare links per skill, and a GUI MCP bridge loads the helper by the absolute path in its descriptor.

## DRY-016 - skillshare links the skills tree; sync.py is gone (2026-11-08)

`sync.py` and `skill_sources.py` fanned per-skill links into every harness root and kept a pinned archify clone: about 900 lines of Python plus 800 of tests.
skillshare does the same from `config/skillshare.yaml`: `mode: merge` is one link per skill, native entries kept (Codex `.system/`, private links).
Pins are real copies recorded in `skills/.metadata.json`; `skillshare install` rehydrates one.
Skillshare's audit does not block bidi or zero-width characters (only CRITICAL tag payloads), so `utils/lib/skills.sh status` and `apply` refuse a pinned file holding them, before and after the rehydrate.
`utils/lib/skills.sh` is the one caller for bootstrap, `linux/lib/agents.sh` and `dt`.
No `--force` anywhere: a pin bump is `uninstall` then the audited `install`, in a PR.
Not replaced: per-consumer MCP reconciliation, `/sync hooks`, opencode rules (`harness/apply.py`).
Config is the file `config/skillshare.yaml`, not a `skillshare/` directory: skillshare reads `<cwd>/skillshare/config.yaml` as a project config and every call from the repo root failed.
Accepted: a rehydrate rewrites `installed_at` (one-line diff, discarded); `skillshare doctor` flags every `../shared/` reference, so nothing runs it.
Rejected: `skillshare init` (writes into every detected tool), `follow_source_links` for `.vendor`.
Amends DRY-012: per-skill links still hold; skillshare's merge mode is the same shape.

## Merge gate keeps reading command text; no shell parser (2026-11-14)

`skills/hooks/merge-gate.py` reads the command string, so text that only names a guarded command can block.
A spike put `shfmt --to-json` in front of the gate's own rules to see whether a real parse would end that.

- `shfmt` qualifies as a dependency: Homebrew and Ubuntu apt both ship it, versions 3.14.1 and 3.8.0 read 13,027 commands identically, and one read costs about 9 ms on the Mac.
- tree-sitter-bash does not: no Homebrew formula or apt package carries the grammar, and no hook interpreter has the bindings.
- The parser reproduced 803 of 805 verdicts the gate's tests record.
- On 12,546 real commands from cc-safety-net's log, judged as if on `main` in the primary checkout, it cleared 22 false blocks and added 20 blocks, mostly parse errors on nested text that is not shell.

**Decision:** keep the text gate.
The ref guard already refuses a merge or pull itself where a repo has it, which removed the most common false block.
About 15 false blocks in 12 days of logs remain, and a port only beats that after more work, for a rewrite of the gate and a new dependency on every machine.

The parse did find two calls the text gate let through, a quoted REST merge route and a bare push followed by a redirect; both are fixed in the gate.
Reopen when the false blocks pinned as expected failures in `skills/hooks/test_merge_gate.py` become frequent.

## Reply-gate follow-ups dropped (2026-11-24)

The reply gate (#375) left three gaps for a follow-up: Claude and Codex gate headless runs while OMP gates interactive sessions only, the notify hooks flag "done" on the first draft, and WSL applies no `reply` part, so the gate is Mac-only.

**Decision:** drop the follow-ups; no need has been reported since #375 merged.
The gaps stay as `skills/shared/HOOK_PRINCIPLES.md` (Reply gate registrations) names them.
Reopen when one of them costs a real session.

*See also: [decisions index](../decisions.md)*
