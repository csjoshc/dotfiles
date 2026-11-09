# Packs and layers

**Summary:** Multiple repositories layer on top of one another. The dotfiles repo is the base; private packs plug in after shared skills. Bootstrapping runs four ordered phases.

## Bootstrap phases (ordered)

1. **Base** — `brew.sh`, shell, git, terminal setup from this repository.
2. **Shared skills** — uses the checked-out `skills/` tree here.
3. **Packs** — every registered pack, applied in `NN` name order.
4. **Sync** — skill links and missing local MCP definition files.

Native MCP bindings are agent-reconciled using the credential contract at [secrets summary](./secrets-summary.md). Bootstrap never invokes legacy MCP generators.

## Pack rules

The one automated writer of project-scoped MCP definitions is `harness/repo_mcp.py`; it writes inside repos registered with `--add-repo`, never into native consumer config files (`BOM.md#apps`).

Pack layout, registration ordering, secret precedence, and `SKIP` rules are at `work_template/README.md`. The `~/.zshrc.d` banding is:

- `00–49` — your own machine files
- `50–89` — packs
- `90+` — load last (highlighting plugins must be last)

Run `dt` to see layer order and link health. Remove a pack's links with `dt --remove-pack <name>`.

## Line endings policy

This repo enforces LF via `.gitattributes` and `.editorconfig`, except `.bat` and `.cmd` files which checkout as CRLF. Binary detection is automatic; no conversion applies. Editor config declares encoding, line ending, and whitespace trimming policies per project — but bootstrap installs `editorconfig.editorconfig` for VS Code without setting indentation or final-newline rules globally.

Verification: run `python3 -B tests/repo/line_endings_test.py`, which exercises Git with both CRLF and non-converting `core.autocrlf` settings. Patching other repositories preserves their existing endings unless an explicit migration changes them. Never run repository-wide renormalization during unrelated setup tasks.

---

*See also: [bootstrap setup](./setup.md) · [secrets summary](./secrets-summary.md)*
