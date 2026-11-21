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
It also builds Freebuff from source with its status reporters ([BOM](../BOM.md), `freebuff/build-herdr.sh`) and links its agent templates into `~/.agents`.
The first build clones the public mirror, downloads bun and compiles; `--no-packages` skips it.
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
`av board`'s merge button asks for the owner's passkey in a small window on `http://localhost:<shell port>`, which the tunnel forwards like the board itself.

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
  The wait is 15 minutes again once the tailnet was up.
- `Stopped` (someone ran `tailscale down`), `NeedsLogin` and `NeedsMachineAuth` are left alone, because a reboot fixes none of them.
- A host without `tailscale`, `jq` or `timeout` is left alone as well.

An outage is checks in a row that find the tailnet down.
Time that no check saw is not outage time: when the last check that found it down is more than 5 minutes old, the next one begins a fresh outage.
Outage time is counted on the uptime clock, because the Pi has no clock battery and its date jumps when time sync lands.
The count of reboots is kept in `/var/lib/dotfiles-tailnet-watchdog` and the current outage in `/run/dotfiles-tailnet-watchdog`, so an outage is timed from the first check after each boot.
A reboot ends every running agent and terminal on the host.

Each check that finds the tailnet down writes one line saying how long and what happens next; read them with `journalctl -u dotfiles-tailnet-watchdog.service`.
Before network maintenance, turn it off with `sudo systemctl stop dotfiles-tailnet-watchdog.timer`, and turn it on again with `sudo systemctl start dotfiles-tailnet-watchdog.timer`.
A stopped timer stays enabled and runs again after the next boot.
To keep it off across a reboot, run `sudo systemctl disable --now dotfiles-tailnet-watchdog.timer`, and `sudo systemctl enable --now dotfiles-tailnet-watchdog.timer` to turn it on again.
After the timer is started or enabled, a check runs at once when the last one is more than a minute old, and a host that has just booted waits until it has been up for three minutes.
After more than 5 minutes off, that check begins a fresh outage, so `tailscaled` is restarted 5 minutes later and the reboot waits its full time again.
The `linux-watchdog` row in `dt` appears once the timer's unit file is installed.
It reports a copy that differs from the repo after a pull and a timer that is not enabled and active, each with the command that repairs it.

Limits:

- An outage of the Tailscale control plane, the router or the uplink looks the same as a fault on the host, so the host restarts at the intervals above until the tailnet is back.
- A machine so starved that its checks come more than 5 minutes apart begins a fresh outage at each one and is never rebooted.
- A machine that hangs hard does not run the timer.
  The hardware watchdog in the [deadman switch](#deadman-switch) covers that case.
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
| The tailnet stays down while the system runs | `tailscaled` is restarted after 5 minutes and the machine after 15 | [Tailnet watchdog](#tailnet-watchdog) |
| PID 1 or the kernel stops running | The hardware watchdog resets the board within 15 seconds | [1](#1-hardware-watchdog-and-panic-reboot) |
| The kernel panics or hits an oops | The kernel reboots after 10 seconds | [1](#1-hardware-watchdog-and-panic-reboot) |
| A runaway agent takes all the memory | The kernel kills it inside the login user's slice; system services and `tailscaled` keep their memory | [2](#2-memory-guard) |
| The Tailscale node key expires | Nothing remote: `dt` reports a key that has an expiry date while it can still be turned off | [3](#3-tailscale-node-key) |
| An unattended upgrade installs a kernel that does not boot | It installs none: the kernel and the boot chain wait for an upgrade by hand | [4](#4-no-reboot-into-an-untested-boot-chain) |
| Boot hangs before systemd, or Tailscale itself is broken | A power cycle through a smart plug | [5](#5-a-way-in-that-is-not-tailscale) |
| The boot disk dies, or what is on it no longer boots | Nothing remote: [rebuild](#rebuild-after-a-disk-failure) | none |

Each slice stands alone: the files the host gets, the commands that install them, what `dt` checks, and its limits.
Root must not load a file the login account can write, so every file is a root-owned copy made with `sudo install`, never a link into the checkout.
The `linux-deadman` row in `dt` appears once any one of these files is installed, so a host with half of them shows what is left.
For each file it reports a missing copy, a copy that differs from the repo after a pull or is a link, and a setting that is not in effect, each with the command that repairs it.
None of this has run on the Pi.
Real systemd in a container showed the watchdog interval PID 1 reports, the memory cap killing a runaway process, the apt configuration and `tailscaled`'s score.
An emulated arm64 machine running Ubuntu 26.04, with an emulated watchdog and 3.8 GiB of RAM, showed what needs a kernel of its own.
Right after the install `linux-deadman` reported nothing; with PID 1 frozen the watchdog reset the machine 16 seconds later; a `sysrq` crash rebooted it 17 seconds later; zram swap, the panic settings and the memory cap were back after both boots.
[The drill](#6-the-drill) is the list of what to prove on the board itself.

### 1. Hardware watchdog and panic reboot

```sh
sudo install -D -m 0644 ~/dotfiles/config/systemd/system.conf.d/dotfiles-deadman.conf /etc/systemd/system.conf.d/dotfiles-deadman.conf
sudo systemctl daemon-reexec
sudo install -D -m 0644 ~/dotfiles/config/sysctl.d/90-dotfiles-deadman.conf /etc/sysctl.d/90-dotfiles-deadman.conf
sudo sysctl --system
```

`RuntimeWatchdogSec=15s` makes PID 1 open `/dev/watchdog0` and ping it at least every 7.5 seconds.
When the pings stop, because PID 1 or the kernel under it no longer runs, the watchdog chip resets the board.
The Pi's chip counts 20 bits of 1/65536 second, just under 16 seconds.
The kernel driver (`drivers/watchdog/bcm2835_wdt.c`, read in Linux 6.8, in the Raspberry Pi 6.12 tree and in mainline) declares that as the longest hardware heartbeat and 15 seconds as the default timeout.
A longer interval would be accepted too, with the kernel pinging the chip in between; 15 seconds keeps the whole interval in the chip and the reset quick.
The driver is built into Ubuntu's Raspberry Pi kernels (`CONFIG_BCM2835_WDT=y` in 6.8.0-1068-raspi and 7.0.0-1023-raspi), so the device is expected to exist with no further setup.

`kernel.panic = 10` makes a kernel that panics reboot after 10 seconds, and `kernel.panic_on_oops = 1` makes an oops count as a panic.
Ubuntu's kernels are built to halt on a panic until someone pulls the plug (`CONFIG_PANIC_TIMEOUT=0`) and to carry on after an oops.

`systemctl daemon-reexec` starts PID 1 again in place, with every service left running, and makes it read `system.conf.d`; on systemd 255 and 259 it reported the interval right after.
`sysctl --system` applies every sysctl file at once; at boot `systemd-sysctl` does the same.
The row reports a PID 1 with no watchdog interval, a missing `/dev/watchdog0`, and a `kernel.panic` of 0 or a `kernel.panic_on_oops` that is off.

Limits:

- A watchdog reset is a power cut for everything that runs: agents and terminals are lost and nothing is shut down cleanly.
- A boot that hangs before systemd starts is not covered, because nothing pings the watchdog yet and nothing has armed it.
- A PID 1 that load alone stalls for 15 seconds is reset as well. If that happens, a longer interval is possible, because the kernel pings the chip itself in between.
- systemd reports the interval it was given even on a machine with no watchdog device, which is why the row also looks for the device.
- On a generic kernel Ubuntu keeps watchdog drivers from loading by themselves (`/usr/lib/modprobe.d/blacklist_linux_<version>.conf`), so the device is missing until the driver is loaded by hand. The Pi's driver is built into its kernel, so that list does not apply to it.

### 2. Memory guard

```sh
sudo apt-get install -y systemd-zram-generator
sudo install -D -m 0644 ~/dotfiles/config/systemd/zram-generator.conf /etc/systemd/zram-generator.conf
sudo systemctl daemon-reload
sudo systemctl restart systemd-zram-setup@zram0.service
sudo install -D -m 0644 ~/dotfiles/config/systemd/system/user-.slice.d/dotfiles-deadman.conf /etc/systemd/system/user-.slice.d/dotfiles-deadman.conf
sudo systemctl daemon-reload
sudo install -D -m 0644 ~/dotfiles/config/systemd/system/tailscaled.service.d/dotfiles-deadman.conf /etc/systemd/system/tailscaled.service.d/dotfiles-deadman.conf
sudo systemctl daemon-reload
sudo systemctl restart tailscaled
```

Three files, each useful without the others.

`zram-size = ram / 2` gives the host compressed swap in RAM through `systemd-zram-generator`, so idle memory is squeezed before anything is killed.
The size is a ceiling on what is stored before compression, and an empty device costs nothing.
Installing the package already turns on a device of its default size, which is also half of the RAM on this host.
The restart is what makes the device follow the file: in the emulated machine a changed size took effect after `restart` and not after `start`, and swap was on again afterwards.
The `zram` module is in `linux-modules-<version>-raspi`, which the kernel image depends on, in Ubuntu 24.04 (6.8.0-1068-raspi) and 26.04 (7.0.0-1023-raspi); neither release has a `linux-modules-extra` package for the Raspberry Pi kernel.
On a generic arm64 kernel in 24.04 the module is in `linux-modules-extra-<version>-generic`.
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

`OOMScoreAdjust=-900` makes `tailscaled` the last process the kernel kills when the whole machine, not one slice, is out of memory.
The score is set when the process starts, so the drop-in needs the restart.
Expect the restart to end Tailscale SSH sessions, including the one it is typed in, and the host to be back on the tailnet a few seconds later; systemd finishes a restart whose session is gone.
That was tried with a stand-in service, not with `tailscaled` itself.

The sums, for the 3.7 GiB (3789 MiB) a 4 GB Pi 400 has to use:

| What | MiB |
|---|---|
| The user slice at `MemoryMax=75%` | 2842 |
| Its swap at `MemorySwapMax=400M`, held in zram, if none of it compresses | 400 |
| Left for the kernel and the system services | 547 |

Swapped pages live in zram, which is RAM outside the slice's cap, so the slice can take up its cap plus the compressed size of its swap.
At 3 to 1, a ratio often quoted for process memory, the 400 MiB cost 133 MiB and 814 MiB are left.
With a swap bound of 1 GiB the same sums leave 606 MiB at 3 to 1, 435 MiB at 2 to 1 and nothing when the memory does not compress, which is why the bound is 400 MiB: the floor must not depend on what a runaway process holds.
In the emulated machine a process that held memory that does not compress was killed inside the slice at 3264 MiB; zram held 397 MiB of RAM at the most, and the machine as a whole never had less than 211 MiB available.

The row reports a host without the generator package, a `/dev/zram0` that is not active swap, a user slice without a memory cap, and a running `tailscaled` whose score is not the one in the drop-in.

Limits:

- The cap is per login user, so two users logged in at once can take twice as much. The Pi has one.
- Everything the user runs shares the cap. The kernel kills the process that holds the most memory in the slice, which is the runaway one, but an agent doing honest work can be the largest.
- System services have no cap. One of them running away ends with the kernel's machine-wide killer, which takes `tailscaled` last.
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

Limits:

- The row shows only when a deadman file is installed and someone runs `dt`; nothing sends a notice.
- A key that already expired cannot be fixed from afar: the host needs `tailscale up` typed on it.

### 4. No reboot into an untested boot chain

```sh
sudo install -D -m 0644 ~/dotfiles/config/apt/apt.conf.d/52dotfiles-deadman /etc/apt/apt.conf.d/52dotfiles-deadman
```

A reboot by a watchdog must come back on the kernel and firmware the owner last booted by hand.
`Unattended-Upgrade::Automatic-Reboot "false";` keeps unattended upgrades from rebooting the machine.
`Unattended-Upgrade::Package-Blacklist` holds back every package whose name starts with one of these, and any upgrade that would pull one in:

- Kernel images, modules and headers: `linux-image-`, `linux-modules-`, `linux-main-modules-`, `linux-headers-`, and the packages that pull in a new kernel, `linux-raspi`, `linux-generic` and `linux-virtual`.
- Firmware: `linux-firmware`, which covers `linux-firmware-raspi`, and the Pi's bootloader EEPROM, `rpi-eeprom`.
- What writes or loads the boot files: `flash-kernel`, `piboot-try`, `u-boot-`, `grub`, `shim`, `initramfs-tools` and `dracut`.

The names are from the Ubuntu 24.04 and 26.04 arm64 package indexes.
The file takes effect when it is installed: apt reads it on the next run, and the name sorts after `50unattended-upgrades`.
The row reads `apt-config dump` and reports an `Automatic-Reboot` that is not `false` or a held name that is missing, either of which means another apt file overrides this one.
`sudo unattended-upgrade --dry-run -d` lists what the next run would upgrade and what it skips.

The cost is that kernel and firmware security fixes wait until the owner installs them, near the machine:

```sh
sudo apt update
sudo apt full-upgrade
sudo reboot
```

Then confirm from another machine that the host is back on the tailnet before leaving it.

Limits:

- Only unattended upgrades are held. `apt upgrade` typed by a person or an agent installs a new kernel, which the next reboot uses.
- Other packages still rebuild the initramfs of the installed kernel when they are upgraded, so a reboot can load a rebuilt initramfs around the same kernel.

### 5. A way in that is not Tailscale

Every slice above is software on the Pi.
Put the Pi's power supply on a smart plug that a phone can switch from outside the house, and set the plug to come back on after its own power cut.
Switching it off and on power-cycles the board, and the Pi starts by itself when power returns.
That covers what nothing else here does: a boot that hangs before systemd starts, a kernel hang the watchdog missed, a shutdown that never finishes, and a `tailscaled` that is broken while the rest runs.
It does not cover a boot disk that no longer boots, an expired node key, or a home network that is down, since the plug needs that network too.
A power cut by plug is as unclean as a watchdog reset, so it is the last resort after the tailnet watchdog had its 15 minutes.

### 6. The drill

Run this on the Pi before a trip, with someone next to it, in this order.
Start with `dt` showing no problem in `linux-deadman`, `linux-watchdog`, `linux-tailscale`, `linux-paseo` and `linux-rex`, then run `sync`.
A file written less than a minute before a reset can come back empty: in the emulated machine that happened to the two files installed last, and `dt` reported them as copies that differ.
After each step wait for the host to answer `ssh pi-400 uptime` from another machine before the next one.
No step has been run on the board yet; the times are what the settings say, not measurements.

1. **Power cut.** Not yet run on the board.
   Switch the smart plug off, wait 10 seconds, switch it on.
   The Pi must boot with no key pressed and answer Tailscale SSH within a few minutes.
   Confirm with `uptime` (up for minutes), `systemctl --user is-active paseo.service rex.socket`, and `dt` with no problem.
2. **`tailscaled` killed.** Not yet run on the board.
   Run `sudo systemctl kill -s KILL tailscaled`.
   The SSH session drops; systemd starts `tailscaled` again and a new session opens within a minute.
   Confirm with `systemctl show tailscaled -p NRestarts` (one more than before) and `cat /proc/$(systemctl show tailscaled -p MainPID --value)/oom_score_adj` (prints `-900`).
3. **The tailnet down for 15 minutes.** Not yet run on the board.
   At the console, since the session over the tailnet ends with it, run `sudo systemctl mask --runtime --now tailscaled`, which stops it and keeps the watchdog's restart from bringing it back; the mask is gone after a reboot.
   `systemctl is-enabled tailscaled` must then print `masked-runtime`; anything else means the mask did not take, and `sudo systemctl unmask --runtime tailscaled` followed by `sudo systemctl start tailscaled` undoes it.
   The tailnet watchdog must reboot the Pi 15 to 16 minutes later, and the Pi must answer Tailscale SSH again after that boot.
   Confirm with `journalctl -b -1 -u dotfiles-tailnet-watchdog.service | tail -n 3` (the last line ends in `rebooting`).
4. **Paseo killed.** Not yet run on the board.
   Run `systemctl --user kill -s KILL paseo.service`.
   systemd must start it again 10 seconds later.
   Confirm with `systemctl --user show paseo.service -p ActiveState -p NRestarts` and by reconnecting from the phone.
5. **Memory exhausted inside the user slice.** Not yet run on the board.
   Run `systemd-run --user --unit=deadman-hog python3 -c 'import os, itertools; held = [os.urandom(8 << 20) for _ in itertools.count()]'`, which holds memory that does not compress.
   Open a second SSH session while it runs: it must answer.
   The kernel must kill the hog within two minutes, and Paseo, Rex and `tailscaled` must still run.
   Confirm with `systemctl --user show deadman-hog.service -p Result` (`oom-kill`), `systemctl is-active tailscaled`, and `systemctl --user reset-failed deadman-hog.service` to clear it.
6. **Kernel panic.** Not yet run on the board.
   Run `echo c | sudo tee /proc/sysrq-trigger`.
   The session freezes, the kernel reboots 10 seconds later (17 seconds from the command in the emulated machine), and the host must answer Tailscale SSH after the boot.
   Confirm with `uptime` and `journalctl --list-boots | tail -n 2` (a new boot that the old one did not shut down for).
7. **PID 1 frozen.** Not yet run on the board.
   Run `echo 1 | sudo tee /sys/fs/cgroup/init.scope/cgroup.freeze`, which stops PID 1 so that nothing pings the watchdog.
   The board must reset about 15 seconds later with no shutdown (16 seconds in the emulated machine), boot, and answer Tailscale SSH.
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
