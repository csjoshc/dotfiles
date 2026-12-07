---
tags: [guards, cc-safety-net, harness]
---
# Command guards

## cc-safety-net

cc-safety-net blocks `rm -rf` on dangerous targets, `git reset --hard`, force pushes, `curl | bash` and reads of secret files.
It runs in every agent (`BOM.md#agent-status-and-hooks`).
It is static command analysis, not a sandbox.
Shell globs like `cat ~/.ssh/*` and runtime-built paths bypass it.
A blocked command tells the agent why.
Two rulebooks in `config/cc-safety-net/rules/` add commands only you run: `gh-gate` (`gh pr merge`, `gh pr review --approve`, `gh gist create`, `gh repo delete`) and `misc` (keychain reads that print a secret).
When one blocks real work, add a rule to `config/cc-safety-net/policy.json` or report upstream.

### Known false blocks

The built-in rule `secret.pattern.env-variant` takes a word that starts with `.env.` for a dotenv file (seen 2026-11-14).

| Blocked | Use instead |
|---|---|
| `yq '.env.TRUFFLEHOG_IMAGE' file.yml` | `yq '.["env"].TRUFFLEHOG_IMAGE' file.yml` |
| A `<<EOF` heredoc whose text holds the word `.env.` | `<<'EOF'`, the right delimiter for text anyway |

Release 2.9 stopped blocking the heredoc case, so `dt guard update` ends that one; the yq filter still blocks on 2.9.1 (checked 2026-12-03).

Its only switch turns the rule off for real files such as `.env.production` too, so it stays on.
`tests/bootstrap/secrets_gates_test.py` pins both cases and fails when upstream narrows the rule.

The built-in rule `secret.ext-pattern.key` treats any word ending in `.key` as a key file, which caught JavaScript property access in `av/` (`repo.key`, `event.key`, `lane.key`).
`config/cc-safety-net/policy.json` exempts those three basenames under `~/dotfiles` via `secret_protection.allow_paths` (`~/dotfiles/**/<name>`), keeping other `.key` files, paths outside `~/dotfiles` (including out-of-repo worktrees such as `treehouse`), and `deny_paths` blocked.

### When the guard cannot run

Claude Code and Devin run a tool call whose guard hook failed to start, for example with no `node` on the session's PATH.
The guard then checks nothing and the call still runs: a warning was chosen over a block (2026-11-14).
`skills/hooks/safety-check.sh` runs on SessionStart in both, tries the guard on a command it must block, and tells the session to warn you when it does not.
A guard that breaks mid-session is not noticed until the next session or `dt`.
Codex, OpenCode and OMP have no such check.

### Harness denies

Claude, OpenCode and Devin also deny their own file tools the secret stores (`~/.config/secrets`, `~/.config/sops`), so those hold when the guard is down.
They deny Freebuff's sign-in token, `~/.config/manicode/credentials.json`, the same way.

## Update and verify

The guard follows npm's `latest` tag, so a release is taken on purpose rather than on a pull.
`dt guard update` installs it when missing, moves it to the latest release, copies the rulebooks in again and proves the guard still blocks.
It exits non-zero when the new one does not, and the rig will still not stop a command in the meantime.

```sh
dt guard update                                 # latest guard, rulebooks re-synced, blocking proved
python3 harness/apply.py --check                # DRIFT means hooks need a refresh after a Node move
```

## Windows

Native Windows agents get no guard; see [Windows hooks and guards](./windows/hooks-guards.md).

*See also: [hooks](./hooks.md#merge-gate) · [dt](./dt.md)*
