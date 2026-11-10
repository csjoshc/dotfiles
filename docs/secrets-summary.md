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
Prefer an existing cross-platform credential manager or native lookup, verified by actual storage and access behavior.
Where none exists, use an explicitly owned private file as a plaintext fallback.
On WSL, the Linux-side consumer and credential path take priority.
Never export a store globally, print values, copy them into config, or fall back across accounts.
When native lookup is unavailable, `skills/shared/credential_exec.py` is the one tested launch boundary; it delivers credentials only.

## Per-consumer procedure

1. Confirm the consumer's launcher, configuration roots, account, credential backend and permitted operation, without displaying values.
2. Verify a read-only operation through the real consumer on the expected account.
3. Exercise missing credentials in a separate synthetic candidate that fails closed.
4. Reconcile again to confirm no further edits.
5. Record the outcome and any unproved boundary.

Add no registry, profile language or probe framework until a repeated runtime need justifies it.
Keep tests for runtime boundaries and real regressions, not one-time setup prose.

*See also: [reference](./secrets-reference.md) · [packs](./packs.md) · [layers](./layers.md#mcp-and-credentials)*
