---
tags: [herdr, wezterm, agents, opt-in]
---
# Agentglass inspector (opt-in)

Herdr owns the panes. WezTerm is only the terminal frontend. This feature does not
modify agent TUIs, parse their screen output, or start another multiplexer.

**Toggle:** Herdr `prefix+i` (Ctrl+B then I). One inspector per tab opens to the
right of the focused pane. A second invocation closes that inspector without
interrupting the agent. It works from either the source pane or the inspector.

The inspector uses the upstream `agentglass-herdr` plugin's `open` entrypoint
with a **split** placement instead of its normal popup. The target pane ID is
passed through `AGH_TARGET`: agentglass opens that live agent session when its
session registry can match the pane, otherwise it displays the session list.
The underlying agentglass TUI still allows normal navigation.

## Install manually

This is opt-in on **macOS and inside WSL** (not Windows PowerShell). After native
Linux bootstrap exists, install inside native Linux in the same way.

1. Install the [agentglass binary](https://github.com/BjoernSchotte/agentglass)
   using its reviewed release instructions. On macOS, the upstream Homebrew
   command is `brew install bjoernschotte/tap/agentglass`. On WSL, upstream
   offers a checksummed Linux release installer; review it and pin a version
   rather than treating a remote shell script as a bootstrap dependency.
2. Check `agentglass --version --json` has CLI contract **1 or newer**
   (agentglass **2026.10.6** or newer).
3. Install the [agentglass Herdr plugin](https://github.com/BjoernSchotte/agentglass-herdr)
   at the reviewed commit below, in the **same OS environment as Herdr**:

   ```sh
   herdr plugin install BjoernSchotte/agentglass-herdr --ref e6c10faebeef88110258a1f95692fb75dff2d6b5
   ```

4. Reattach or reload Herdr, then press Ctrl+B, I in an agent pane.

No bootstrap, `dt up`, or managed hook installs this third-party plugin automatically.
Missing or disabled plugins produce a command error with the install hint.
Agentglass's own binaries and version are kept outside the dotfiles managed BOM
until live host acceptance establishes the upgrade policy.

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
uv run pytest -q -p no:xdist wezterm/tests/herdr_agentglass_test.py wezterm/tests/herdr_config_test.py
```

*See also: [terminal overview](./terminals.md) · [Windows terminal](./windows/terminal.md)*
