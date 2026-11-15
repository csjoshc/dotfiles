---
tags: [git, line-endings]
---
# Line endings

This repo enforces LF through `.gitattributes` and `.editorconfig`.
`.bat` and `.cmd` files check out as CRLF.
Binary detection is automatic; no conversion applies.

## Editor config

Bootstrap installs `editorconfig.editorconfig` for VS Code.
It sets no indentation or final-newline rules globally.

## Verify

```sh
python3 -B tests/repo/line_endings_test.py
```

The test runs Git with CRLF and non-converting `core.autocrlf` settings.
Patching other repositories preserves their existing endings unless an explicit migration changes them.
Never run repository-wide renormalization during unrelated setup tasks.

*See also: [VS Code](./vscode-setup.md) · [packs](./packs.md)*
