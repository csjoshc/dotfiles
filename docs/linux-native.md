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

### Run av browser tests on the Pi

Install the Playwright Chromium headless shell and its Linux runtime libraries once.
The Markdown scenarios also need `cmark-gfm`.

```sh
uv run playwright install --with-deps --only-shell chromium
```

Run the board journeys while editing, then run the full browser file before publishing a browser change.
Each pytest worker launches a browser, so use one worker on the Pi.

```sh
uv run pytest -q -p no:xdist tests/av/browser_test.py -k 'switching_boards or new_task_from or stale_confirmation'
skills/shared/scripts/longrun.sh start av-browser --serial ubuntu-heavy:1 -- uv run pytest -q -p no:xdist tests/av/browser_test.py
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
install -D -m 0755 bin/freebuff-observed "$HOME/.local/bin/freebuff-observed"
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
