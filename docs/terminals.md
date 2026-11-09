# Terminal emulators

**Summary:** WezTerm + Herdr is the default terminal and workspace manager on both Mac and Windows. iTerm2 remains available but legacy-first. Feature parity and gap tracking lives in `PARITY.md`; shortcut reference is auto-generated in `docs/terminal-bindings.md`.

## Defaults

- **Mac:** WezTerm + Herdr (default backend), with explicit tmux/native backup modes per `wezterm/lib/frontend.lua`.
- **Windows:** WezTerm only, with WSL2 Ubuntu runtime. Herdr is the primary workspace manager; tmux is the fallback (`WEZTERM_FRONTEND=tmux`).

## Key references

| Reference | What it covers | Link |
|---|---|---|
| Feature parity and gaps | Where Mac/Windows differ, unsupported behaviors | [PARITY.md](../PARITY.md) |
| Shortcut list | Auto-generated keybindings for both terminals | `docs/terminal-bindings.md` (regenerate: `python tools/terminal_bindings.py`) |
| Shortcuts shortcut | Open each terminal's built-in helper panel | Cmd+/ (Mac), Alt+/ (Windows) |
| WezTerm API caveats | macOS notification permissions, service mode limits | [wezterm/docs/api-gotchas.md](../wezterm/docs/api-gotchas.md) |
| Terminal tests | Acceptance suites for both backends | `docs/terminal-bindings.md#sources-and-checks` |

## Backend selection

Change the running session's backend by setting `%USERPROFILE%\.config\wezterm\frontend` to `tmux`, `native`, or leaving it empty for `herdr`. Restart WezTerm after switching. Native mode does not support Herdr worktree fan-out or sidebar attention; tmux mode requires a WSL-side server.

---

*See also: [agent status](./agent-status.md) · [windows setup](./windows/setup.md)*
