# Parallel work with git worktrees

## Contents

- Why
- Onboarding checklist (what to write into the repo)
- Operator playbook (any coding harness)
- Local state and build output
- Subagent rules
- Harness hooks (optional; prefer native when present)
- Anti-patterns
- Cleanup

---

## Why

Multiple agent sessions (or a parent + write subagents) that share **one working tree** fight over `HEAD`. A `git checkout` / `git switch` in one session moves the branch for every other session rooted in that directory. Uncommitted edits collide; smoke-test pins flip; reviews target the wrong branch.

**Linked git worktrees** give each concurrent branch its own directory while sharing object storage. That is the portable isolation model across Cursor, Claude Code, Codex, and plain terminals.

**No "quick task" exception.** A single `git checkout` / `git switch` / `git reset --hard` in the shared primary checkout is exactly as disruptive whether the task behind it is large or small — it still moves `HEAD` for every other session rooted there. "It's just a quick fix" or "one-off corrective branch" is not a reason to skip a worktree. If a task needs a different branch checked out, even briefly, cut a worktree for it.

---

## Onboarding checklist (what to write into the repo)

During `/onboard`, ensure:

1. **`.gitignore`** contains `.worktrees/` (prefer that name; if `worktrees/` already exists and is ignored, keep it).
2. **`AGENTS.md`** includes the block below (merge/dedupe; do not duplicate).
3. Do **not** create worktrees during onboarding unless the user asks — only the ignore + agent rules.

### AGENTS.md block (copy verbatim when missing)

```markdown
## Parallel work (git worktrees)

- **Do not** run two write agents in the same working tree. `git checkout` / `git switch` in one session moves `HEAD` for every session sharing that directory.
- Prefer one linked worktree per concurrent branch under `.worktrees/<slug>/` (must be gitignored), or a `treehouse get` lease.
- The primary checkout stays on `main`: never switch, checkout or `gh pr checkout` it off `main` without the user's approval.
- Bind each write session's cwd / workspace root to its worktree path — not the primary checkout.
- Write subagents must receive an absolute worktree path and must not `checkout` / `switch` in the parent tree. Read-only explore/review may share the parent tree.
- **No exception for quick, one-off, or corrective tasks.** A single `git checkout`/`git switch`/`git reset --hard` in the shared primary checkout is exactly as disruptive whether the task is large or small. If a task needs a different branch checked out, even briefly, cut a worktree for it.
- Prefer harness-native isolation when already present; otherwise `git worktree add`. Full playbook: skill companion `onboard/WORKTREES.md` (or repo docs that mirror it).
- `.agent-local/` is per checkout: handoffs, tickets, plans and `memory.md` belong in the primary checkout, and a worktree's copy dies with it (`git tidy` keeps such a worktree and names the files). The notes vault resolves through the primary's link (`notes-store-check`). Details: `onboard/WORKTREES.md`, "Local state and build output".
- `/todo` waves give each ticket its own worktree, cut by the orchestrator from the feature branch tip; once spec has written them, only the orchestrator writes the plan and tickets in `.agent-local/`, and builders commit on their own branch and report back. Harness subagent isolation is not relied on (`onboard/WORKTREES.md`, Subagent rules).
```

Verify ignore before any later `git worktree add`:

```bash
git check-ignore -q .worktrees || git check-ignore -q worktrees
```

If neither is ignored, add `.worktrees/` to `.gitignore` and commit before creating trees.

---

## Operator playbook (any coding harness)

### Layout

```text
<repo>/                         # primary checkout — stay on main / stable
└── .worktrees/
    ├── fix-issue-9/            # session A — branch fix/issue-9
    ├── fix-issue-10/           # session B — branch fix/issue-10
    └── fix-issue-11/           # session C — branch fix/issue-11
```

### Create

From the primary checkout:

```bash
mkdir -p .worktrees
git worktree add .worktrees/<slug> -b <branch> <base>   # new branch
# or attach existing remote/local branch:
git worktree add .worktrees/<slug> <branch>
```

`<slug>` should match the branch purpose (e.g. `fix-docker-build-target`). `<base>` is usually `main`.

### Bind the session

Point **that** agent session’s working directory / workspace root at the worktree path — not at the primary checkout. How:

| Harness | Typical bind |
|---------|----------------|
| Cursor | Open folder / `move_agent_to_root` (or equivalent) to the worktree path |
| Claude Code / CLI | `cd` into the worktree (or start the session there) |
| Codex / other | Set cwd / open the worktree directory as the project root |
| Plain terminal | `cd .worktrees/<slug>` |

Two write sessions both rooted at `<repo>/` will still collide even if worktrees exist unused.

Where `herdr-worktree` is on PATH, run `herdr-worktree <path>` after claiming a worktree so Herdr's sidebar shows it; a subagent, or an orchestrator cutting one for a builder, adds `--extra`, and `--release <path>` or `--clear` drops it (a no-op outside Herdr).
The claim also picks what the review chord (Cmd+Shift+V) opens reviewr on: the pane's first claim, else its cwd, which for a session bound only by `cd` is the primary on `main`.

### Keep primary clean

- Primary checkout stays on `main` (or one declared integration branch); never switch, checkout or `gh pr checkout` it off that branch without the user's approval.
- Feature / fix / experiment work happens only inside `.worktrees/<slug>/` or a `treehouse get` lease.
- Merge or rebase into the integration branch **after** each worktree branch is ready; resolve conflicts intentionally.

### List / remove

```bash
git worktree list
git worktree remove .worktrees/<slug>    # after branch merged or abandoned
git worktree prune                       # if directory was deleted out-of-band
```

---

## Local state and build output

A worktree checks out tracked files only; everything ignored is per checkout, and each worktree tool treats it differently.
The tool behavior below comes from one-off runs on 2026-11-03 (git, treehouse, uv, node, pytest, Claude Code 2.1.318); recheck it after upgrading one of them.
`tests/bootstrap/worktree_state_test.py` checks `notes-store-check` inside a real treehouse slot.

| State | Examples | Home |
|---|---|---|
| Outlives the branch | `memory.md`, `tickets/`, `plan/`, `handoff/` | the primary checkout's `.agent-local/` |
| Notes | the vault | one `.agent-local/notes` link in the primary; `notes-store-check` prints the vault from any worktree |
| Session scratch | `logs/`, `reviews/`, PR-body drafts; a `/todo` builder's TOQ (`tickets/tdd/`), logs and `reviews/<id>-report.md` | the worktree; it goes when the worktree goes |
| Build output | `.venv`, `node_modules` | the worktree, built there |

### Agent state

- Run `/spec`, `/todo`, `ticket-review` and memory saves from the primary checkout.
  `agent-memory-context` prints only the cwd's `memory.md`, so a session started inside a worktree starts without the primary's memory (checked 2026-11-07); start at the primary and claim the worktree, or read `<primary>/.agent-local/memory.md`.
  The `handoff` skill writes to the primary from a worktree and moves the session's tickets and plan files there; for anything left behind, `git tidy` keeps the worktree and names the files.
  `git tidy` also keeps a worktree whose `.agent-local/notes` is a real directory: merge that copy into the vault.
- A `/todo` orchestrator copies each builder's report into the drive's plan folder in the primary before it removes the builder's worktree.
  `git tidy` treats a worktree's `.agent-local/tickets/tdd/` as scratch: TOQ files alone do not make it keep the worktree, while a file anywhere else under `tickets/` still does.
- `git worktree remove` (without `--force`) and `git clean -xdf` delete ignored files, so nothing under a worktree's `.agent-local/` survives them.
  Both remove the notes link and leave the vault.
- Do not list `.agent-local/` entries in `.worktreeinclude`.
  treehouse seeds a symlink as a text file holding its target; Claude Code skips the symlink and copies `memory.md` into a copy that drifts from the primary's (observed with Claude Code 2.1.318).
- `treehouse return` removes only the files it seeded: other ignored files stay in the slot for the next lease, and `treehouse prune` lists such a slot as stale, not dirty, so `--yes` would take it.
- Never run `rm -rf .agent-local/notes/` with the trailing slash: on macOS it deletes the vault folder itself and leaves the link dangling (observed 2026-11-03).

### Build output

- Each worktree builds its own: `uv run` creates `.venv` in the worktree it runs in, from uv's shared cache.
- Node resolves `node_modules` up through parent folders.
  A worktree under the repo (`.worktrees/`, `.claude/worktrees/`) with no install of its own silently uses the primary's installed packages.
  Install in the worktree, or use an out-of-repo worktree (treehouse), where a missing install fails with `MODULE_NOT_FOUND`.
- With the primary's venv activated, `pytest` and other entry points run from it, and a src-layout editable install imports the primary's source (observed); use `uv run` from the worktree.
- pytest started in the primary collects no tests inside nested worktrees, because its default `norecursedirs` skips dot-directories.
  Other tools that glob from the primary may not; check before adding one.

---

## Subagent rules

| Kind of subagent | Isolation |
|------------------|-----------|
| **Write / implement / commit** | Own worktree (absolute path in the prompt). Ban `git checkout` / `git switch` / `git worktree add` against the **parent** tree. |
| **`/todo` builder** | Own worktree, cut by the orchestrator from the feature branch tip with `git worktree add -b <ticket-branch> <path> <feature-tip>`. Commits on its own branch and never edits tickets or the plan; the orchestrator records Stage from its report. |
| **Read-only explore / review** | Shared tree is fine; no branch changes. |
| **Harness-native isolated runner** | Prefer it when available (see below); do not also `checkout` in the parent. |

Parent prompt must include:

- Absolute worktree path as cwd for all edits and git commands
- Branch name already checked out in that worktree
- Explicit: do not change branches in `<primary-repo-path>`

---

## Harness hooks (optional; prefer native when present)

Portable baseline is always `git worktree add` + bind session cwd.

If the harness already provides isolation, **use it instead of nesting another worktree inside an isolated workspace**:

- Detect existing isolation first (`git rev-parse --git-dir` vs `--git-common-dir`; linked worktree when they differ and you are not in a submodule).
- Cursor: workspace-root move tools; Task runners that create per-agent worktrees.
- Claude Code / other: documented worktree or sandbox flags when present.

Never invent a second worktree manager when the platform already owns one.

Harness isolation can fail to isolate, so run the detection check above before a write.
On 2026-11-04 a Cursor `best-of-n-runner` launched from the Task tool ran in the primary checkout on main; it created no worktree, and its writes into the primary's `.agent-local/` succeeded.
Claude Code bases a subagent worktree only on the default branch or the session's HEAD: its `worktree.baseRef` setting is `fresh` (`origin/<default-branch>`, the default) or `head` (checked in 2.1.318).
So `/todo` builders do not rely on harness isolation; the orchestrator cuts each builder's worktree (Subagent rules).

---

## Anti-patterns

| Anti-pattern | Effect |
|--------------|--------|
| Two write agents in the same directory | Branch flip / dirty-tree races |
| Subagent `git checkout` in the parent repo | Parent + sibling sessions jump branches |
| "It's just a quick fix" branch/checkout in the primary tree | Same collision risk as any other write session; the rationalization doesn't reduce the blast radius |
| Worktree dir not gitignored | Accidental tracking of nested checkouts |
| Feature work parked on primary `main` checkout | Every new session inherits the wrong branch |
| Creating a worktree inside an already-linked worktree | Nested isolation; harness confusion |
| Parallel write agents on overlapping files without a merge plan | Silent conflict debt |

---

## Cleanup

When the user merges your PR, in the same turn: `git -C <primary> pull`, then `git tidy` from your own directory, not after `cd <primary>`; it keeps the worktree you are in, since removing your cwd ends the session.
Commit WIP on a branch, not `git stash`.

When a branch is merged or abandoned:

1. Ensure no agent session still has that worktree as cwd.
2. Move durable `.agent-local/` files (handoff, tickets, plan, `memory.md`) to the primary checkout; `git tidy` will not remove a worktree that still holds them.
3. `git worktree remove .worktrees/<slug>`, or `treehouse return` for a lease.
4. Delete the remote branch if policy says so (`gh` / `git push --delete`).
