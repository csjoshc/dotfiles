# Terminal E2E coverage

## Layout and ownership

| Area | Responsibility |
|---|---|
| `catalog.py`, `scenarios/` | Stable behavior IDs, suite membership and independent input expectations |
| `assertions/` | Offline receipt, geometry, clipboard and image review; no desktop control |
| `fixtures/` | Portable image and atomic receipt fixtures |
| `platforms/windows/` | Native input, frontend launch/observation, WSL workers and private tmux/Git/Treehouse fixtures |
| `unit/` | Harness and reviewer regressions; never launches a desktop |

Future macOS adapters reuse the catalog, assertions and portable fixtures. Windows
key injection, WSL paths, profile identity and tmux setup are deliberately confined
to the Windows adapter. Native action sequences still live there: the current
layout does not claim an implemented Mac backend. Product unit tests stay beside
the implementation they protect.

Run portable offline checks with
`python -m unittest discover -s tests/terminal/unit` and validate registered cases,
supported frontend/suite pairs and source manifests with
`python tests/terminal/coverage.py`. Ordinary test runners include these offline
checks without invoking desktop input. Install screenshot review support with
`python -m pip install -r tests/terminal/requirements.txt` before running them.

## Windows desktop execution

Wave's opt-in trial is outside this foreground desktop-input harness.
Its background checks run under `wave/tests/` (Linux and macOS); the native manual checklist and known gaps live in `wave/README.md`.
Do not add Wave to the supported frontend catalog until a real adapter and independent acceptance evidence exist.

Run this yourself from native Windows PowerShell 7 in the dotfiles checkout:

```powershell
pwsh -NoProfile -STA -File .\tests\terminal\platforms\windows\run.ps1 -Frontend Terminal
pwsh -NoProfile -STA -File .\tests\terminal\platforms\windows\run.ps1 -Frontend WezTerm
pwsh -NoProfile -STA -File .\tests\terminal\platforms\windows\run.ps1 -Frontend WezTerm -Suite Appearance
```

Use `-Distro NAME` if the configured Bootstrap profile uses another WSL distribution.
Requires the configured Bootstrap profile, Windows Terminal stable, WSL Python 3,
Chafa in WSL, and native Windows Python with Pillow for independent screenshot
review. The Macros suite also requires real tmux, Treehouse and zoxide in WSL.
No admin rights or settings writes.

Each single frontend/suite invocation opens one disposable window for that frontend. WezTerm uses
a private GUI process and socket; Terminal uses its configured Bootstrap profile. Leave the keyboard and mouse alone
until it finishes. Focus loss aborts; do not run from
a locked desktop, scheduled background job, elevated Terminal or inside WSL. Run it
from the checkout under test. An agent may execute it only when the operator
explicitly requests that desktop run; ordinary unit suites never launch it.

## What the first probe verifies

- Alt+D / Alt+Shift+D create side-by-side / stacked native panes in the same tab.
  Accessible pane rectangles and focus establish direction; independent WSL tty, process,
  WT session, profile and cwd receipts establish distinct usable sessions. The source
  shell changes to the unique run directory first, exercising non-home cwd inheritance.
- Ctrl+Shift+W closes each disposable child; the original worker still receives input.
- Alt+[/] changes pane focus; Alt+Shift+Enter zooms and restores the active pane.
- Alt+T opens a distinct tab, Alt+Left/Right route input to the expected workers,
  Alt+1/2 selects by index, and Ctrl+Shift+W closes the child tab. Rename and
  reordering require the actual tab renamer and exact resulting label/order.
- Alt+= / Alt+- / Alt+0 change and reset the actual WSL viewport dimensions;
  Alt+Enter enters fullscreen and restores the prior pane rectangle.
- Unicode, Shift+Enter, Ctrl+C/V, Ctrl+Left/Right/Backspace and Alt+Backspace reach
  WSL as the exact expected bytes. This tests transport, not agent composer semantics.
- Ctrl+Shift+X then Shift+Home selects the synthetic marker; Alt+C must put that
  exact marker on the actual Windows clipboard, replacing a different sentinel.
- Alt+V must deliver the exact multiline Unicode/literal payload between bracketed
  paste markers. Review normalizes CR/LF differences; it does not ignore extra bytes.

Only the first window is launched through `wt.exe`; tested actions use native
`SendInput` key events. The script never uses `wt split-pane/new-tab` as a substitute
for a passing shortcut. UI Automation reads the disposable window's structure;
it does not invoke the actions under test or manufacture selections.

## Results and iteration

Each run writes `.plan/live/terminal-uat-<nonce>/` containing `report.json`, worker
receipts, checkpoint screenshots and `review.json`. The report includes commit/source/settings hashes, observer wait timings,
timestamps, actual rectangles and received bytes. Clipboard snapshots stay in memory.
It restores captured clipboard formats unless another process changed the clipboard;
such a change is recorded rather than overwritten. Disposable shells stay open for
inspection; workers stop after completion or a five-minute limit. Close that test
window yourself afterward. No existing Terminal window or tmux server is closed.

Share the run directory (or its ZIP). I can review it and iterate without running
desktop input myself. Independently recheck any report, offline, with:

```powershell
python .\tests\terminal\assertions\review.py --review .plan\live\terminal-uat-<nonce>\report.json
```

Review exits zero only if every defined case has matching evidence and there was
no driver/restore error. Failed prerequisites and downstream timeouts abort the
driver; remaining cases are `not_run`, never passed. Unsupported UI Automation
structure is a probe failure to investigate, not proof that the shortcut is broken.

The Native suite defines 39 checks, including native broadcast on/off and active-pane movement to a new window.
Add `-Suite Macros` for 23 checks of real clone/worktree isolation, broadcast,
selection, status, scrollback, image redraw, fanout and workspace switching.
The old Word Delete palette diagnostic duplicated the same action and was removed.
Both frontends share one worker, offline reviewer and scenario driver. Startup and
read-only observation live in `platforms/windows/frontend.ps1`; guarded native input lives
in `platforms/windows/input.cs`. WezTerm word arrows retain their native CSI sequences;
Terminal sends ESC+b/f. Both use Ctrl+W for backward word deletion through ConPTY. The move requires the same downstream
process, TTY, session and working directory after movement.
Tab reordering checks stable native tab identities independently of rename, so a
global rename hotkey collision cannot hide working reorder actions. Failed input
byte checks are recorded while subsequent independent checks continue. Desktop
snapshots, stable focus/layout polling and bounded clipboard read retries support
observation without replacing the shortcuts being tested.

Five Ctrl+C roundtrips additionally measure SendInput-to-WSL-receipt latency with
5ms polling. Each must receive exactly `03` in the original raw PTY within the
shared 1s input budget; dispatch alone never passes. Reports store every sample.

Wait timings include observer polling and stable-layout checks. They are conservative
end-to-end probe measurements, not renderer FPS or precise key-to-photon latency.
Compare the same cases across repeated runs and retain those observer costs in reports.

Alt+Shift+N moves the native frontend pane, including its running process. A
tmux layout inside that pane moves with it; this does not detach an individual
inner tmux pane. Alt+Shift+A selects the next waiting agent inside tmux.

The Native suite does **not** establish physical keyboard/mouse behavior or real
agent approval/composer correctness. The separate Macros suite verifies its
registered tmux actions and image redraw frames. The WezTerm-only Appearance suite
uses an isolated missing-font override, records `wezterm ls-fonts --text` results
for ASCII, Greek, check, warning and Nerd Font glyphs, and captures their rendering.
Inspect that screenshot for clipping and replacement glyphs. Background status
screenshots require the same visual inspection for tint, badge and taskbar progress.
These checks do not certify theme quality or toast delivery. Automatic prompts remain paused.

## Image evidence

The shared `image-transport` case renders a generated four-color PNG with the
production WSL `inline-image.py` in the actual moved pane, saves its SHA-256 and
encoder exit code, and captures the owned window. A transport pass requires the
same live PID/TTY/session and a successful encoder. Inspect `image-transport.png`
for four visible quadrants (red/green above blue/yellow), useful size and clipping.
Offline review requires approximately equal quadrant areas, rejecting partial images
even when all four colors are visible. This does not certify `/diagram` integration.

The macro journey keeps the production `inline-image.py --watch` viewer in the
foreground, captures before/zoomed/restored frames, then exits with q and checks
the same recorder survives. The viewer also accepts Escape and Ctrl+C. Windows
Terminal requires tmux 3.6a or newer for negotiated virtual pixel geometry and
native SIXEL; the Ubuntu 24.04 tmux 3.4 package cannot provide that geometry.
WezTerm can use pane-scoped passthrough when native tmux image handling is absent.
Temporary pane settings and terminal input modes are restored on exit.

The processing and waiting projection checks invoke the production `notify.sh`
hook from the same live worker. Waiting remains pending while another tab is focused;
WezTerm clears it when the worker pane is focused, while Windows Terminal clears its
title/progress projection on the production `clear` hook. The status captures include
the application and taskbar. This establishes hook-to-frontend projection, not a real
agent's approval lifecycle, toast delivery, or keyboard composer UX.
