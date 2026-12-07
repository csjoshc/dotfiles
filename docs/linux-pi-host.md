---
tags: [linux, planning]
---
# Always-on Pi agent host

**Status:** partly built.
A Raspberry Pi 400 is the first native Linux host: a headless box that keeps agent sessions running after the Mac leaves.
The platform split and the native bootstrap have merged, and [native Linux host](./linux-native.md) is now the setup page.
What remains is the Rex configuration running on Linux, the `BOM.md` host steps with drift checks, and the acceptance run on the Pi.

## Decisions

| Area | Decision | Why |
|---|---|---|
| OS | Ubuntu Server arm64 on the Pi 400 | Passes `linux_platform` as it is, and matches the image the container suite runs |
| Entry point | `bootstrap-linux.sh` over `linux/native/` beside `linux/wsl/` (merged) | The shared `lib/platform/` gets its second consumer |
| Sessions | A Rex personal server; the repo's `rex/init.lua` still runs on macOS only | Agent-aware close, leased clone and agent status work as on the Mac |
| Access | Tailscale; agents reach the Pi over `ssh://` through the tailnet. OpenSSH stays enabled as the tested recovery route, restricted to intended clients in the tailnet policy | Recovery must not depend on a Rex server that may not come back |
| Agents | Codex and OpenCode, installed from npm by the bootstrap (merged); Freebuff, built from source there with its Rex reporter | Internet APIs, or the Windows model through `qwen-38 connect` |
| Android | Paseo for Android connects directly to the Pi's daemon over the tailnet | Rex has no Android client |
| Credentials | Issued for the Pi only: a fine-grained GitHub token, agent logins made on the Pi, no packs, no vault | No disk encryption, so the Pi can reboot unattended |
| Host steps | An ordered `BOM.md` section with read-only `dt` checks, not a root script | Same as the Herdr and Rex prerequisites; one-time setup gets no tests |
| Reboot | The Rex server returns; running agents are lost | No resume policy yet |
| Self-recovery | Paseo and Rex restart through their user units, and a health timer restarts a Paseo that stays up but stops answering; an opt-in root timer restarts `tailscaled`, then the Pi, when the tailnet stays down; the deadman switch resets a hung or panicked Pi, caps the login user's memory and holds the boot chain back from unattended upgrades | A headless Pi that leaves the tailnet has no other way back in. See [Paseo over Tailscale](./linux-native.md#paseo-over-tailscale), [Tailnet watchdog](./linux-native.md#tailnet-watchdog) and [Deadman switch](./linux-native.md#deadman-switch) |
| Disk failure | A [rebuild from a blank disk](./linux-native.md#rebuild-after-a-disk-failure); nothing on the Pi is backed up | Work that matters is pushed, and credentials are reissued, not restored |
| Tests on the Pi | Single test files and `test-impact run` are expected to work; one `tests/run.sh --fast` is timed and its failures listed | Four older cores and storage are the limit, not memory: every suite runs under 400 MiB ([measured](#tests-on-the-board)) |

The Pi never hosts a model; `qwen-38 auto-up` does nothing without model files.

## Tests on the board

Measured 2026-12-02 on the Pi 400 (Ubuntu 26.04, Python 3.14, one pytest worker), each suite alone in its own memory scope with the peak read from that scope's `memory.peak`:

| Suite | Peak | Wall |
|---|---|---|
| bootstrap | 380 MiB | 84 s |
| iterm2 | 32 MiB | 12 s |
| wezterm | 35 MiB | 3 s |
| skills | 164 MiB | 150 s |

A small host runs the suites in turn, so a `--fast` run peaks at its largest suite rather than their sum.
`tests/run.sh` sizes the scope from the slice's committed memory (`anon` in `memory.stat`) and never below 512 MiB.
Charging reclaimable page cache against the budget had handed the bootstrap suite 256 MiB, and the kernel killed it.

## Done

- `dt` platform tokens come from `host_platform.classify_host()`: `mac`, `wsl`, `linux`, `windows`.
- `bootstrap-linux.sh` with `--dry-run` and the `linux/native/` layer install the links, packages and harness parts, and refuse a WSL kernel and unsupported distros.
- Codex, OpenCode and the Paseo CLI install from npm into `~/.local/bin` under a minimum-release-age window.
- Freebuff is optional: when it is installed, the bootstrap builds it from source (`freebuff/build-herdr.sh`) and links its agent templates into `~/.agents`; it does not install the launcher.
- `linux-base`, `linux-harness` and `python-tooling` are the `dt` components for the host.
- `dt setup` writes and enables `paseo.service` when configured.
- `dt remote` opens the AV tunnel from a tailnet client.

## Steps

Each remaining step is one branch and merges on its own.

1. **Rex on Linux.**
   `rex/cli.sh` and `rex/init.lua` run `rex` from PATH on Linux; `cli.sh` looks under `~/Library` today.
   `rex/watch.lua` registers neither the desktop notice nor the appearance timer there, so it never queues a theme switch to an attached Mac client.
   `utils/lib/rex.sh` and `rex_status` write and check app settings only on macOS, behind an explicit check.
   Acceptance: a Linux test beside `tests/bootstrap/rex_setup_test.py`; the watcher and notify-router tests with a Linux input; every Mac Rex test unchanged.
2. **Host steps, drift checks and docs.**
   `dt` has six read-only rows: `linux-tailscale`, `linux-rex`, `linux-paseo`, `linux-watchdog`, `linux-deadman` and `linux-host`.
   The `BOM.md` host section remains open.
3. **Acceptance on the Pi**, with the output recorded in the pull request that marks the BOM section verified.

## Host steps for `BOM.md`

Each gets a command and a check when step 2 writes the section.

1. Ubuntu Server arm64 (24.04 or newer) on the Pi 400.
2. Tailscale, then `tailscale up --ssh`.
3. OpenSSH stays enabled for recovery; port 22 must be closed from a LAN device off the tailnet and restricted to intended clients in the tailnet policy.
4. Tailnet policy: the Macs and the Android device to the Pi on 22, the Pi to the Windows host on its Serve port, and no broad allow-all grant left in place.
5. Clone, then `bootstrap-linux.sh`.
6. Install the Rex package and run `rex server install` as the SSH user.
   The command installs the personal socket (`rex.socket`) and enables user lingering.
7. Run `paseo daemon set-password` and configure `daemon.listen` on the Tailscale address at port 6767.
   Run `dt setup --no-packages --no-sync` to write and enable `paseo.service`.
   See [Paseo over Tailscale](./linux-native.md#paseo-over-tailscale).
8. Memory: zram swap and a memory cap on the login user's slice.
   Install the [memory guard](./linux-native.md#2-memory-guard) with its `sudo install` commands; `linux-deadman` checks it.
   Install the [panic reboot](./linux-native.md#1-panic-reboot) in the same step.
   The [hardware watchdog](./linux-native.md#6-hardware-watchdog) is installed last, at the board, after the drill steps before it.
9. Sign in to Codex, OpenCode and Freebuff on the Pi; `freebuff login` prints a URL to open on another machine.
10. Pi-only credentials, and the list for a lost Pi: revoke the token, sign out the agent logins, remove the Tailscale node.
    See [Rebuild after a disk failure](./linux-native.md#rebuild-after-a-disk-failure).
11. `qwen-38 connect <Windows Serve URL>`, then `qwen-38 status`.
12. Automatic updates: unattended upgrades never reboot the Pi and never install a kernel, firmware or bootloader; those wait for an upgrade and reboot by hand ([no reboot into an untested boot chain](./linux-native.md#4-no-reboot-into-an-untested-boot-chain)).
    The unattended reboots that remain come from the [tailnet watchdog](./linux-native.md#tailnet-watchdog), the hardware watchdog and a kernel panic; each ends every running agent.
    Install the unattended-upgrades policy and the tailnet watchdog, and disable key expiry for the Pi's [node key](./linux-native.md#3-tailscale-node-key).
    Run [the drill](./linux-native.md#7-the-drill) at the board; install the hardware watchdog only when the drill calls for it.
13. On each Mac, run `dt remote` to install the Pi's SSH alias.
    The repo's Mac Rex config declares **Pi 400** using that alias.
    See [Rex personal server](./linux-native.md#rex-personal-server) for the endpoint.

## Acceptance on the Pi

- BOM steps, then `bootstrap-linux.sh` reports no change on a rerun; `dt` shows no drift and no pack.
- From a Mac, a Rex session opens over `ssh://`; Codex with the remote Qwen provider and OpenCode with its remote provider each complete a tool call.
- Freebuff, signed in on the Pi, completes a tool call, and its state shows in the Mac client.
- The Mac disconnects for at least 30 minutes during a running task; on reconnect the task is running or finished, with its scrollback.
- A blocked agent shows as blocked in the Mac client.
- The Android device connects through the Paseo daemon over the tailnet.
- After a power cut the Pi answers Tailscale SSH and `rex server status` is running, with no login.
- A tailnet device outside the grant cannot reach port 22, and neither can a LAN device off the tailnet.
- One bootstrap test file and `test-impact run` after a one-file edit both finish; one `tests/run.sh --fast` is timed.
- Memory with two agents running is recorded, and `BOM.md` states the limit found.

If one fails: fix that layer; do not widen credentials or add a second backend to pass.

## Rex on arm64

Run on 2026-11-17 in `ubuntu:24.04` on arm64 (Docker on an M-series Mac), as an unprivileged user, on a `git archive` copy of the repo.

- `rex-linux-arm64.tar.gz` from the preview channel matched the sha256 in the release list (`https://blob.superlogical.com/api/releases/rex/preview`).
- `install.sh --user --tarball-file` installed `rex` 0.1.0-preview.21, API revision 18 (supports 0 to 18). The Mac evidence in `PARITY.md` is from preview.14.
- `rex config check` with the unmodified `rex/init.lua`: exit 0, 178 bindings, 20 actions.
- `rex new` made a session and `rex run` a block.
- `rex/cli.sh` found no CLI, because it looks under `~/Library`.
- The archive install has no `xterm-rex` terminfo entry; the package ships it.

Not tested: running the config's actions, `rex/rex_commands.py` and the watcher on Linux; an agent-hook record; systemd, linger and logout; a Mac client over `ssh://`; a preview.14 client against a newer server; the apt package.

## Risks

- Rex is beta, and `PARITY.md` gives it a keep-or-remove date of 2026-12-11. If it goes, the Pi needs another backend.
- Without linger, logging out ends every Rex session.
- The Pi 400 has 4 GB of RAM; the number of agents it can run is measured, not assumed.
- The package rows, the agent CLIs and the Freebuff build ran in the arm64 container, not on the board.

## Later

- Wake the Windows PC over the LAN from the Pi.
- Accept incoming traffic from Windows.
- One command to hand a task from a Mac to the Pi.
- A push notice to the phone when an agent blocks.

*See also: [native Linux host](./linux-native.md) · [sequenced delivery](./linux-native-plan.md) · [Qwen endpoint](../BOM.md#qwen-inference-endpoint)*
