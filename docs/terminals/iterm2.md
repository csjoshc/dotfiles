---
tags: [terminals, iterm2]
---
# iTerm2

iTerm2 remains available but legacy-first; WezTerm is the default.
A shortcut or behavior change lands in `iterm2/lib/iterm_profile.py` and in `wezterm/lib/` in the same change.

## Install and check

```sh
iterm2/install.sh   # profile and agent daemon; swaps the running daemon
```

The profile is a Dynamic Profile: edit `iterm2/lib/iterm_profile.py`, not the GUI.
`agent.py` is the daemon that handles agent status.

## Footguns

Read [iterm2/README.md](../../iterm2/README.md) before editing.
It covers profiles and prefs, the daemon and its tests.

## Gaps

Behavior one terminal cannot match is named in [PARITY.md](../../PARITY.md).
Shortcuts are in [keybindings](../../utils/tools/generated/terminal-bindings/index.md).

*See also: [terminals](../terminals.md) · [WezTerm](./wezterm.md)*
