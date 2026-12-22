---
tags: [dt, drift, cli]
---
# dt

`dt` is the one command after the first bootstrap run: it reports and applies drift between this repo and the machine, reruns the full setup and runs the pack, repo, vault and hook actions.
Run it after `git pull`.
Probes for agent hooks are in [dt probes](./dt-probes.md).

## Run

```sh
dt                         # macOS or WSL
python -B utils/tools/dt.py      # native Windows PowerShell, from the primary checkout
dt --json                  # machine-readable output
```

Each component is `ok`, `changed`, `unknown`, `drift`, `pending-activation` or `skip`, with the reason and how the change becomes live.

## Apply

`dt up` applies what changed, `dt up <id>...` applies named components, and `dt lint` fails when a tracked file belongs to no component.
Every flag is listed in [dt flags](../utils/tools/generated/cli/dt.md).

`up` records a component in `~/.local/state/dotfiles/applied.json` only after the component's own check passes.
`dt setup` reruns the full setup from the primary checkout using `bootstrap.sh` on macOS, `bootstrap-wsl.sh` on WSL or `bootstrap-linux.sh` on native Ubuntu.
Native Windows uses `bootstrap.ps1`. See [headless Ubuntu setup](./linux-native.md) for the Linux package and remote-session requirements.
Its flags are in [dt setup flags](../utils/tools/generated/cli/dt-setup.md).
`dt guard update`, `dt pack add|remove`, `dt repo add|remove` (macOS), `dt vault add|capture|remove` and `dt hooks` replace the bootstrap admin flags; `dt pack add` registers the pack, then reruns the full setup.
Their flags are in [dt pack](../utils/tools/generated/cli/dt-pack.md) and [dt guard, repo, vault and hooks](../utils/tools/generated/cli/dt-repo-vault-hooks.md); on native Windows, `bootstrap.ps1 -AddPack`, `-RemovePack`, `-AddVault`, `-CaptureVault`, `-RemoveVault` and `-GitHooks` run them in WSL.
`dt up --record` stamps the same way without running apply or activation; a full bootstrap runs it last, except as a `dt up` apply step.
Restarting a live service is never automatic: `up` leaves it `pending-activation` with a hint.
Run apply operations from the primary checkout.

## Components

The manifest is one `component.json` fragment per folder plus the root `components.json`, which keeps
the checkout-level `unowned` globs; dt globs `*/component.json` and merges them (DT_MANIFEST overrides
with a single file, as before). One component is one set of owned paths plus the check, apply and
activation for them. A fragment lives in the folder its entries are about — but only when the
entry names no path in another folder that folder does not already read: a fragment is a file of the
folder, so a path it names is a real read edge in the coupling graph. An entry spanning folders
(rex, wsl-base, skills) is checkout wiring and stays in the root `components.json`, or moves to
`utils/` when utils already reads every folder it names.
The brew components sit in packages/component.json: packages/brew_status.sh owns the Brewfile
checks and dt runs it directly, so no utils file names packages/.
In `check` or `installed`, a string dispatches through `utils/lib/check.sh`: `"check": "base-links"`
means `["utils/lib/check.sh", "base-links"]`.
A shared `base-links` probe reports drift to live components only for sources matching their `owns` patterns.
On macOS each problem also goes to the matching repair component, falling back to the first repair when no repair owns that source.
`dt up` runs selected platform repairs before rechecking live components.
Selecting a live component alone never authorizes a repair.
An optional `emit` argv declares a producer: the `terminal-bindings` generator discovers emit entries from the fragments (sorted by component id), runs them before rendering, and writes their envelopes to `lib/data/binding-records/`; emits print one JSON envelope to stdout and write nothing.
`dt up terminal-bindings` alone runs the emits inside its apply, and `dt up --record terminal-bindings` cannot stamp it while the fingerprint check fails on stale committed records.
The generator check runs `--fingerprint` emits only, so it needs no live terminal; regeneration runs the WezTerm emit in records mode.
`vscode` and `obsidian` are notify-only: `dt` writes nothing there and shows `pending-activation` with a hint.
`dt up` never runs that command, because it is a networked third-party build.
The `rex` component (Mac) is skipped until `dt setup --rex` has linked `~/.config/rex/init.lua`; then it checks the link, the app settings and `rex config check`, and `dt up rex` reloads the config after a pull changes `rex/`.
On native Linux, six read-only rows report host health.

- `linux-tailscale` checks that the daemon is running and Tailscale SSH is enabled.
- `linux-rex` checks the Rex user socket, linger, and that `rex.service` restarts after a failure.
- `linux-paseo` checks the Paseo user service, linger, and that the managed unit is the text setup writes.
- `linux-watchdog` checks the root-owned copies of the [tailnet watchdog](./linux-native.md#tailnet-watchdog) against the repo and that its timer is enabled and active.
- `linux-deadman` checks the root-owned copies of the [deadman switch](./linux-native.md#deadman-switch) against the repo, that each setting is in effect (panic reboot, zram swap, the user slice's memory cap, the apt hold on the boot chain, an armed hardware watchdog), and that the Tailscale node key has no expiry date.
- `linux-host` reports failed user units on systemd hosts and shows RAM, swap, disk and inode headroom.

Service rows are skipped when the corresponding tool is absent, Paseo is yet to be configured, the watchdog's timer unit is not installed or no deadman file is installed.
Headroom figures are informational.
`dt` never repairs these six rows.
Check an AV tunnel from its client with `dt remote --check '<board-url>'`.
It fetches the board's page and the client script it loads on the shell port, then av's bridge script on the content port: the board loads nothing from that port, but the docs and tickets it opens do.
A content port that fails while the shell port answers is the AV server's fault, since the tunnel forwards both ports or neither; the check says so and gives the command that restarts AV on the Pi.

Claude and OMP include pack-declared profiles; select an OMP profile with `OMP_PROFILE` or `omp --profile <name>`.

## Harness checks

The `harness` (Mac), `wsl-harness` (WSL) and `linux-harness` (native Linux) components check managed registrations and defaults through `harness/apply.py --check`.
These checks do not launch agents or verify effective execution.
On drift, run `dt up harness`, `dt up wsl-harness` or `dt up linux-harness`; `harness/apply.py` stays the only writer of managed registrations.

## MCP checks

The `packs` component also runs `harness/repo_mcp.py --check` for the repo-scoped MCP servers.
It reports a stale rendered project file, a repo-scoped server that a user-scope config still declares, and a rendered command that is missing or launches through `uvx` or `npx`.
`dt setup` re-renders project files; a user-scope entry is removed by hand or with `/sync` (`skills/sync/MCP.md`), never by `dt`.
Claude Desktop and VS Code are not read: Claude Desktop has no folder scope and VS Code gets no rendered project file, so a server kept in either is the owner's choice.
Cursor's user config is read even though Cursor gets no project file, because Devin imports it.

## Windows and WSL

Windows and WSL each keep a ledger under their own home; a missing ledger shows components as `unknown`.
The native Windows planner checks host and WSL setup and can apply WezTerm configuration.
Use WSL `dt` for Linux runtime and agent configuration.
The Windows host adapter runs the WSL planner and native owner checks, and never calls setup scripts.
Its component permits 120 seconds for nested checks; `DT_CHECK_TIMEOUT` overrides component timeouts.
Native Windows guard integrations stay unsupported; see [Windows hooks and guards](./windows/hooks-guards.md).

## Git hooks and secrets advice

`dt hooks` (macOS, native Linux and WSL) opts into a read-only `post-merge` and `post-rewrite` report; all three also run their platform's pre-push checks.
Run Git in the environment that installed the shared checkout's pre-commit hook.
`dt` prints the problems `secrets lint` finds, such as loose modes, a plaintext store or a binding whose value is missing, without failing the component and never printing values.
Status reads literal assignments without sourcing env files; shell expressions are reported as unverified.
Bootstrap status flags are retired on all platforms.

## Settings migration

`dt` is the only place that surfaces settings drift; it never writes user settings.
When `vscode` or `obsidian` shows `pending-activation`, patch the target by hand or with an agent, using this procedure.
Per-app locations and checks: [VS Code](./vscode-setup.md).

1. Identify the application, OS, active profile, and whether the target is local, WSL, SSH or a container.
2. Resolve symlinks; never write through a managed link into another repo.
3. Read the current file beside the tracked defaults and show key-level changes.
4. Ask about conflicting user choices; never expose tokens or account details.
5. If no approved difference exists, stop; write nothing and create no backup.
6. Make a timestamped sibling backup that keeps permissions; record encoding, BOM, line endings and final-newline state.
7. Re-read before writing to catch concurrent edits.
8. Apply minimal edits with the format's native parser, keeping comments, unrelated keys and byte format.
9. Validate syntax against the backup.
10. Rerun `dt` to prove a second run would change nothing; report the backup path and any required reload.

*See also: [setup](./setup.md) · [hooks](./hooks.md) · [Windows setup](./windows/setup.md#drift-after-a-pull)*
