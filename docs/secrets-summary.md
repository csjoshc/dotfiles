---
tags: [secrets, credentials]
---
# Secrets overview

Reconcile one consumer end to end, then repeat per installed harness.
Use the existing pack layout, native configuration helpers and the smallest runtime adapter.
A universal profile compiler is not required.
Store paths and the blank template are in [secrets reference](./secrets-reference.md).

## Ownership model

- **Pack:** owns private definitions, account choices and setup instructions; the public base never names or fetches it.
- **Definition:** a reusable skill, instruction or tool description, separate from authenticated state.
- **Consumer:** the harness or tool process, including its native or gateway variant and explicit personal or work context.
- **Binding:** one consumer's permitted tool, account, secret reference and permissions; never infer ownership from a directory or harness name alone.

## Layout

```text
~/dotfiles/                    generic setup, this procedure, shared definitions
~/AGENTS.md                    shared instructions
~/.agent-local/memory.md       shared machine facts; not employer facts
<private-pack>/                personal or employer accounts
  BOM.md                       private accounts, consumer bindings, verification steps
  skills/                      private definitions for permitted consumers
  mcp.d/                       private tool definitions; secret references only
```

## Credential access

Access must work on macOS and on Linux under WSL, without depending on macOS Keychain.
A store is a dotenv file encrypted in place with sops, unlocked by an age key that lives on the machine, so a read never prompts.
`secrets encrypt <work|personal>` seals a store and creates the key on first use; `secrets edit` changes values; `secrets lint` checks the setup and `secrets describe` shows how a tool gets a variable ([CLI reference](../utils/tools/generated/cli/secrets.md)).
The key file keeps values out of greps, backups, commits and an agent's stray read; it does not stop a process running as you.
Each machine has its own key and its own stores, so the key never leaves the machine: keep any copy under `~/.config/sops/`, where agents cannot read, and not in a cloud password manager.
Losing the key or the machine means regenerating the tokens and running `secrets encrypt` again.
A plaintext store still reads, and `secrets lint` reports it; macOS and WSL both install sops and age (Brewfile, `wsl/packages.tsv`), so either side can encrypt.
On WSL, the Linux-side consumer and credential path take priority.
Never export a store globally, print values, copy them into config, or fall back across accounts.
`lib/credential_exec.py` is the one tested launch boundary: it decrypts in memory and delivers only the variables a consumer names.
A consumer is a binding in `~/.config/secrets/bindings.toml`: the store, an `env` map of the names the tool reads to the names the store holds, and the programs it may run.
`secrets run <binding> -- <command>` delivers it without the command naming a store path, so an agent can call it past the safety-net path deny list; a program outside `allow`, or given as a path, is refused.
The program is found in `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`, `/usr/bin` and `/bin`, never through the caller's `PATH`, and the child gets that fixed `PATH`, so a caller cannot put its own `npm` or `sops` first.
The allow list limits which program starts, not what it does: `npm run`, `npm exec`, `make` and `git` hooks can all run code that prints the credentials, so allow the narrowest tool and treat a binding as access to that tool's account.
`describe` and `lint` take names from the store itself; no template or pack declares them, and `secrets edit` creates a store that is missing.
The credentials sit in the child's environment, not on its command line: a caller's shell expands `"$NPM_TOKEN"` before `secrets run` starts (it is empty there), and an argument holding `${...}` is refused.
`lint` flags a binding that allows a shell or interpreter, which can print what it is handed, and a bindings file other users can write.
The file lives under the directory the safety-net path deny and the harness `Read` and `Edit` denies cover, so an agent can run a binding but not widen one.
The launcher keeps the install cooldown variables and strips a carriage return from a value, so a store saved with Windows line endings still works.

```toml
[npm]
store = "work"
env = { NODE_AUTH_TOKEN = "GIT_READ_NPM", NPM_TOKEN = "GIT_READ_NPM" }
allow = ["npm"]
```

## Per-consumer procedure

1. Confirm the consumer's launcher, configuration roots, account, credential backend and permitted operation, without displaying values.
2. Verify a read-only operation through the real consumer on the expected account.
3. Exercise missing credentials in a separate synthetic candidate that fails closed.
4. Reconcile again to confirm no further edits.
5. Record the outcome and any unproved boundary.

Add no registry, profile language or probe framework until a repeated runtime need justifies it.
Keep tests for runtime boundaries and real regressions, not one-time setup prose.

*See also: [reference](./secrets-reference.md) · [packs](./packs.md) · [layers](./layers.md#mcp-and-credentials)*
