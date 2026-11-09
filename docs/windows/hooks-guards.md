# Windows hooks and guards (parity doc)

**Summary:** Native Windows agents receive no cc-safety-net guard and no merge gate. Run agents inside WSL to access safety layers. See [hooks overview](./../hooks-guards.md).

## Agent hook installation

`wezterm/install.ps1 -AgentHooks` writes notify hooks from `harness/managed.json`. It does not install command guards or the merge gate. To use guards on Windows, run agents inside WSL where hooks apply natively.

## Committing from Windows and WSL

Full rules at `docs/windows.md#committing-from-windows-and-wsl`. Pre-commit hooks require a Linux-side runtime; WSL provides it via the shared tmux backend. The dotfiles repo enforces LF line endings for `.bat`/`.cmd` exceptions only. Do not mix native Windows and WSL commit paths without resolving line ending drift.

---

*See also: [hooks overview](./../hooks-guards.md) · [bootstrap setup](./../setup.md)*
