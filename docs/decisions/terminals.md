---
tags: [decisions, terminals, wezterm, zellij]
---
# Decisions: terminals

## DRY-013 - WezTerm on Windows uses the tmux backend (2026-11-03)

Windows WezTerm attaches `wezterm/tmux/attach.sh` in the WSL distro by default, so one tmux server owns panes across platforms.
The native WSL bridge stays as opt-out (`~/.config/wezterm/native` or `WEZTERM_FRONTEND=native`).
`lib/tmux/base.conf` root Alt bindings controlled by `BOOTSTRAP_TMUX_FRONTEND`.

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
| Orca (opt-in host for the Herdr client) | 2026-12-14 | Inactivated unused; the host, its plugin and the `--orca` setup flag were removed |
| Windows Terminal | 2026-11-07 | Needed own profile, bindings, toast stack; could not take tab color or inline images |

## Wrapped agent commands are rejoined at paste, by a guess (2026-11-14)

Agent TUIs wrap long lines themselves, with real newlines and an indent, so a copied command pastes as several rows and the shell runs each one.
No terminal can undo that: it only knows the wraps it made itself.
`zsh/paste-rejoin.zsh` sends a multi-line paste at an empty prompt through `zsh/paste_rejoin.py`, one place for every terminal on Mac and WSL.
The filter takes the longest row as the pane width, joins a row to the next when the next row's first word would not have fit, and keeps a row apart when it starts with a command.
Measured on 151 shell blocks from 45 days of Claude Code sessions, wrapped as Claude wraps them: 95% came back running the same at 70 columns and 97% at 100 and 140, and 4 of the 23 multi-line blocks were merged.
It guesses, so the copied text goes in first and one undo restores it.
Devin cuts a code row at a fixed column, inside a word if need be, and indents it by three spaces where Claude Code uses two.
A three-space block is therefore joined with no space where a row is full, which `run_evals.py stop-s` / `lop` needed (2026-11-14).

Rejected: Trimmy and the other clipboard cleaners (Trimmy merged 9 of the 23 multi-line blocks at 140 columns, worse than no tool, and a clipboard watcher is per OS).
Rejected: asking the terminal for the real pane width (97 to 100%, but 85% at 70 columns when 2 columns off; each agent has its own margins and each backend its own lookup).
Not built: matching the paste against the agent's session files (exact, at the cost of a reader per agent on private formats).

## Zellij 0.46 is no-go as a WezTerm and Herdr replacement (2026-12-03)

Zellij 0.46.0 adds a desktop terminal (`zellij terminal`) on Linux, macOS and Windows, an OSC 7501 attention inbox and session previews, so it was reviewed as a possible replacement for WezTerm's GUI over Herdr (#334).
It is not adopted, and the verdict rests on the documented CLI because no host here can run it.
`new-pane` places a pane by direction relative to the focused pane, or relative to the pane the command was issued from with `--no-focus`, and takes `--pane-id` only to replace a pane in place.
Herdr asks for a split beside any target pane: `pane.split(target_pane_id=..., ratio=..., focus=False)` in `herdr/herdr_backend.py:102`, which is what keeps a fan-out grid and the clone lease off the focused pane.
Reproducing that in Zellij needs a plugin or a focus dance inside the shared lease code, which is the early stop the review named for worktree-safe fan-out.
The rest is close: exact argv after `--`, `list-panes --json`, `dump-screen --pane-id --full`, `rename-pane`, `move-pane --pane-id`, `focus-pane-id`, and OSC 7501 from Claude Code 2.1.295+, Codex CLI 0.163.0+, OpenCode 2.1.0+ and GitHub Copilot CLI 1.0.106+.
Unverified, and left to the owner: the desktop window, the tray, install and upgrade behaviour on each platform, and Windows-native Zellij pane identity against a WSL process; musl builds ship without the terminal at all.

Rejected: an opt-in Zellij frontend now (a multiplexer under a frontend that already has one removes nothing, and the fan-out bridge is the cost consolidation has to beat).
Reopen if Zellij gains a split beside an arbitrary pane id, or a plugin small enough to keep beside the lease logic; the runs that would settle the rest are listed in https://github.com/csjoshc/dotfiles/issues/334, with the release at https://zellij.dev/news/terminal-inbox-session-previews/.

*See also: [decisions index](../decisions.md)*
