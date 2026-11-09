# Secrets overview

**Summary:** Reconcile one consumer end to end, then repeat per installed harness. Use the existing pack layout, native configuration helpers, and the smallest necessary runtime adapter. A universal profile compiler is not required.

## Ownership model (prose, not schema)

- **Pack:** owns private definitions, account choices, and setup instructions; the public base never names or fetches it.
- **Definition:** reusable skill, instruction, or tool description — separate from authenticated state.
- **Consumer:** the actual harness or tool process, including its native/gateway variant and explicit personal/work context.
- **Binding:** one consumer's permitted tool, account, secret reference, and permissions; never infer ownership from a directory or harness name alone.

## Target layout (already in effect)

```text
~/dotfiles/                    generic setup, this procedure, shared definitions
~/AGENTS.md                    shared instructions
~/.agent-local/memory.md       shared machine facts; not employer facts
<private-pack>/                personal or employer accounts
  BOM.md                       private accounts, consumer bindings, verification steps
  skills/                      private definitions for permitted consumers
  mcp.d/                       private tool definitions; secret references only
```

## Credential access requirements

Access must work on macOS and Linux under WSL. Do not depend on macOS Keychain. Prefer an existing cross-platform credential manager or native lookup that satisfies this requirement, verified by actual storage and access behavior. Where unavailable, use an explicitly owned private file as a plaintext fallback. On WSL, the Linux-side consumer and credential path take priority. Never export a store globally, print values, copy them into config, or fall back across accounts.

## Migration procedure for each consumer

> Confirm one consumer's actual launcher, configuration roots, account, credential backend, and permitted operation without displaying secret values. Verify a read-only operation through the real consumer on the expected account. Exercise missing credentials in a separate synthetic candidate that fails closed. Reconcile again to ensure no further eddits are needed. Record outcome and any unproved boundary.

Do not add registry, profile language, or probe framework until concrete repeated runtime need justifies it. Keep permanent tests for runtime boundaries and actual regressions, not one-time setup prose.

## Legacy consumers (decommission in place)

Until individually migrated, existing consumers use `~/dotfiles/skills/shared/credential_exec.py` and the pack's `shell/example.zsh` pattern. Stores are `~/.config/secrets/{personal,work}.env` (file mode 600). MCP definitions live at `~/.secrets/mcp.json` with private `mcp.d` drop-ins; reader details remain in `skills/sync/MCP.md`.

Rotate credentials at the owning store; relaunch only affected consumers. Revoke old access after the new path is proven and approved. Keep deployed reader paths intact until replacements pass verification.

---

*See also: [secrets reference outline](./secrets-reference.md) · [packs and layers](./packs.md)*
