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
  A hardware watchdog (`RuntimeWatchdogSec=` in systemd) covers that case and is not set up here.
- If the current outage cannot be recorded in `/run`, the check logs the error and takes no recovery action.
- A root filesystem that cannot be written keeps the wait at 15 minutes, because the count of reboots is not saved.
- The watchdog was added after a crash was reported when a new Freebuff terminal was started through Paseo.
  What crashed and why is not known: the Pi could not be reached to read its journal.
  If the cause was memory, swap or zram (host step 8 in [always-on Pi agent host](./linux-pi-host.md#host-steps-for-bommd)) is the fix for the cause; the watchdog and the restart policies only bring services back.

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
