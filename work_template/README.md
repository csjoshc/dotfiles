# Pack template

A skeleton for a private pack: the repo that holds your employer- or account-specific setup, so the shared dotfiles repo never names it.
A pack has no code to write.
Its folder layout is the contract.
`bootstrap.sh` links shared drop-ins; private skills and native MCP bindings are reconciled per approved consumer.
The dependency points one way: the pack plugs into bootstrap, and bootstrap never lists, names or fetches it.

## Use it

1. Copy this folder to a new private repo and name it in lowercase, for example `acme-pack`.
2. Replace the example files with your own (table below).
3. From `~/dotfiles` run `./bootstrap.sh --add-pack ~/acme-pack --dry-run`, then without `--dry-run`.
   Add `--order 35` to change where it sorts; the default is 50.
4. Reconcile one consumer using [the credential contract](../docs/secrets-summary.md).
   Credential access must work on macOS and WSL without Keychain; `./bootstrap.sh --secrets` maintains private-file fallbacks, not encrypted storage.

Every later `./bootstrap.sh` re-installs the registered shared drop-ins and reports private skill definitions for native reconciliation.
`dt` shows the packs and their link health.
`./bootstrap.sh --remove-pack acme-pack` unregisters it and removes the links it made.

## What each file does

`NN` is the pack's order number and `<pack>` its folder name.

| File | Goes to | Holds |
|---|---|---|
| `Brewfile` | `brew bundle` | tools only this pack needs |
| `skills/<name>/SKILL.md` | approved native consumer roots, reconciled individually | private definitions; never imported into `~/dotfiles/skills` |
| `shell/*.zsh` | `~/.zshrc.d/NN-<pack>-<file>` | launcher functions, PATH additions |
| `secrets/*.example` | `~/.config/secrets/templates.d/NN-<pack>-<file>` | secret names, no values; `*personal.env.example` targets personal.env, all other filenames target work.env |
| `mcp/*.json` | `~/.secrets/mcp.d/NN-<pack>-<file>` | MCP servers, tokens as `${NAME}` placeholders with `credentialSource: "work"` or `"personal"`; `"scope": "repo"` keeps a server out of every user-scope config and renders it into the repos registered with `--add-repo` (Rules) |
| `harness/profiles.json` | `~/.config/bootstrap/harness.d/NN-<pack>-<file>` | agent profiles the pack launches, e.g. `{"claude": ["~/.g-claude"], "omp": ["~/.omp/profiles/work/agent"]}`; `harness/` adds its gate and status keys there, never the pack's model config |
| `git/gitconfig.local.example` | copied to `~/.gitconfig.local` if missing | name, email, per-account includes |
| `wezterm/local.lua` | `~/.config/wezterm/local.lua` if nothing is there | terminal overrides |
| `obsidian/<path>` | `<vault>/.obsidian/<path>` when a vault is seeded (BOM.md), over the base file | Obsidian overrides; the example makes obsidian-git commit without pushing |
| `BOM.md` | read by an agent after the base `BOM.md` | the pack's own facts: extra tools, links, overlays, secret names |
| `pack.sh` (optional) | run last, gets `--dry-run` | anything the layout cannot express |

`pack.sh` runs with `BOOTSTRAP_DIR`, `PACK_DIR`, `PACK_NAME` and `PACK_ORDER` set.

## Rules

- Bootstrap never overwrites a real file a pack's link would replace; it reports `SKIP` and leaves it.
- A legacy shared-store link into the pack blocks installation without deleting it.
  Verify its permitted native readers, then approve retirement of the shared import and any disallowed consumer links before retrying.
- A link the pack no longer provides (renamed or deleted file) is removed on the next run. Only symlinks that point into the pack are touched.
- Two packs naming the same secret in the same source: the lower order wins, and that source's base wins over both.
  The base declares no names; a pack's `secrets/*.example` overlay owns its names, `*personal.env.example` targeting personal and everything else work.
- Identity is first come: the first pack to run writes `~/.gitconfig.local`, and no pack replaces it.
- Repo-scoped servers: a `"scope": "repo"` definition loads only inside a registered repo, so a personal checkout never sees work tools and no launcher has to carry them.
  `./bootstrap.sh --add-repo <dir>` registers a git repo, or a folder agents start in (link in `~/.config/bootstrap/repos.d/`); every run then renders the pack's repo-scoped servers into that repo's `.mcp.json` (Claude Code and OMP), `.devin/mcp_config.local.json` and `opencode.json`, and lists those paths in the repo's git exclude file.
  Only the store's server names are touched, a file the repo tracks is skipped, and `--remove-repo <dir>` takes the entries out again.
  Claude Code asks once per repo to trust its `.mcp.json`.
- It never prints a secret value.
  Keep values outside the pack; existing file-backed readers use `~/.config/secrets/work.env` or `~/.config/secrets/personal.env`, mode 600.
  Existing value lines stay intact; onboarding reports misplaced names for the owner to reconcile privately, verify, then remove from the old file by hand.
  Consumers load only named variables via `~/dotfiles/skills/shared/credential_exec.py`, as in `shell/example.zsh`; never source either file into a global shell.
  There is no fallback between sources.
- Keep the pack's own repo private.
  Names of services, hosts and accounts belong here and never in `~/dotfiles`.
