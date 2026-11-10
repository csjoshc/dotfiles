---
tags: [herdr, wezterm, agents]
---
# Agentglass inspector

Herdr owns the panes. WezTerm is only the terminal frontend. This feature does not
modify agent TUIs, parse their screen output, or start another multiplexer.

**Toggle:** Cmd+P (Alt+P on Windows), or Herdr `prefix+i` (Ctrl+B then I). One inspector
per tab opens to the right of the focused pane. A second invocation closes that inspector
without interrupting the agent. It works from either the source pane or the inspector.
The chord exists only on the Herdr backend; the tmux and native backups and iTerm2 leave
Cmd+P alone (`PARITY.md`).

The inspector uses the upstream `agentglass-herdr` plugin's `open` entrypoint
with a **split** placement instead of its normal popup. The target pane ID is
passed through `AGH_TARGET`: agentglass opens that live agent session when its
session registry can match the pane, otherwise it displays the session list.
The underlying agentglass TUI still allows normal navigation.

## Install

Both bootstraps install it on **macOS and inside WSL** (not Windows PowerShell).
Native Linux follows once its bootstrap exists.

- **Binary, Mac:** `Brewfile` declares `bjoernschotte/tap/agentglass`, from the author's tap
  because it is not in homebrew-core; the formula pins each release archive's SHA256.
- **Binary, WSL:** `wsl/packages.tsv` declares the Linux release archive, **2026.10.6** or
  newer (the first with CLI contract 1), checked against the release's SHA256 digest.
  Only `agentglass` lands in `~/.local/bin`; the archive's `agentglass-mcp` is not installed.
- **Plugin:** `bootstrap.sh` and `bootstrap-wsl.sh` run
  `wezterm/herdr/agentglass_plugin.py --install`, which runs the pinned command below with
  `--yes` when the plugin is missing or at another commit:

  ```sh
  herdr plugin install BjoernSchotte/agentglass-herdr --ref e6c10faebeef88110258a1f95692fb75dff2d6b5
  ```

The pin is `COMMIT` in `wsl/herdr_agentglass.py`; that commit is plain shell with no build step.
To upgrade, change the pin and rerun bootstrap, not `herdr plugin update`.
A machine without Herdr skips the plugin, so on WSL (where Herdr is a manual install, `BOM.md`)
rerun `bootstrap-wsl.sh` once Herdr is in; `--no-packages` skips it too.
`dt` is advisory: the `herdr-agentglass` component reports a missing or off-pin plugin with
that command, and `dt up` never runs it.
The binary is covered by the `brew` component on Mac and `wsl-packages` on WSL.
Then reattach or reload Herdr and press Cmd+P in an agent pane.
A missing or disabled plugin produces a command error with the install hint.

## Scope and safeguards

- Mac uses the native Herdr server; Windows+WSL runs Herdr and agentglass entirely
  **inside WSL**. No `wsl.exe` subprocess is needed for each inspection.
- The original agent pane keeps focus; inspector panes are marked with a Herdr
  metadata token and only those marked panes can be closed by this toggle.
- The toggle owns at most one inspector per Herdr tab, and does not close
  manually opened agentglass panes, reviewr panes, other tabs, or agent processes.
- It does not enable agentglass's sidebar tokens or extra notifications:
  Herdr already owns agent attention, and agentglass can otherwise double-bell.
- An agentglass inspector is still the **full agentglass TUI**, not yet a reduced
  read-only thinking/tool/file dock. It reflects whichever session agentglass
  can resolve, not unsupported private thinking content.
- Herdr does not restore metadata tokens after a cold server restart. If it
  restores an inspector process without its token, close that pane manually
  once; the toggle will not close an unmarked pane.
- Live rendering, short terminal widths, mouse capture and Windows/WSL GUI
  behavior require real-host acceptance. Pure tests validate command routing,
  opening, closing, and failure rollback only.

Run the headless contract tests:

```sh
uv run pytest -q -p no:xdist wezterm/tests/herdr_agentglass_test.py wezterm/tests/herdr_config_test.py \
  tests/terminal/herdr_agentglass_plugin_test.py
```

*See also: [terminal overview](./terminals.md) · [Windows terminal](./windows/terminal.md)*
