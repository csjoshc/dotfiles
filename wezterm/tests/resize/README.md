# Layout-size checks

These tools chase one bug.
After splitting a pane and closing the new one, the surviving pane can be stored taller than its tab, which pushes a Claude Code prompt off screen.
`wezterm cli list` shows it as a pane with more rows than the window (for example 81x76 in a 50-row tab).

## Prerequisites

This harness opens real WezTerm windows, so it is slower than `run.sh` and takes focus for a few seconds per scenario.
It needs the WezTerm app, `python3`, and `swift` (Xcode's command-line tools) to list windows.
Screenshots need Screen Recording permission for the app you run it from.
It does not need Accessibility permission: key bindings are triggered through the sandbox config, not synthesized keystrokes.

## `repro.py`

Runs your production `wezterm.lua` in a sandbox GUI on a private mux server, through the GUI's own socket.
Each scenario builds a layout, changes the window or cell geometry, closes the bottom pane, and checks that every column of panes adds up to the tab height.
The sandbox takes focus for a few seconds per scenario, so run it when you are not typing.

    python3 -I tests/resize/repro.py                 # every scenario
    python3 -I tests/resize/repro.py shrink_then_close
    python3 -I tests/resize/repro.py --selftest      # checks the checker, no GUI

Evidence (pane sizes at each step, window screenshots) goes to `$EVIDENCE_DIR`, or a temp dir that is printed.
The checker is tested against the exact stale state seen in the field.

Every run starts with `tests/reap.sh`, which kills sandbox GUIs and private mux servers an earlier run left behind (a SIGKILLed run, say from an agent's command timeout, never reaches its cleanup).
The run also gives up after `REPRO_DEADLINE` seconds (900 by default; `STRESS_DEADLINE` for `lifecycle/stress.py`) so cleanup still runs, and sandbox windows close without a confirmation prompt.

## Root cause (found and fixed)

WezTerm's own close prompt (`CloseCurrentPane` with `confirm = true`, the "Really kill this pane?" overlay) removes the pane through `Tab::kill_pane`.
That works out the surviving pane's size from the GUI's local copy of the layout, whose node sizes are stale after a split.
The survivor is told to take 50 + 25 + 1 = 76 rows in a 50-row tab, the server obeys, and the Claude prompt ends up below the window.
Closing without the prompt goes through the mux (`Mux::remove_pane`) and sizes the survivor correctly.

`lib/panes.lua` closes with `confirm = false`; pane and tab shortcuts no longer ask for confirmation.
`immediate_close` checks the production shortcuts against live `sleep` processes: one pane closes immediately without corrupting its neighbour, and a tab close removes all its panes.
`split_close_gap_*`, `claude_split_close_gap_*` and `split_down_close_immediately_keys` use the production pane-close binding without answering any prompt and check that the pane really disappears.
The former prompt-answer and decline scenarios are retired; sending y/n after an immediate close would type into the surviving pane.

The original investigation also covered window resize in both orders, font size changes, fullscreen, GUI reattach, the production fan-out binding, zoom sequences, a layout in a background tab, a second GUI on the same server, and split-down then close with a timing sweep.
Closing with `confirm = false` was the common factor in the passing scenarios, which is why the bug stayed hidden for so long.

## `cwd_inheritance`

Not a layout check.
It types `cd /private/tmp` in a pane, then presses the real `Cmd+D`, `Cmd+Shift+D` and `Cmd+T` bindings and checks the new pane opens in the same directory.
All three do, so no config is needed for it.

## `monitor.py`

Read-only.
Logs every change to the live server's pane geometry with timestamps, so a manual repro shows the exact step where a size goes wrong.

    python3 -I tests/resize/monitor.py 900 > /tmp/layout-log.txt

## Two rules learned the hard way

- Never move or resize panes with `wezterm cli --prefer-mux ...` while a GUI is attached.
  The GUI does not see the change and its view drifts from the server's.
  Use the GUI's own socket (`~/.local/share/wezterm/gui-sock-<pid>`) so the GUI stays in sync.
- A pane in the wrong state can be repaired with `move-pane-to-new-tab` on the GUI socket.
  Putting it back beside its neighbour is not possible that way.
