# Pack template

A skeleton for a private pack: the repo that holds your employer- or account-specific setup, so the shared dotfiles repo never names it.
A pack has no code to write.
Its folder layout is the contract.
`bootstrap.sh` links shared drop-ins; private skills and native MCP bindings are reconciled per approved consumer.
The dependency points one way: the pack plugs into bootstrap, and bootstrap never lists, names or fetches it.

## Use it

1. Copy this folder to a new private repo and name it in lowercase, for example `acme-pack`.
2. Replace the example files with your own (table below).
3. Run `dt pack add ~/acme-pack --dry-run`, then without `--dry-run`; it registers the pack, then reruns the full setup.
   Add `--order 35` to change where it sorts; the default is 50.
4. Reconcile one consumer using [the credential contract](../docs/secrets-summary.md).
   Credential access must work on macOS and WSL without Keychain; a pack declares no secret names, and the owner adds a binding in `~/.config/secrets/bindings.toml` per tool.

Every later `dt setup` re-installs the registered shared drop-ins and reports private skill definitions for native reconciliation.
`dt` shows the packs and their link health.
`dt pack remove acme-pack` unregisters it and removes the links it made.

## Gates

The template carries the gate configuration; it does not activate it.
A hook is active only after it is installed and only when the tool it names exists in the consuming repo.
Copied is not active.

One prerequisite: the gate scripts, found through environment variables (the bootstrap line).
`GATE_TOOLS` is the consuming repo's `lib/tools`, holding `coupling.py`, `import_closure.py`, `contention.py`, `complexity_ratchet.py`, `tdd.py` and `cost_guard.sh` (symlink or copy the last two from `skills/` if that is where they live).
`GATE_BUDGET` is its `suite-budget.toml` and `GATE_SUITE` its `tests/run.sh`.
A hook whose tool is absent prints `SKIP <id>: <path> is not in this repo` and exits 0, so a fresh repo installs this file before its tools land and is never blocked by a gate it does not carry.

### Try only the scoped push gate

Run from the consuming repository root after copying the gate kit below.
Review `work_template/git/hooks/pre-push` and inspect `git rev-parse --git-path hooks/pre-push` first.
Use this recipe only in a plain checkout with the default local hooks directory.
It leaves other hooks and Git configuration alone.
An existing hook, a linked worktree or a custom hooks path needs manual integration.

Export `GATE_TOOLS=$PWD/lib/tools` in the shell used for pushes and leave `GATE_SUITE` unset.
This enables only the push gate.
A missing push gate warns and skips.
With the kit present, a commit without current evidence needs a successful run of its affected tests or the push fails.
The other checks in the table below stay inactive until you configure them separately.

Install the reviewed copy in one step after preparing its contents and mode.
The final link refuses to replace an existing file.

```sh
(
  set -eu
  hook=$(git rev-parse --git-path hooks/pre-push)
  if [ "$hook" != .git/hooks/pre-push ] || [ -L .git/hooks ] || [ -e "$hook" ] || [ -L "$hook" ]; then
    echo "Refusing to install at $hook" >&2
    exit 1
  fi
  mkdir -p .git/hooks
  tmp=$(mktemp .git/hooks/template.XXXXXX)
  trap 'rm -f "$tmp"' EXIT
  cp work_template/git/hooks/pre-push "$tmp"
  chmod 755 "$tmp"
  ln "$tmp" "$hook"
)
```

To undo a successful install, first check that the copy still matches.
If the hook has changed, inspect the differences before removing anything.

```sh
(
  set -eu
  hook=$(git rev-parse --git-path hooks/pre-push)
  test "$hook" = .git/hooks/pre-push
  test ! -L .git/hooks
  test ! -L "$hook"
  if [ -e "$hook" ]; then
    cmp work_template/git/hooks/pre-push "$hook"
    rm "$hook"
  fi
)
```

### Additional checks

To add the pre-commit checks, merge `work_template/pre-commit.yaml` into your pre-commit configuration and run `pre-commit install --hook-type pre-commit --hook-type pre-push`.
This delegates hook management to pre-commit.
Use its uninstall command before undoing a standalone hook installation.
Set `GATE_BUDGET` to a tracked file in the consuming repo and opt in to the full suite separately.
Use a version of `tdd.py` with `budget --pushed`. Work keys also require `$GATE_TOOLS/impact.py work --tree REV`.
The separate coupling hook targets folder mode. Package-mode repos need the package gate instead.

| Gate | Hook | Activates when |
|---|---|---|
| coupling | pre-commit | `$GATE_TOOLS/coupling.py` exists |
| coupling against origin/main | pre-push | the same tool exists and `origin/main` is fetched |
| import closure | pre-commit | `$GATE_TOOLS/import_closure.py` exists |
| contention | pre-commit, on `hub-budget.toml` | `$GATE_TOOLS/contention.py` exists |
| complexity ratchet | pre-commit | `$GATE_TOOLS/complexity_ratchet.py` exists |
| suite budget | pre-push | `$GATE_TOOLS/tdd.py` exists and `GATE_BUDGET` is set |
| cost guard | git pre-push | `$GATE_TOOLS/cost_guard.sh` and an executable `$GATE_SUITE` exist |
| push gate | git pre-push | `$GATE_TOOLS/push_gate.py` exists |

The cost guard is the owner-token brake on the full suite: `$GATE_SUITE --strict` runs only with `DT_FULL_SUITE_OK=1` in the environment, and is refused with exit 2 without it.
The token is never read from a repo file, so a branch cannot self-authorize.
This is friction and an audit trail, not a sandbox: an agent can export the token.
Every attempt appends one line to `.agent-local/logs/cost-guard.log`.

The git `pre-push` stub runs the cost guard around the suite, then the push gate.
A missing gate warns and the push continues; a missing cost guard means the suite is not run at all rather than run unguarded.
A repo that does not want the suite on push drops that block from the stub, or leaves `GATE_SUITE` unset.
A `wip/<slug>` ref publishes work in progress for another machine or session to resume, and the push checks skip it with a warning naming the ref: the push gate exempts wip refs itself, and `wip_guard.py` wraps the coupling-against and suite-budget pre-push entries to match.
Publish one when stopping with `git push origin HEAD:refs/heads/wip/<slug>`, so the only copy of unfinished work is never stranded on one machine.
The exemption is push-only: merging that content still requires its full evidence, whatever the branch is called.
Records do not travel between machines, so the receiving machine fetches the wip ref, cuts a worktree from it, and warms its own records with a scoped run before editing.

## The gate kit

`lib/tools` also vendors the copy-alone gate kit: `impact.py` with `unified.py`, `longrun.sh` with `gate_lock.py`, `push_gate.py`, and `wip_guard.py`.
Copy those files into the consuming repo's `lib/tools` and the kit runs there with no checkout of this repo at run time: each packet loads only its siblings or the standard library.
Copy `lib/tools/test-impact.example.toml` to `test-impact.toml` at the repo root (or alone in a direct subdirectory) and adjust its unit glob and commands.
A passing unit's reads are recorded under the repo's git directory, so a later run selects only the units a change reaches, and the push gate passes a commit exactly when no unit is stale for it (see the Gates table for the push gate row).
`lib/tools/known-failures.toml` is the empty example of the push gate's failure list: it excuses nothing until an entry is added.
An entry is a `[[failure]]` table with exactly `kind` (`test`, or `missing_prereq` for one unit's exact name), `match`, `why`, `follow_up` and a `review_by` date at most 30 days ahead.
`tests/template_gates_test.py` proves the kit alone in a scratch repo (impact selection, push-gate pass and stale-refuse, a moved library file) and checks every vendored copy byte against its source packet.
When the source packets change, re-copy them over the vendored files and run that test: a drifted copy fails it by name.

## What each file does

`NN` is the pack's order number and `<pack>` its folder name.

| File | Goes to | Holds |
|---|---|---|
| `Brewfile` | `brew bundle` | tools only this pack needs |
| `skills/<name>/SKILL.md` | approved native consumer roots, reconciled individually | private definitions; never imported into `~/dotfiles/skills` |
| `shell/*.zsh` | `~/.zshrc.d/NN-<pack>-<file>` | launcher functions, PATH additions (`merge-queue.zsh` wraps `dt merge-queue plan`) |
| `mcp/*.json` | `~/.secrets/mcp.d/NN-<pack>-<file>` | MCP servers, tokens as `${NAME}` placeholders with `credentialSource: "work"` or `"personal"`; `"scope": "repo"` keeps a server out of every user-scope config and renders it into the repos registered with `dt repo add` (Rules) |
| `harness/profiles.json` | `~/.config/bootstrap/harness.d/NN-<pack>-<file>` | agent profiles the pack launches, e.g. `{"claude": ["~/.g-claude"], "omp": ["~/.omp/profiles/work/agent"]}`; `harness/` adds its gate and status keys there, never the pack's model config |
| `git/gitconfig.local.example` | copied to `~/.gitconfig.local` if missing | name, email, per-account includes |
| `git/hooks/pre-push` | copied to `.git/hooks/pre-push` | the cost guard around the full suite, then the push gate; see Gates |
| `lib/tools/cost_guard.sh` | the consuming repo's `lib/tools` | the owner-token brake the git pre-push stub calls |
| `lib/tools/impact.py`, `unified.py`, `longrun.sh`, `gate_lock.py`, `push_gate.py`, `wip_guard.py` | the consuming repo's `lib/tools` | the vendored gate kit (`wip_guard.py` skips wrapped hooks for `wip/` refs); see The gate kit and Gates |
| `lib/tools/test-impact.example.toml` | copied to `test-impact.toml` | the example test-impact config the kit reads |
| `lib/tools/known-failures.toml` | the consuming repo's `lib/tools` | the empty example of the push gate's failure list; see The gate kit |
| `pre-commit.yaml` | copied to `.pre-commit-config.yaml` | the local gate hooks; see Gates |
| `wezterm/local.lua` | `~/.config/wezterm/local.lua` if nothing is there | terminal overrides |
| `obsidian/<path>` | `<vault>/.obsidian/<path>` when a vault is seeded (BOM.md), over the base file | Obsidian overrides; the example makes obsidian-git commit without pushing |
| `BOM.md` | read by an agent after the base `BOM.md` | the pack's own facts: extra tools, links, overlays, secret names |
| `pack.sh` (optional) | run last, gets `--dry-run` | anything the layout cannot express |
| `tests/example_tool_test.py` | stays in the pack repo, never linked | example test of the credential launcher in `shell/example.zsh`; replace or delete it with the other examples |

`pack.sh` runs with `BOOTSTRAP_DIR`, `PACK_DIR`, `PACK_NAME` and `PACK_ORDER` set.

`merge-queue` in the shell plans and validates a batch of open pull requests with `dt merge-queue plan` and only prints pinned merge commands for clean passes.
The owner merges.

## Rules

- Bootstrap never overwrites a real file a pack's link would replace; it reports `SKIP` and leaves it.
- A legacy shared-store link into the pack blocks installation without deleting it.
  Verify its permitted native readers, then approve retirement of the shared import and any disallowed consumer links before retrying.
- A link the pack no longer provides (renamed or deleted file) is removed on the next run. Only symlinks that point into the pack are touched.
- Identity is first come: the first pack to run writes `~/.gitconfig.local`, and no pack replaces it.
- Repo-scoped servers: a `"scope": "repo"` definition loads only inside a registered repo, so a personal checkout never sees work tools and no launcher has to carry them.
  `dt repo add <dir>` registers a git repo, or a folder agents start in (link in `~/.config/bootstrap/repos.d/`); every run then renders the pack's repo-scoped servers into that repo's `.mcp.json` (Claude Code and OMP), `.devin/mcp_config.local.json` and `opencode.json`, and lists those paths in the repo's git exclude file.
  Only the store's server names are touched, a file the repo tracks is skipped, and `dt repo remove <dir>` takes the entries out again.
  Claude Code asks once per repo to trust its `.mcp.json`.
- It never prints a secret value.
  Keep values outside the pack; existing file-backed readers use `~/.config/secrets/work.env` or `~/.config/secrets/personal.env`, mode 600.
  Existing value lines stay intact; onboarding reports misplaced names for the owner to reconcile privately, verify, then remove from the old file by hand.
  Consumers load only named variables via `~/dotfiles/lib/credential_exec.py`, as in `shell/example.zsh`; never source either file into a global shell.
  There is no fallback between sources.
- Keep the pack's own repo private.
  Names of services, hosts and accounts belong here and never in `~/dotfiles`.
