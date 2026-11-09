---
tags: [terminals, wezterm, herdr]
---
# WezTerm

## Defaults

- **Mac:** Herdr is the default backend, with explicit tmux and native backup modes per `wezterm/lib/frontend.lua`.
- **Windows:** WezTerm only, over a WSL2 Ubuntu runtime.
  Herdr is the primary workspace manager; tmux is the fallback.

## Backend selection

Set the backend in `%USERPROFILE%\.config\wezterm\frontend` to `tmux` or `native`; leave it empty for `herdr`.
Restart WezTerm after switching.
Native mode has no Herdr worktree fan-out or sidebar attention.
tmux mode needs a WSL-side server.
An environment override is also available:

```sh
WEZTERM_FRONTEND=tmux
```

## Notifications and clicks

See [agent status](../agent-status.md).

## Caveats

macOS notification permission and service-mode limits are in [API gotchas](../../wezterm/docs/api-gotchas.md).
Windows specifics are in [Windows terminal](../windows/terminal.md#backend).

*See also: [terminals](../terminals.md) · [iTerm2](./iterm2.md)*
