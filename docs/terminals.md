---
tags: [terminals, index]
---
# Terminal emulators

WezTerm with Herdr is the default terminal and workspace manager on Mac and Windows.
iTerm2 remains available but legacy-first.

## Pages

- [WezTerm](./terminals/wezterm.md): defaults, backends, API caveats.
- [iTerm2](./terminals/iterm2.md): profile, daemon, footguns.
- [Keybindings](./terminal-bindings/index.md): generated shortcut table.
- [fresh](./fresh.md): editor config, daemons, independent instances.
- [Agent status](./agent-status.md): notifications, click and select.
- [Agentglass inspector](./agentglass.md): opt-in Herdr split beside a focused agent.
- [Windows terminal](./windows/terminal.md): Windows backends and checkout layout.

## References

| Reference | Covers |
|---|---|
| [PARITY.md](../PARITY.md) | Mac and Windows gaps, unsupported behaviors |
| [Sources and checks](./terminal-bindings/index.md#sources-and-checks) | Acceptance suites for both backends |
| [WezTerm API gotchas](../wezterm/docs/api-gotchas.md) | Notification permissions, service-mode limits |

## Shortcut helper

Cmd+/ on Mac and Alt+/ on Windows open each terminal's built-in shortcut panel.
Regenerate the keybinding table with:

```sh
python utils/tools/terminal_bindings.py
```

*See also: [overview](./overview.md)*
