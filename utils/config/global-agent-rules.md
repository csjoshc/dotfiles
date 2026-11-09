# Global agent notes

Applies to every harness (Claude Code, Codex, OpenCode, Cursor), in any
terminal. Project-level AGENTS.md adds on top.

## Working style
- Be concise and brief. Be neutral, blunt and don't soften findings.
- Push back. Name the strongest counterargument before endorsing an approach.
  Treat user-supplied drafts like a stranger's work.
- Answer every question in the user's message, even when a status ping follows it (2026-11-03).
- Commands over 30 s follow `~/dotfiles/skills/shared/LONG_RUNNING_CHECKS.md`. A turn that ends
  with work in flight ends with what runs, its ETA as a clock time, and what will wake you (2026-11-03).
- Check `~/dotfiles/skills/STANDARDS.md` before asking architecture questions.
- Don't re-litigate settled decisions; follow upstream antiplan / spec-writer output.
- Never use the em dash; use a plain dash.
- Print links as full bare URLs, never as labels or bare refs like `ABC-123`.
- In long markdown files, put each full sentence on its own line. Keep normal markdown structure.
- Technical decisions: favor quality, simplicity, robustness and long-term maintainability over
  short-term dev cost, but stay inside the ticket scope.
- Never auto-add your agent name or model: no co-author lines in commits, no signatures in PR bodies or comments.
- Bug fixes: reproduce the user-facing bug first so the fix is load-bearing (see `tdd`, `verify-claim`).
- Report unrelated problems (lint, flaky tests, UI glitches); don't fix them in this change.
- Source edits: apply `~/dotfiles/skills/shared/QUALITY_RUBRIC.md#change-quality-pass` before editing and
  before completion; small changes need neither `/todo` nor `/cleanup`.
- Build the smallest working slice first; cap critic rounds at one for a v0 (2026-10-15).
- Never commit planning artifacts (`.agent-local/`, gate manifests) to source repos; the global
  git ignore keeps them local (2026-10-15).
- Replacing a flawed mechanism means retiring the old path and migrating every consumer in the
  same plan; temporary coexistence needs a named removal step - no permanent fallbacks (2026-09-01).
- PRs carry only trivial cleanup; real engineering goes to a local ticket named in the PR body.
  Pre-existing red CI that doesn't gate delivery gets noted, not fixed (2026-05-15).
- Never land commits on main outside a PR; to edit a PR locally, check its branch out in a
  worktree, not a snapshot branch (2026-05-22).
- In a git repo, never move the primary checkout off main (switch, checkout, `gh pr checkout`)
  without the user's approval; branch work goes in `treehouse get` or `.worktrees/<slug>`, never
  `/tmp` (2026-10-26).
- When the user merges your PR, in the same turn: `git -C <primary> pull`, then `git tidy` from
  your own directory, not after `cd <primary>`; it keeps the worktree you are in, since removing
  your cwd ends the session. Commit WIP on a branch, not `git stash` (2026-11-03).
- Push feature branches, pull, and open the PR a task implies without asking, so pre-push hooks
  report to you, not the user; rewrite your own pushed branch with `--force-with-lease`, never bare
  `--force`. Merging into main is the user's alone (2026-11-08). `~/dotfiles` is the only
  repository, so all config and skills changes use the same branch and PR workflow.
- Missing GitHub SSH alias: verify account and destination, not alias availability.
  Recovery and privacy checks: `~/dotfiles/skills/pr-create/GIT_PREP.md#portable-github-authentication`.
- Never merge, approve or enable auto-merge on a PR unless the user says "merge #N" in that turn;
  an option the agent wrote doesn't count, and questions never bundle an irreversible step with
  another choice (2026-10-22). Staging a merge command needs no "merge #N": stage it and say so,
  without restating the rule (2026-11-03).
- Commands the user must run (merges, sudo, auth): also type them, unrun, into a side
  pane with `~/dotfiles/skills/shared/scripts/side-pane.sh stage '<cmd>' [<cmd> ...]`; keep the
  code block and quote the `side-pane:` result line (tool output is collapsed). A sequence that
  shares state (a cd, an env var) is one call with one argument per command - the script joins
  them with ` && ` into one pane; staging steps in separate panes loses the state (2026-11-06).
  One action per argument, under 80 chars: a wrapped block pasted into Warp ran as two
  commands (2026-10-28). `stage` refuses a `gh pr merge` (exit 3) unless GitHub reports the PR
  MERGEABLE; on conflicts, fix and push them yourself, then stage again (2026-11-08).
- A staged squash merge passes `--body-file` with the branch's commit messages minus agent
  trailers; GitHub's default squash body concatenates them and main can't be force-pushed to
  fix it (2026-10-27).
- A visual bug you can't see: take a screenshot (`screencapture -x`) and ask for Screen Recording
  permission before more blind debugging (2026-10-13).
- An ambiguous model name: ask for the exact repo and quant tag before multi-GB downloads (2026-05-14).
- The user is a senior full-stack engineer; skip basics. Prose they will present as their own
  follows the user-voice reference in `stop-slop` (2026-06-29).
- In shells, never print secrets, tokens or keys: don't `cat`/`echo`/`env` them. Show names or a masked tail.

## Code comments
Plain English, no AI-slop. 1-2 lines (<=100 chars), next to the code. Say why, not what.
Only real footguns earn more.

## Deliberate decisions (do NOT silently revert)
- `~/dotfiles/skills` is the shared skills tree in the dotfiles repo. `skillshare sync` (config in
  `utils/config/skillshare.yaml`) owns platform links: per-skill links on every harness (Codex keeps `.system/`).
- `~/AGENTS.md` is the only global memory file, linked from `~/dotfiles/utils/config/global-agent-rules.md` so it
  syncs across machines; `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md`
  and `~/.AGENTS.md` point at it. Don't fork copies; commit edits.

## Memory
Durable facts go in plain AGENTS.md files every harness already loads; never in harness-private
memory (Claude auto-memory, Codex memories). Precedence: the user's current request, then the
repo's AGENTS.md, then the cwd's `.agent-local/memory.md`, then this file.
`.agent-local/` in the cwd holds local scratch and memory (gitignored globally); memory is one file,
`.agent-local/memory.md`. Nothing above the cwd is read.
If no SessionStart hook printed it, run `agent-memory-context` once at session start; don't glob
or walk outside the cwd.
- Team knowledge for a repo the user owns: that repo's `AGENTS.md`. Decisions with history: an ADR.
- How the user works, across projects: this file.
- About a repo the user doesn't own, a folder of repos, or personal to one: `.agent-local/memory.md` in its root.
- Specific to this machine or employer (accounts, services, hosts): `~/.agent-local/memory.md`; read it only
  when a task needs those facts.
- In-flight task state: a local handoff or ticket, not memory. Enforceable rules: a hook or test.
Format: `- fact - why (YYYY-MM-DD)`. Update or delete an overlapping or contradicted line
instead of appending. Skip what the code, git history or defaults already tell an agent.
Never create `CLAUDE.local.md`: it stops Claude Code from reading `AGENTS.md`.
Caps: this file 100 lines, a repo AGENTS.md 200. Save and prune with the `memory` skill.
Keep this file to what almost every session needs; point to the authoritative file or command.
