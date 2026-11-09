---
tags: [decisions, terminals, wezterm]
---
# Decisions: terminals

## DRY-013 - WezTerm on Windows uses the tmux backend (2026-11-03)

Windows WezTerm attaches `wezterm/tmux/attach.sh` in the WSL distro by default, so one tmux server owns panes across platforms.
The native WSL bridge stays as opt-out (`~/.config/wezterm/native` or `WEZTERM_FRONTEND=native`).
`wsl/tmux.conf` root Alt bindings controlled by `BOOTSTRAP_TMUX_FRONTEND`.

Rejected: native mux as Windows default (keeps GUI/mux split + second pane semantics).

## DRY-014 - tmux is the Mac WezTerm backend (2026-11-03)

WezTerm's native GUI/mux split kept failing: `wezterm-client` panics on `domain.rs:624`, half-width tabs, snapping dividers.
No fixes available from config.
Under tmux one process owns everything and WezTerm draws a single pane per window.
Same-day parity trial covered all gaps; the native setup stays as opt-out and Windows fallback.


## Removed frontends

| Frontend | Date removed | Reason |
|---|---|---|
| Wave (Mac shortcuts) | 2026-11-02 | Two of seven targets; ~2,200 lines; clone/fan-out refused upstream |
| Warp (terminal) | 2026-11-06 | Opt-in with kill date; parity gaps on clone, fan-out, tint, inline images |
| Orca (preference preset) | 2026-11-06 | Opt-in; retired early by user |
| Windows Terminal | 2026-11-07 | Needed own profile, bindings, toast stack; could not take tab color or inline images |

*See also: [decisions index](../decisions.md)*
