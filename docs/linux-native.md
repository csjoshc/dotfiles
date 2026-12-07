---
tags: [linux, setup]
---
# Headless Ubuntu development host

The native bootstrap supports Ubuntu 24.04 or newer on arm64 and x86-64.
The first host is a Raspberry Pi 400 with 4 GB RAM, Ubuntu Server 26.04.1 arm64 and a USB SATA SSD boot disk.
Keep the checkout and agent credentials on the Pi, and use remote terminals from the other machines.

## Pi 400 boot disk

Keep the original microSD card out of the Pi during normal use and retain it as a fallback boot disk.
Keep the SSD's FAT boot volume labeled `SYSTEM-BOOT` so cloud-init's NoCloud datasource finds the Wi-Fi seed files.
Ubuntu mounts `/boot/firmware` by UUID, so a successful mount alone does not confirm seed discovery.

After changing the boot disk, cold boot with the card removed.
Confirm both `/` and `/boot/firmware` are on the SSD, then reconnect over Tailscale SSH, Rex, and Paseo.

## Overclock (optional)

A Pi 400 runs at 1.8 GHz with `arm_boost=1`, and at 1.5 GHz without it.
2.1 GHz is measured stable on this board and costs about 10 C at peak under a 150 s load.
Stock is a valid host, so apply this only when long CPU-bound jobs on the board matter.
Expect little from it on IO-bound or process-bound work: the SSD, the network and process starts do not get faster.

Back up `/boot/firmware/config.txt`, then add these two lines to the last `[all]` block:

```ini
arm_freq=2100
over_voltage_delta=25000
```

- `over_voltage_delta` adds microvolts to the voltage the firmware's DVFS table already picks, so automatic voltage scaling stays on.
  Setting `over_voltage` instead turns AVS off.
- Keep `over_voltage=0` and `force_turbo=0`.
  `force_turbo=1` with either voltage setting burns an OTP bit that voids the warranty, and the firmware refuses `over_voltage` above 6 without it.
- The clock only changes at boot: this kernel has no OPP nodes in its device tree and builds the cpufreq table from the firmware's minimum and maximum in 100 MHz steps, so a new value appears in `scaling_available_frequencies` on the next boot and not before.
  Writing `scaling_max_freq` on the running system does not raise the ceiling.
- The edit is a boot-chain change on a headless host, and the reboot ends every agent session ([no reboot into an untested boot chain](#4-no-reboot-into-an-untested-boot-chain)).
  A clock the board rejects leaves it unbootable until `config.txt` is edited from another machine, which is what the backup is for.

Verify it after the reboot, under a load the board actually sees:

```sh
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq   # kHz; 2100000 under load
sudo vcgencmd measure_temp                                  # the device node is root-only on this board
sudo vcgencmd get_throttled                                 # 0x0; the bits latch from boot
cat /sys/class/hwmon/hwmon1/in0_lcrit_alarm                 # 0 is no undervoltage event; the hwmon number can differ
```

Measured 2026-12-04 on this board: four CPU loops and a 4 GB `dd conv=fdatasync` for 150 s, sampled every 5 s after a 20 s settle.

| Config | Peak | Samples at the clock | Throttled |
|---|---|---|---|
| stock, 1.8 GHz | 54.5 C | 30/30 | 0x0 |
| 2.0 GHz, no extra voltage | 58.9 C | 30/30 | 0x0 |
| 2.1 GHz, `over_voltage_delta=25000` | 64.3 C | 30/30 | 0x0 |

Throttling starts at 80 C, so 2.1 GHz leaves 16 C here, and the temperature had levelled off by the end of the window.
The second step pays best: +11 % clock for 4.4 C against +5 % for 5.4 C on the third, because a flat voltage delta raises the idle voltage too.
150 s is a proxy load, not a soak: read the table as a comparison between configs, not a promise.

## Bootstrap

Use the existing SSH login over the tailnet and fast-forward the primary checkout after the bootstrap PR merges:

```sh
cd ~/dotfiles
git pull --ff-only
bash bootstrap-linux.sh --dry-run
bash bootstrap-linux.sh
export PATH="$HOME/.local/bin:$PATH"
dt
```

Run as the login user with sudo available for apt.
Ubuntu owns the system packages and Python; the distro's `/usr/bin/python3` must be 3.12 or newer.
The package lists are in `linux/native/`. Release archives are checked against the release's SHA256.
On an arm64 CPU without LSE atomics, such as the Pi 400's Cortex-A72, the bootstrap builds Gitleaks from source, because the release binary takes tens of seconds to start there ([decision](./decisions/setup-packs.md#gitleaks-is-built-from-source-on-arm64-cpus-without-lse-atomics-2026-11-20)).
That build downloads a Go toolchain into `~/.cache`, compiles for a few minutes, and removes the toolchain when it ends.
A host that already holds the release binary shows it as incompatible in `dt`: remove `~/.local/bin/gitleaks`, then run `dt setup`.
Bootstrap installs Codex and OpenCode from their official npm packages into `~/.local/bin` and configures their hooks.
Freebuff is optional: when it is installed, it is built from source with its status reporters ([BOM](../BOM.md), `freebuff/build-herdr.sh`) and its agent templates are linked into `~/.agents`; installing it is your step.
That build clones the public mirror, downloads bun and compiles; `--no-packages` skips it.
Setup links the Linux shell and shared configuration, preserves the local Git identity and credentials, and backs up differing files before linking.
Start `zsh -l` to use the shell setup. Changing the account's login shell is optional.
Check `dt` after later pulls and run `dt up` to apply components that offer automatic reconciliation.
Run `dt setup` when `linux-base` needs a relink or package install.
Sign in to each agent on the Pi after setup.
Over SSH, `freebuff login` prints a URL to open in a browser on another machine.

## av pages

Run `dt up av-runtime` on the Linux host to install AV's pinned agent adapters and passkey dependencies.
`av` runs on the Pi and opens nothing there: it prints the page URL and says on stderr that no browser opened.
Run `dt remote --serve` as the Pi account once to enable Tailscale SSH.
Tailnet policy must authorize the viewer to SSH to this account, including TCP forwarding.
The [checked-in Pi profile](../av/remote-host.json) holds the `pi-400` tailnet alias and AV's port for all the Pi's sessions, including Freebuff and Rex.
`dt remote` resolves that alias to the peer's MagicDNS name, so the repo carries no hostname and each client resolves it against its own tailnet view.
Once any old default-port pages are out of use, stop the old AV server from the Pi with `AV_PORT=7530 av server stop`.
The new port has its own signing key and state, so open a fresh board after the change.

Run `dt remote` on the browser machine.
On Windows, run it from WSL or run `python utils/tools/dt.py remote` from the Windows checkout.
WSL invokes Windows Python and Windows OpenSSH for the browser tunnel.
Complete any Tailscale sign-in the command prints.
Open the exact URL the Pi prints, or check an AV board with `dt remote --check '<board-url>'`.
The tunnel lasts until `dt remote --stop`, a connection loss, or shutdown.
Rerun `dt remote` to reconnect.
See [View pages from another machine](../skills/av/SKILL.md#view-pages-from-another-machine) for other hosts.
`av board`'s Merge dialog asks for the owner's passkey in a small window on `http://localhost:<shell port>`, which the tunnel forwards like the board itself.

### Run av browser tests on the Pi

Install the Playwright Chromium headless shell and its Linux runtime libraries once.
The Markdown scenarios also need `cmark-gfm`.

```sh
uv run playwright install --with-deps --only-shell chromium
```

Chromium's sandbox needs unprivileged user namespaces, which Ubuntu 23.10+ denies while `kernel.apparmor_restrict_unprivileged_userns` is `1`.
Give the Playwright Chromium and the headless shell an unconfined profile in `/etc/apparmor.d/` with `userns,` in it, then load it with `sudo apparmor_parser -r <file>`.
Without one, Chrome exits with `No usable sandbox`.

Run the board journeys while editing, then run the full browser directory before publishing a browser change.
Each pytest worker launches a browser, so use one worker on the Pi.

```sh
uv run pytest -q -p no:xdist tests/av/browser -k 'switching_boards or new_task_from or stale_confirmation'
lib/tools/longrun.sh start av-browser --serial ubuntu-heavy:1 -- uv run pytest -q -p no:xdist tests/av/browser
```

The separate Beads contract test in `tests/av/bd_contract_test.py` checks the fake tracker used by the browser journeys against a recorded trace and the installed `bd`.

## Paseo over Tailscale

Native Ubuntu bootstrap installs the headless Paseo CLI from npm into `~/.local/bin`.
Paseo uses the agent CLIs installed and signed in as the same account.
Configure the daemon on the host where the agents should run.

Set a daemon password with `paseo daemon set-password` before starting it.
Set `daemon.listen` in `~/.paseo/config.json` to the Pi's Tailscale IPv4 address and port `6767`.
Leave the relay off.
If you previously started Paseo by hand, run `paseo daemon stop` before switching to systemd.
Run `dt setup --no-packages --no-sync` as the SSH user to enable and start the service once the configuration exists.
On later boots, systemd runs Paseo before login and retries failed starts while the Tailscale address comes up.
systemd starts the daemon again 10 seconds after any exit, clean or not, and keeps it running when the kernel kills one process in the service for memory.
The unit sets `OOMScoreAdjust=-900`, so the kernel's own killer picks Paseo and the agents it starts last: Paseo is how its clients reach a remote host.
Every process Paseo starts inherits the score, so this protects those agents too; the user slice's cap still kills the largest of them when the slice fills.

A daemon that stays up and stops answering is the failure `Restart=always` cannot see.
On 2026-12-02 the Pi's daemon kept its port and its process for over half an hour while its event loop stalled for up to 101 seconds, so the phone timed out on every handshake and was still gone after the stall ended.
`dotfiles-paseo-health.timer` sends it one HTTP request on its `daemon.listen` address every minute: any reply, a 404 included, means its event loop ran, and the request costs milliseconds where the CLI costs seconds and is the first thing a loaded host starves.
It restarts `paseo.service` after ten checks in a row get no answer, about ten minutes after it stops serving, and a failure in the two minutes after a start does not count, because a restart is not judged while the daemon warms up.
`paseo daemon status` is not the probe: it answers from the supervisor and exits 0 even when the worker behind it times out.
The service sets `TimeoutStopSec=20s`, because a stalled daemon never runs its SIGTERM handler and would otherwise hold up its own restart.
A restart ends the agents running under it, as a power cycle would; the ten-check window is the price of not ending them for a host that is merely busy.
`StartLimitIntervalSec=1800` and `StartLimitBurst=3` stop a restart loop: after three restarts in 30 minutes systemd leaves the unit failed for a human.
A service someone stopped on purpose is left alone, and one that is already starting again is not counted until it is active.

```sh
ln -sf ~/dotfiles/config/systemd/user/dotfiles-paseo-health.service ~/.config/systemd/user/
ln -sf ~/dotfiles/config/systemd/user/dotfiles-paseo-health.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now dotfiles-paseo-health.timer
```

The timer makes its first check five minutes after boot and then every minute; each check that finds no answer writes one line, which `journalctl --user -u dotfiles-paseo-health.service` shows.

To stop it on purpose, run `systemctl --user stop paseo.service`; after `paseo daemon stop` the daemon exits cleanly and systemd starts it again.
A host set up before this policy shows `linux-paseo` as drift until `dt setup --no-packages --no-sync` rewrites the unit.
Run `dt` to see `linux-paseo` and the `linux-host` row for failed user units and headroom.
Use `systemctl --user status paseo.service` and `journalctl --user -u paseo.service` to inspect it.
In Paseo for Android, add a direct connection using that address, port and password while connected to Tailscale.
A plain SSH shell is still available using the Pi's Linux account, which may differ from the client machine's account.
[Paseo Tailscale setup](https://paseo.sh/docs/connectivity#tailscale)

## Rex personal server

Use the upstream Ubuntu package or the verified per-user arm64 tarball, putting the binary in `~/.local/bin/rex` for the SSH account.
The server runs the distribution's Rex configuration by default. This repo's Mac Rex bindings and notification watcher are Mac-specific.
[Upstream Linux installation](https://www.superlogical.com/rex/docs/linux/installation)

On the Pi, install the personal systemd socket as the SSH user. Current Rex releases enable linger as part of this command:

```sh
rex server install
loginctl show-user "$(id -un)" -p Linger
systemctl --user is-enabled rex.socket
systemctl --user is-active rex.socket
rex --timeout 30s server status
```

Expect `Linger=yes` and an enabled, active socket.
The `linux-rex` row in `dt` checks these settings.
Rex writes its own units.
In the unit text embedded in the Rex preview.22 binary, `rex.service` restarts after a failure (`Restart=on-failure`) and `rex.socket` starts the server again on the next connection.
The row reports a loaded `rex.service` with a weaker restart policy; `rex server install` writes the units again.
The personal UNIX socket is reached through the existing OpenSSH connection over the tailnet.
Restrict SSH to intended clients in the tailnet policy and keep the tested OpenSSH route available for recovery.
The Rex setup needs no public port or additional Tailscale node.
[Upstream SSH access](https://www.superlogical.com/rex/docs/linux/remote-access#ssh)

Join the Pi's tailnet and run `dt remote` to install the verified `pi-400` SSH alias and start the browser tunnel.
From WSL, the command configures the alias for both Linux `ssh` and Windows `ssh.exe`.
The repo's Mac Rex config declares **Pi 400** at `ssh://pi-400`.
Run `dt remote` again to update a previous installation, and change any manually saved Rex endpoint to `ssh://pi-400`.
Run `rex config reload` if Rex was already running, then select **Pi 400**.
Use matching Rex preview builds that support `rex.host`.
The official Rex CLI on Windows or Linux can list and control the same Rex sessions from a WezTerm or Herdr shell:

```sh
rex -S ssh://pi-400 ls
```

Rex for Mac renders Rex blocks. The CLI exposes session and block operations.
Herdr's `--remote` attaches to a Herdr server and requires Herdr on the Linux side. [Herdr remote attach](https://github.com/herdrdev/herdr/blob/master/docs/versions/0.9.5/website/src/content/docs/persistence-remote.mdx)

## Tailnet watchdog

A headless host that leaves the tailnet cannot be reached to fix it.
The watchdog is an opt-in root timer that restarts `tailscaled`, then the machine, when the tailnet stays down.
Before installing, run `tailscale status --json | jq '.BackendState, .Self.Online'` while the host is on the tailnet and expect `"Running"` and `true`.
The watchdog reads those two fields and was tested against a stand-in for that output, not the real command, so a host that prints anything else would be rebooted while healthy.
Root must not run a file the login account can write, so install root-owned copies and never link into the checkout:

```sh
sudo install -m 0755 ~/dotfiles/bin/tailnet-watchdog.sh /usr/local/sbin/dotfiles-tailnet-watchdog
sudo install -m 0644 ~/dotfiles/config/systemd/system/dotfiles-tailnet-watchdog.service /etc/systemd/system/
sudo install -m 0644 ~/dotfiles/config/systemd/system/dotfiles-tailnet-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dotfiles-tailnet-watchdog.timer
```

The timer runs the check three minutes after boot and then every minute.
The tailnet is up when `tailscale status --json` reports `BackendState` `Running` and `Self.Online` true.
Anything else is down, including a `tailscaled` that does not answer within 20 seconds.
systemd ends a check that runs longer than 5 minutes.

- Down for 5 minutes: `systemctl --no-block restart tailscaled`, once per outage.
- Down for 15 minutes: `systemctl reboot`.
- Each watchdog reboot in a row doubles the wait before the next one (15, 30, 60 minutes and so on), up to 6 hours.
  A rejected reboot request does not double the wait; the next check retries if the tailnet is still down.
  The wait is 15 minutes again once the tailnet was up.
- `Stopped` (someone ran `tailscale down`), `NeedsLogin` and `NeedsMachineAuth` are left alone, because a reboot fixes none of them.
- A host without `tailscale`, `jq` or `timeout` is left alone as well.

An outage is checks in a row that find the tailnet down.
Time that no check saw is not outage time: when the last check that found it down is more than 5 minutes old, the next one begins a fresh outage.
Outage time is counted on the uptime clock, because the Pi has no clock battery and its date jumps when time sync lands.
The count of reboots is kept in `/var/lib/dotfiles-tailnet-watchdog` and the current outage in `/run/dotfiles-tailnet-watchdog`, so an outage is timed from the first check after each boot.
A reboot ends every running agent and terminal on the host.

Each check that finds the tailnet down writes one line saying how long and what happens next; read them with `journalctl -u dotfiles-tailnet-watchdog.service`.
To check the data path as well, use `sudo systemctl edit dotfiles-tailnet-watchdog.service` and add a drop-in for an always-on peer that permits Tailscale pings from this host:

```ini
[Service]
Environment=TAILNET_WATCHDOG_PEER=100.x.y.z
```

Use the peer's actual tailnet IP.
When the backend reports online, the watchdog sends one Tailscale TSMP ping to that peer.
Five minutes of consecutive failures trigger one `tailscaled` restart.
Peer probe failures alone never reboot the host because the other device or its route may be down.
A successful probe clears the outage, and a change between peer and backend failures starts a new timer.

For a remote access outage, record UTC timestamps from an independent device that checks both Tailscale reachability and the Paseo port.
Compare those timestamps with the host's `tailscaled`, network manager and Paseo journals.
On the Pi 400, check the time service journal as well after each power cycle.
On November 30, Paseo still answered pings locally while Tailscale repeatedly reported Ashburn relay failures.
The journals do not identify where that path failed.
After a power cycle the Pi booted with a stale clock, so Tailscale rejected the control server's certificate until time synchronization.
Use `journalctl -b -o short-monotonic -u tailscaled -u chrony -u systemd-timesyncd` to order boot events across that clock jump.

Before network maintenance, turn it off with `sudo systemctl stop dotfiles-tailnet-watchdog.timer`, and turn it on again with `sudo systemctl start dotfiles-tailnet-watchdog.timer`.
A stopped timer stays enabled and runs again after the next boot.
To keep it off across a reboot, run `sudo systemctl disable --now dotfiles-tailnet-watchdog.timer`, and `sudo systemctl enable --now dotfiles-tailnet-watchdog.timer` to turn it on again.
After the timer is started or enabled, a check runs at once when the last one is more than a minute old, and a host that has just booted waits until it has been up for three minutes.
After more than 5 minutes off, that check begins a fresh outage, so `tailscaled` is restarted 5 minutes later and the reboot waits its full time again.
The `linux-watchdog` row in `dt` appears once the timer's unit file is installed.
It reports copies with stale content, wrong permissions or a non-root owner, and a timer that is not enabled and active, each with the command that repairs it.

Limits:

- An outage of the Tailscale control plane, the router or the uplink looks the same as a fault on the host, so the host restarts at the intervals above until the tailnet is back.
- A machine so starved that its checks come more than 5 minutes apart begins a fresh outage at each one and is never rebooted.
- A machine that hangs hard does not run the timer.
  The [hardware watchdog](#6-hardware-watchdog) in the deadman switch covers that case.
- If the current outage cannot be recorded in `/run`, the check logs the error and takes no recovery action.
- A root filesystem that cannot be written keeps the wait at 15 minutes, because the count of reboots is not saved.
- The watchdog was added after a crash was reported when a new Freebuff terminal was started through Paseo.
  What crashed and why is not known: the Pi could not be reached to read its journal.
  If the cause was memory, the [memory guard](#2-memory-guard) is the fix for the cause; the watchdog and the restart policies only bring services back.

## Deadman switch

The restart policies and the [tailnet watchdog](#tailnet-watchdog) need a system that still runs.
The deadman switch covers the rest: a host that hangs, panics, runs out of memory, loses its node key, or reboots into a kernel nobody has booted.
These are standing settings for an always-on headless host; there is no mode to switch on before a trip.

| Failure | What recovers from it | Slice |
|---|---|---|
| Paseo or Rex exits | systemd starts it again | [Paseo](#paseo-over-tailscale), [Rex](#rex-personal-server) |
| Paseo stays up and stops answering | Its health timer restarts it after three unanswered checks | [Paseo](#paseo-over-tailscale) |
| The tailnet stays down while the system runs | `tailscaled` is restarted after 5 minutes and the machine after 15 | [Tailnet watchdog](#tailnet-watchdog) |
| The kernel panics or hits an oops | The kernel reboots after 10 seconds | [1](#1-panic-reboot) |
| A runaway agent takes all the memory | The kernel kills the largest process inside the login user's slice; system services keep their memory | [2](#2-memory-guard) |
| The Tailscale node key expires | Nothing remote: `dt` reports a key that has an expiry date while it can still be turned off | [3](#3-tailscale-node-key) |
| An unattended upgrade installs a kernel that does not boot | It installs none: the kernel and the boot chain wait for an upgrade by hand | [4](#4-no-reboot-into-an-untested-boot-chain) |
| Boot hangs before systemd, or Tailscale itself is broken | A power cycle through a smart plug | [5](#5-a-way-in-that-is-not-tailscale) |
| PID 1 or the kernel stops running | The hardware watchdog resets the board 7.5 to 15 seconds later | [6](#6-hardware-watchdog) |
| The boot disk dies, or what is on it no longer boots | Nothing remote: [rebuild](#rebuild-after-a-disk-failure) | none |

Each slice stands alone: the files the host gets, the commands that install them, what `dt` checks, and its limits.
Install them in the order of the sections.
Slices 1, 2 and 4 can be installed over the tailnet; the hardware watchdog is installed last, with someone at the board, and never remotely.
Root must not load a file the login account can write, so every file is a root-owned copy made with `sudo install`, never a link into the checkout.
Every install block ends with `sync`: on the emulated machine described below a reset half a minute after an install left the two files installed last empty.
The `linux-deadman` row in `dt` appears once any one of these files is installed, so a host with half of them shows what is left, in install order.
For each file it reports a missing copy, a copy that differs from the repo, is a link, has a non-root owner or allows group or other writes, and a setting that is not in effect, each with the command that repairs it.

The files in slices 1, 2 and 4 are installed on the board, and the drill steps that do not need someone at the board were run on it on 2026-12-04, apart from the two that were dropped; the hardware watchdog is not installed ([results](#7-the-drill)).
Real systemd in a container (Ubuntu 26.04 and 24.04 userland on a Linux 7.0 kernel that is not Ubuntu's) showed the memory cap, a new login at the cap, the apt configuration and the watchdog interval PID 1 reports.
What needs a kernel of its own ran on an emulated arm64 machine: the Ubuntu Server 26.04 cloud image with 3.8 GiB of RAM.
Its kernel is Ubuntu's generic one (7.0.0-43-generic), not the Pi's `raspi` kernel, and its watchdog is an emulated `i6300esb`, not the Pi's chip, so every result from it below says "emulated machine" and proves the settings, not the Pi's hardware.
With every install block below run there in order, `linux-deadman` reported nothing.
[The drill](#7-the-drill) is the list of what to prove on the board itself.

### 1. Panic reboot

```sh
sudo install -D -m 0644 ~/dotfiles/config/sysctl.d/90-dotfiles-deadman.conf /etc/sysctl.d/90-dotfiles-deadman.conf
sudo sysctl --system
sync
```

`kernel.panic = 10` makes a kernel that panics reboot after 10 seconds, and `kernel.panic_on_oops = 1` makes an oops count as a panic.
Ubuntu's kernels are built to halt on a panic until someone pulls the plug and to carry on after an oops (`CONFIG_PANIC_TIMEOUT=0` and no `CONFIG_PANIC_ON_OOPS` in the `raspi` kernel configurations of 24.04 and 26.04).
`sysctl --system` applies every sysctl file at once; at boot `systemd-sysctl` does the same.
On the emulated machine (generic kernel, not the Pi's) a `sysrq` crash rebooted the machine 17 seconds after the command, and both values were back after that boot and the next.
On the board a `sysrq` crash on 2026-12-04 started the new kernel 21 seconds after the unit that wrote it, and both values were back after that boot.
A panic flushes no journal, so the proof is the boot before it: that boot ends mid-traffic with no shutdown unit, and `journalctl --list-boots` shows a new boot id after it.
The row reports a `kernel.panic` of 0 or a `kernel.panic_on_oops` that is off.

Limits:

- `kernel.panic_on_oops = 1` is a trade: any driver oops, the Wi-Fi driver's included, now reboots the board and ends every agent, where before the kernel would have carried on, possibly damaged.
- An oops or panic that repeats at every boot is a reboot loop, and nothing here stops it.
- A panic reboot is a power cut for everything that runs.

### 2. Memory guard

```sh
sudo apt-get install -y systemd-zram-generator
sudo install -D -m 0644 ~/dotfiles/config/systemd/zram-generator.conf.d/dotfiles-deadman.conf /etc/systemd/zram-generator.conf.d/dotfiles-deadman.conf
sudo systemctl daemon-reload
sudo systemctl restart systemd-zram-setup@zram0.service
sudo install -D -m 0644 ~/dotfiles/config/systemd/system/user-.slice.d/dotfiles-deadman.conf /etc/systemd/system/user-.slice.d/dotfiles-deadman.conf
sudo systemctl daemon-reload
sync
```

Two files, each useful without the other.

`zram-size = ram / 2` gives the host compressed swap in RAM through `systemd-zram-generator`, so idle memory is squeezed before anything is killed.
The size is a ceiling on what is stored before compression, and an empty device costs nothing.
The file is a drop-in: the generator's manual page in the package, `zram-generator.conf(5)`, lists `/etc/systemd/zram-generator.conf.d/*.conf` in 24.04 (1.1.2-3) and 26.04 (1.2.1-2).
The package's own file stays untouched: in 24.04 it is the conffile `/etc/systemd/zram-generator.conf`, in 26.04 it is `/usr/lib/systemd/zram-generator.conf`.
Installing the package can already turn on a device of its default size, which is also half of the RAM on this host: on the emulated machine (26.04, generic kernel, not the Pi's) it was on right after the install in one of two tries.
A drop-in that set a quarter of the RAM took effect there after the restart, so the directory is read.
The restart is what makes the device follow the file: on the emulated machine (26.04, generic kernel) a changed size took effect after `restart` and not after `start`, and swap was on again afterwards.
The restart swaps the device off first, so everything that was swapped out returns to RAM: run it when memory is not tight.
If the restart fails with a missing module, `journalctl -u systemd-zram-setup@zram0.service` says so.

The drop-in for `user-.slice` caps every login user's slice: all of that user's sessions, `tmux`, Paseo, Rex and every agent together.
With `MemoryMax=75%` the kernel kills the largest process inside the slice once the slice holds three quarters of the RAM and cannot give any back.
`MemorySwapMax=400M` bounds how much of the slice may sit in swap.
The kill happens inside the slice, so system services, `sshd` and `tailscaled` are never candidates.
`daemon-reload` puts the cap on slices that already exist, with no logout.
There is no `MemoryHigh` on purpose.
Above that line the kernel slows every process in the slice instead of killing one, and the kernel's own documentation wants a second program watching the slice to act on that; none runs here.
Measured in a container on Linux 7.0 with 2 GiB as the RAM and a process that takes memory as fast as it can: with `MemoryHigh` at 65% it was killed after 243 seconds, and until then another process in the same slice needed up to 7.5 seconds to start a command; without it the process was killed after 6 seconds and nothing else in the slice slowed down.
A system service outside the slice kept its half-second beat in both runs.

A new login lands in the same slice, so it must still work when the slice is full.
In a container with real systemd (26.04), a process held the slice at 1535 of its 1536 MiB with 373 of 400 MiB in swap; a new session opened through PAM and logind (`su -l`, which got its own session scope in the slice) had a shell in under a second and could allocate 16 MiB, and nothing was killed.
With a second process then growing past the cap, six more sessions each opened in under a tenth of a second while the kernel killed the largest process in the slice.
That largest process was the one that had been holding memory, not the one that was growing.
On the emulated machine (generic kernel, not the Pi's, with zram as its swap) a process held the slice at 2887 of its 2919 MiB; two new SSH logins each got a shell in their own session scope and ran `free -m`, in 3 seconds under emulation, and nothing was killed.
A login over SSH on the board was not tried.

The sums, for the 3.7 GiB (3789 MiB) a 4 GB Pi 400 has to use:

| What | MiB |
|---|---|
| The user slice at `MemoryMax=75%` | 2842 |
| Its swap at `MemorySwapMax=400M`, held in zram, if none of it compresses | 400 |
| Left for the kernel and the system services together | 547 |

Swapped pages live in zram, which is RAM outside the slice's cap, so the slice can take up its cap plus the compressed size of its swap.
At 3 to 1, a ratio often quoted for process memory, the 400 MiB cost 133 MiB and 814 MiB are left.
With a swap bound of 1 GiB the same sums leave 606 MiB at 3 to 1, 435 MiB at 2 to 1 and nothing when the memory does not compress, which is why the bound is 400 MiB: the floor must not depend on what a runaway process holds.
The 547 MiB is everything the kernel and the system services have, used or free, by these sums.
The measured figure is a different one: on the emulated machine (generic kernel, 3892 MiB of RAM, which is 103 MiB more than the Pi) a process holding memory that does not compress was killed inside the slice at 3264 MiB, zram held 397 MiB of RAM at the most, and the lowest free memory of the whole machine was 211 MiB.
On the Pi that floor would be about 100 MiB lower if the system services use the same.

The row reports a host without the generator package, a `/dev/zram0` that is not active swap, and a user slice whose cgroup has no `memory.max` or `memory.swap.max` limit.
It reads the cgroup files under `/sys/fs/cgroup/user.slice`, so a kernel that runs without the memory controller is reported too.

Raspberry Pi specifics, none verified on the board:

- The `zram` module is in `linux-modules-<version>-raspi`, which the kernel image depends on, by the package indexes of 24.04 (6.8.0-1068-raspi) and 26.04 (7.0.0-1023-raspi); neither release has a `linux-modules-extra` package for the `raspi` kernel.
  On a generic arm64 kernel the module is in `linux-modules-extra-<version>-generic` in 24.04 and in `linux-modules-<version>-generic` in 26.04.
  On the board it loads: `/dev/zram0` is active swap at 1.8 GiB with the drop-in installed.
- The memory controller must be enabled for the cap to exist.
  Raspberry Pi's own kernels have booted with it off; whether Ubuntu's `raspi` kernel in 26.04 enables it is not checked.
  It does on the board: `cat /sys/fs/cgroup/cgroup.controllers` lists `memory`, and the login user's slice reads `memory.max` 2971004928 (2834 MiB, 75% of 3.7 GiB) and `memory.swap.max` 419430400 (400 MiB).

Limits:

- The cap is per login user, so two users logged in at once can take twice as much.
  The Pi has one.
- Everything the user runs shares the cap.
  The kernel kills the process that holds the most memory in the slice, which is usually the runaway one, but an agent doing honest work can be the largest.
- Paseo's kill-score protection covers the processes it starts, agents included, so inside the slice they all share one score and the kernel still kills the largest of them.
- System services have no cap.
  One of them running away ends with the kernel's machine-wide killer.
- `tailscaled` gets no protection from that killer here, on purpose.
  Tailscale SSH shells are children of `tailscaled`, a kill score (`oom_score_adj`) is inherited by every child, and nothing in Tailscale's SSH code resets it (`ssh/tailssh/incubator.go` has no mention of it).
  A drop-in with `OOMScoreAdjust=-900` would put every shell opened over Tailscale SSH, and every agent started from one, at -900: a runaway process there would be killed last, after Rex and the system daemons, and alongside Paseo, which already runs at -900.
  On the board, `tailscaled` and a session opened through it both read 0 in `/proc/<pid>/oom_score_adj`, which is the baseline and cannot show whether a score set on `tailscaled` is inherited or reset by its SSH code.
  Settling that means restarting `tailscaled` at a non-zero score and opening a session through it, which ends every agent on the host, so the drop-in stays out.
- No step here restarts `tailscaled`.
- The percentages are of installed RAM, so the same file fits a host with more memory.

### 3. Tailscale node key

A node whose key expires drops off the tailnet until someone signs it in again, and the tailnet watchdog leaves a signed-out node alone on purpose, because a reboot does not fix it.
There is nothing to install.
The row reports a node key that has an expiry date, with the date; the repair is to disable key expiry for this machine at https://login.tailscale.com/admin/machines.
It reads `.Self.KeyExpiry` in `tailscale status --json`, which the Tailscale client leaves out for a key that does not expire (`ipn/ipnstate/ipnstate.go` and `ipn/ipnlocal/local.go` in its source).
The check was tested against a stand-in for that output, not the real command, so confirm the field on the host:

```sh
tailscale status --json | jq '.Self.KeyExpiry'
```

Expect a date in quotes while the key can expire and `null` once expiry is disabled.
On the board it printed `null` on 2026-12-04, and the `linux-tailscale` row is clean.

Limits:

- The row shows only when a deadman file is installed and someone runs `dt`; nothing sends a notice.
- A key that already expired cannot be fixed from afar: the host needs `tailscale up` typed on it.

### 4. No reboot into an untested boot chain

```sh
sudo install -D -m 0644 ~/dotfiles/config/apt/apt.conf.d/52dotfiles-deadman /etc/apt/apt.conf.d/52dotfiles-deadman
sync
```

A reboot by a watchdog must come back on the kernel and firmware the owner last booted by hand.
Ubuntu Server runs unattended upgrades by default.
`Unattended-Upgrade::Automatic-Reboot "false";` keeps them from rebooting the machine.
`Unattended-Upgrade::Package-Blacklist` holds back every package whose name starts with one of these, and any upgrade that would pull one in:

- Kernel images, modules and headers: `linux-image-`, `linux-modules-`, `linux-main-modules-`, `linux-headers-`, and the packages that pull in a new kernel, `linux-raspi`, `linux-generic` and `linux-virtual`.
- Firmware: `linux-firmware`, which covers `linux-firmware-raspi`, and the Pi's bootloader EEPROM, `rpi-eeprom`.
- What writes or loads the boot files: `flash-kernel`, `piboot-try`, `u-boot-`, `grub`, `shim`, `initramfs-tools` and `dracut`.

Every name exists in the Ubuntu 26.04 arm64 package index; the 24.04 index has all of them except `piboot-try`.
On the board those names are the installed ones: `linux-image-raspi` with `linux-image-7.0.0-1023-raspi` and `linux-modules-7.0.0-1023-raspi`, plus `rpi-eeprom` and `rpi-eeprom-firmware`; `flash-kernel` and `linux-headers-` are not installed there.
The file takes effect when it is installed: apt reads it on the next run, and the name sorts after `50unattended-upgrades`.
The row reads `apt-config dump` and reports an `Automatic-Reboot` that is not `false` or a held name that is missing, either of which means another apt file overrides this one.
`sudo unattended-upgrade --dry-run -d` lists what the next run would upgrade and what it skips.

Right after installing the file, and from then on whenever kernel and firmware fixes should go in, upgrade by hand, near the machine:

```sh
sudo apt update
sudo apt full-upgrade
sudo reboot
```

The first run matters because a newer kernel may already be installed and not yet booted (`/run/reboot-required` exists then), and the row cannot see that: without it the next watchdog reboot is the first boot of that kernel.
Then confirm from another machine that the host is back on the tailnet before leaving it.

Limits:

- Kernel and firmware security fixes wait until that upgrade by hand, and so does any other fix that depends on a newer held package.
- Only unattended upgrades are held.
  `apt upgrade` typed by a person or an agent installs a new kernel, which the next reboot uses.
- Packages on the way in still upgrade unattended: `wpasupplicant`, `netplan.io`, `systemd`, `openssh-server`.
  A bad one of those can cut the host off as well.
- Other packages still rebuild the initramfs of the installed kernel when they are upgraded, so a reboot can load a rebuilt initramfs around the same kernel.

### 5. A way in that is not Tailscale

Every other slice is software on the Pi.
Put the Pi's power supply on a smart plug that a phone can switch from outside the house, and set the plug to come back on after its own power cut.
Switching it off and on power-cycles the board, and the Pi is expected to start by itself when power returns, which the drill checks.
That covers what nothing else here does: a boot that hangs before systemd starts, a kernel hang the watchdog missed, a shutdown that never finishes, and a `tailscaled` that is broken while the rest runs.
It does not cover a boot disk that no longer boots, an expired node key, or a home network that is down, since the plug needs that network too.
A power cut by plug is as unclean as a watchdog reset, so it is the last resort after the tailnet watchdog had its 15 minutes.

### 6. Hardware watchdog

Install this one last, at the board, after the drill steps before it have passed, and never over the tailnet.

```sh
sudo install -D -m 0644 ~/dotfiles/config/systemd/system.conf.d/dotfiles-deadman.conf /etc/systemd/system.conf.d/dotfiles-deadman.conf
sudo systemctl daemon-reexec
sync
```

`RuntimeWatchdogSec=15s` makes PID 1 open `/dev/watchdog0` and ping it from its main loop.
When the pings stop for 15 seconds, because PID 1 or the kernel under it no longer runs, the watchdog chip resets the board.
`systemctl daemon-reexec` starts PID 1 again in place, with every service left running, and makes it read `system.conf.d`; on systemd 255 (24.04) and 259 (26.04) in a container it reported the interval right after.
On the emulated machine (generic kernel; an emulated `i6300esb` watchdog, a different device from the Pi's chip) the watchdog reset the machine 16 seconds after PID 1 was frozen.
After that reset and the next one PID 1 had the interval again but the watchdog device was absent, because its driver had been loaded by hand and Ubuntu keeps watchdog drivers from loading by themselves on generic kernels (`/usr/lib/modprobe.d/blacklist_linux_<version>.conf`); so a watchdog that is armed again after a reboot was not shown anywhere.
The row reports a PID 1 with no watchdog interval, a missing `/dev/watchdog0`, and a watchdog that is not active in `/sys/class/watchdog/watchdog0/state`.

The margin is 7.5 to 15 seconds, not 15.
PID 1 pings only from its main loop and sleeps up to half the interval between pings, so something that blocks it just before a ping is due has 7.5 seconds before the reset (`manager.c` and `watchdog.c` in systemd's source).
PID 1 blocks without pinging in two places: at boot, where the watchdog is armed before the generators run and the units are loaded, and on every `daemon-reload`, of which one apt run does many.
There is no backoff.
A boot whose generators and unit load take longer than the margin, for example on a USB SSD that is failing, is reset and tried again forever, where without the watchdog it would have come up slowly.
This is the one way this change can make the machine less reachable than doing nothing.
The emulated machine (generic kernel, not the Pi's), which runs several times slower than a real one, needed 15 seconds for one `daemon-reload` while idle; on the board, with two CPU-bound loads running, three of them took 1.24, 1.06 and 1.06 seconds ([the drill](#7-the-drill), step 7), inside the 7.5 second margin.

Do not change the 15 seconds without a test on the board.
The Pi's chip counts 20 bits of 1/65536 second, just under 16 seconds.
Read from the kernel source and not tried on hardware (`drivers/watchdog/bcm2835_wdt.c` and `watchdog_dev.c` in Linux 6.8; the driver's limits are the same in the Raspberry Pi 6.12 tree and in mainline): the kernel accepts a longer timeout, but the driver writes the timeout into the chip cut to those 20 bits, which is the timeout modulo 16 seconds, and the kernel re-arms the chip only every 8 seconds.
So 16, 32, 48 or 64 seconds would write zero, and 20 seconds would write 4.

Raspberry Pi specifics, none verified on the board:

- The watchdog device comes from the Pi's own driver, `bcm2835_wdt`, which is built into Ubuntu's `raspi` kernels (`CONFIG_BCM2835_WDT=y` in 6.8.0-1068-raspi of 24.04 and 7.0.0-1023-raspi of 26.04), so the blacklist above does not apply to it.
  On the board `/dev/watchdog0` exists with the identity `Broadcom BCM2835 Watchdog timer` and the state `inactive`, with no interval on PID 1; that the chip resets the board is what drill step 9 proves, and it has not run.

Limits:

- A watchdog reset is a power cut for everything that runs: agents and terminals are lost and nothing is shut down cleanly.
- A boot that hangs before systemd starts is not covered, because nothing has armed the watchdog yet.
- systemd reports the interval it was given even on a machine with no watchdog device, which is why the row looks at the device and its state.

Turning it off, from a keyboard at the board:

```sh
sudo rm /etc/systemd/system.conf.d/dotfiles-deadman.conf
sudo systemctl daemon-reexec
sync
```

On the emulated machine (generic kernel, a different watchdog device from the Pi's chip) the device went back to `inactive` after these commands and the machine stayed up.
If the board resets before a login is possible, the window is too short for that.
Then put the boot disk in another computer and add `systemd.watchdog_sec=off` to the single line of `cmdline.txt` on the `SYSTEM-BOOT` volume.
systemd reads that option after its configuration files (`main.c` in systemd's source), so it wins over the drop-in.
This was not tried, and that this disk keeps its kernel command line in `cmdline.txt`, as Ubuntu's Pi images do, was not checked.
Boot, remove the drop-in as above, and take the option out again.

### 7. The drill

Run this on the Pi before a trip, with someone next to it, in this order.
Before step 8, `linux-deadman` should report only the missing hardware watchdog file.
Start with `linux-watchdog`, `linux-tailscale`, `linux-paseo` and `linux-rex` clean, then run `sync`.
A file written less than a minute before a reset can come back empty: on the emulated machine (generic kernel, not the Pi's) that happened to the two files installed last, and `dt` reported them as copies that differ.
After each step wait for the host to answer `ssh pi-400 uptime` from another machine before the next one.
Run on the board on 2026-12-04: steps 1, 4, 5, 6 and 7, with their measured results on them; steps 8 and 9 have not been run.
Steps 2 and 3 were dropped that day, for the reasons on them.
Steps 1 to 6 run before the hardware watchdog is installed.

1. **Power cut.** Run on the board on 2026-12-04.
   Switch the smart plug off, wait 10 seconds, switch it on.
   The Pi must boot with no key pressed and answer Tailscale SSH within a few minutes.
   Confirm with `uptime` (up for minutes), `systemctl --user is-active paseo.service rex.socket`, and `dt` still reporting only the missing hardware watchdog file.
   Result: the plug was off for 10 seconds, the new kernel started 64 seconds after the old boot's last journal line with a new boot id and no shutdown unit in the old boot, and the board answered Tailscale SSH with all four services active at `NRestarts` 0 and the disk `clean` with no `ext4` error in the new journal.
2. **`tailscaled` killed.** Dropped on 2026-12-04.
   Run `sudo systemctl kill -s KILL tailscaled`.
   The SSH session drops; systemd is expected to start `tailscaled` again and a new session to open within a minute.
   Confirm with `systemctl show tailscaled -p NRestarts` (one more than before).
   In the new session run `cat /proc/self/oom_score_adj` and write the number down.
   Dropped because that reading cannot settle inheritance ([section 2's limits](#2-memory-guard)), and the restart is the distribution unit's own `Restart=on-failure`.
3. **The tailnet down for 15 minutes.** Dropped on 2026-12-04.
   At the console, since the session over the tailnet ends with it, run `sudo systemctl mask --runtime --now tailscaled`, which stops it and keeps the watchdog's restart from bringing it back; the mask is gone after a reboot.
   `systemctl is-enabled tailscaled` must then print `masked-runtime`; anything else means the mask did not take, and `sudo systemctl unmask --runtime tailscaled` followed by `sudo systemctl start tailscaled` undoes it.
   The tailnet watchdog must reboot the Pi 15 to 16 minutes later, and the Pi must answer Tailscale SSH again after that boot.
   Confirm with `journalctl -b -1 -u dotfiles-tailnet-watchdog.service | tail -n 3` (the last line ends in `rebooting`).
   Dropped because `tests/bootstrap/tailnet_watchdog_test.py` covers the escalation against a mocked `systemctl` (restart at 5 minutes, reboot at 15, the doubling, an untrusted record), and a clean run of `dotfiles-tailnet-watchdog.service` on the board parsed the real command's output.
   Accepted gap: the reboot arm has never fired on the board.
4. **Paseo killed.** Run on the board on 2026-12-04.
   Run `systemctl --user kill -s KILL paseo.service`.
   systemd must start it again 10 seconds later.
   Confirm with `systemctl --user show paseo.service -p ActiveState -p NRestarts` and by reconnecting from the phone.
   Result: `paseo.service` was active again 10 seconds after the kill, with `NRestarts=1`.
5. **Memory exhausted inside the user slice.** Run on the board on 2026-12-04.
   First confirm the cap exists: `cat /sys/fs/cgroup/cgroup.controllers` lists `memory`, and `cat /sys/fs/cgroup/user.slice/user-$(id -u).slice/memory.max` prints a number.
   Run `systemd-run --user --unit=deadman-hog python3 -c 'import os, itertools; held = [os.urandom(8 << 20) for _ in itertools.count()]'`, which holds memory that does not compress.
   While it runs, open a second SSH session from another machine: it must give a shell, and `free -m` must run in it.
   The kernel must kill the hog within two minutes, and Paseo, Rex and `tailscaled` must still run.
   Confirm with `systemctl --user show deadman-hog.service -p Result` (`oom-kill`), `systemctl is-active tailscaled`, and `systemctl --user reset-failed deadman-hog.service` to clear it.
   Result: the hog was killed at the slice cap with `Result=oom-kill`, and `tailscaled`, Paseo and Rex were all still active.
6. **Kernel panic.** Run on the board on 2026-12-04.
   Run `echo c | sudo tee /proc/sysrq-trigger`.
   The session freezes, the kernel reboots 10 seconds later (17 seconds from the command on the emulated machine, generic kernel), and the host must answer Tailscale SSH after the boot.
   Confirm with `uptime` and `journalctl --list-boots | tail -n 2` (a new boot that the old one did not shut down for).
   Result: the new kernel started 21 seconds after the crash unit, the old boot's journal ended on that unit with no shutdown, and the host answered Tailscale SSH with all four services back at `NRestarts` 0.
7. **Before the hardware watchdog: how long PID 1 blocks.** Run on the board on 2026-12-04.
   With two agents working, run `time sudo systemctl daemon-reload` three times.
   Each must take well under 7 seconds; if one does not, do not install the watchdog.
   Result: with two CPU-bound loads running, 1.24, 1.06 and 1.06 seconds.
8. **Install the hardware watchdog and reboot once.** Not yet run on the board.
   Run the [install block](#6-hardware-watchdog), then `sudo reboot`, and stay at the board.
   The Pi must come back and stay up.
   Confirm with `journalctl -b -g 'hardware watchdog'`, which must show `Using hardware watchdog /dev/watchdog0` (the text is from `watchdog.c` in systemd's source, and the emulated machine, on its generic kernel, logged it for its own, different watchdog device), with `cat /sys/class/watchdog/watchdog0/state` (`active`), and with `dt`.
   Do not leave until one clean boot with the watchdog armed has been seen; if the Pi resets in a loop, turn the watchdog off as [that section](#6-hardware-watchdog) says.
9. **PID 1 frozen.** Not yet run on the board.
   Run `echo 1 | sudo tee /sys/fs/cgroup/init.scope/cgroup.freeze`, which stops PID 1 so that nothing pings the watchdog.
   The board must reset 7.5 to 15 seconds later with no shutdown (16 seconds from the command on the emulated machine: generic kernel, a different watchdog device from the Pi's chip), boot, and answer Tailscale SSH.
   Confirm with `uptime`; a board that is still up after a minute has no working watchdog, and `echo 0 | sudo tee /sys/fs/cgroup/init.scope/cgroup.freeze` lets PID 1 run again.

What still cannot be recovered from afar: a boot that fails every time, a dead disk, a node key that expired unseen, and a home network or power that stays down.

## Resume the same interactive job in both frontends

Put work that needs cross-client interactive access inside one tmux session on the Pi.
From a WezTerm or Herdr shell on Windows/WSL or Mac, use:

```sh
ssh -t user@pi-tailnet-name tmux new-session -A -s dev
```

From Rex for Mac, open a terminal on the Pi's Rex host and run `tmux new-session -A -s dev` there.
When WSL uses Windows `ssh.exe` and tmux reports that the terminal does not support clear, put `env TERM=xterm-256color` before `tmux` in the remote command.
Alternatively, use a Rex CLI from either platform to create the Rex block that attaches to the same tmux session:

```sh
rex -S ssh://user@pi-tailnet-name new pi-dev -- tmux new-session -A -s dev
```

Both frontends now show the same Pi tmux panes and processes.
Use tmux's Ctrl+B, D to detach. Reopen either client and confirm the job and scrollback are still present.
The Rex socket returns after reboot; live tmux and Rex jobs require a fresh start after a host restart.

## Pi incident logging

Opt in on the Pi to keep kernel and service logs across reboots and record changes to links, addresses, and routes.
From the checkout, install the journal settings, network monitor, and optional Freebuff launcher.

```sh
sudo install -D -m 0644 config/systemd/journald.conf.d/60-pi-incident.conf /etc/systemd/journald.conf.d/60-pi-incident.conf
sudo install -D -m 0644 config/systemd/system/pi-network-events.service /etc/systemd/system/pi-network-events.service
sudo systemctl daemon-reload
sudo systemctl restart systemd-journald
sudo journalctl --flush
sudo systemctl enable --now pi-network-events.service
mkdir -p "$HOME/.local/bin"
ln -sf "$PWD/bin/freebuff-observed" "$HOME/.local/bin/freebuff-observed"
```

The journal rotates files at 64 MiB or one day, uses a 768 MiB budget, aims to leave 2 GiB free, and syncs every 30 seconds.
Retention is size-based because the Pi 400 can start with a stale clock.
On a live system, `sudo journalctl --sync` writes pending entries to disk.
A hard power cut can still lose recent entries, and measuring remote reachability requires a second tailnet device.

Run `freebuff-observed` for a controlled Freebuff launch.
It records the session's systemd scope and exit status without logging arguments or terminal output.
The scope has a 384 MiB soft threshold and a 512 MiB hard memory limit.
Existing launchers continue to use plain `freebuff` until explicitly configured to use the wrapper.

```sh
journalctl --list-boots
journalctl -b -o short-monotonic -u pi-network-events.service -u tailscaled -u chrony
journalctl -b -k -g 'oom-kill|Out of memory'
journalctl --user -b -u paseo.service
journalctl -b -t freebuff-launch
journalctl --disk-usage
```

Use `-b -1` for the previous boot.
The network log contains local addresses and routes, so redact it before sharing.
To remove the configuration, disable and stop `pi-network-events.service`, remove its unit and the journal drop-in and launcher installed above, reload systemd, and restart journald.
Existing journal files remain subject to the journal's active retention settings.
Without the drop-in, journald's default `Storage=auto` keeps writing to `/var/log/journal` while that directory exists, under the default budget (10% of the file system, at most 4 GiB).
To go back to logging in memory only, run `sudo journalctl --relinquish-var`, then `sudo rm -r /var/log/journal` (which deletes the saved logs), and restart journald.

## Rebuild after a disk failure

The Pi has no backup, so recovery from a failed boot disk is a rebuild from a blank disk.
A disk failure destroys what exists only on the Pi: unpushed branches, dirty worktrees, `.agent-local/` files and agent session history.
Push work that matters before you leave it there.

1. Install Ubuntu Server arm64 on the new disk ([Pi 400 boot disk](#pi-400-boot-disk)).
   Put the Wi-Fi seed files on a FAT boot volume labeled `SYSTEM-BOOT`.
   Give the system the login account in `user` and a machine name that resolves to the `host` alias in the [checked-in Pi profile](../av/remote-host.json).
2. In the Tailscale admin console, remove the failed disk's node before the rebuilt Pi joins.
   Then install Tailscale and run `tailscale up --ssh`.
   A Pi that joins while the old node still holds its name gets a `-1` name, which `dt remote --serve` refuses.
   [Tailscale machine names](https://tailscale.com/kb/1098/machine-names)
3. Revoke the Pi's old GitHub token, issue a new fine-grained one, and clone this repo into `~/dotfiles`.
4. Run `bash bootstrap-linux.sh`, then `dt` ([Bootstrap](#bootstrap)), then `dt remote --serve` ([av pages](#av-pages)).
5. Install Rex and run `rex server install` ([Rex personal server](#rex-personal-server)).
6. Run `paseo daemon set-password`, set `daemon.listen` to the rebuilt node's Tailscale IPv4 address, then run `dt setup --no-packages --no-sync` ([Paseo over Tailscale](#paseo-over-tailscale)).
   That address can differ from the old one, so update the connection saved in Paseo for Android as well.
7. Sign in to Codex, OpenCode and Freebuff on the Pi.
8. Run `qwen-38 connect <Windows Serve URL>`, then `qwen-38 status` ([Qwen inference endpoint](../BOM.md#qwen-inference-endpoint)).
9. On each client, run `dt remote` again, then `dt remote --check '<board-url>'`.
   The rerun replaces the host keys pinned for `pi-400`; until then the client refuses the rebuilt Pi.
10. On the Pi, run `dt` and expect no drift.

The failed disk held its credentials unencrypted.
Revoke the old GitHub token and remove the old Tailscale node.
Sign out the old Codex, OpenCode and Freebuff logins, and replace the Paseo daemon password.
Do this even when the rebuild reuses nothing from that disk.

## Acceptance

- From Windows or WSL, open SSH to the Pi and run `dt`. Expect native Linux with a clean `linux-base` and `python-tooling` after setup.
- From Windows, run the Rex CLI session listing over SSH. From the Mac Rex GUI, add the same address and open the Rex block.
- Open the shared tmux session in both clients. Print a marker and the shell PID in one, disconnect it, and observe the same PID and marker from the other.
- On a headless host, verify new SSH logins before considering any change to network access or a reboot.

The [native Linux roadmap](./linux-native-plan.md) covers future desktop and recovery work.
The [always-on Pi agent host](./linux-pi-host.md) records this host's decisions and its open steps: Rex on Linux, the `BOM.md` host steps, and the acceptance run.

### Debian development checkout

With Python 3.12+, uv, Node 22+ and npm available, run `./bootstrap-dev.sh` from the checkout. It syncs the Python development environment and builds the AV runtime used by the joined board. For tracker and browser journeys install `bd`, `agent-browser` and Chromium. From the signed hub opened by `av board --all`, choose **Open joined board**. On Debian 13 the fast suite also uses tmux, zsh, jq, Lua 5.4 and Mike Farah’s yq.
