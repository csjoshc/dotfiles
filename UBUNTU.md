# Small Ubuntu host housekeeping

On a 4 GiB host such as the Pi 400, run one heavy build or test suite at a time.
Prune confirmed disposable data weekly and after large builds, starting with completed jobs and their artifacts.
For installation and Paseo startup, see [native Linux setup](docs/linux-native.md).

## When agents share a host

Two or three agent sessions can share the Pi when most are idle or doing light work.
Allow one heavy job across the host, including jobs launched by subagents or left running after disconnect.
Agents should check the shared job list before starting a build and use the same host-wide queue for heavy jobs.
Use `~/dotfiles/skills/shared/scripts/longrun.sh status` to inspect jobs.
Run `~/dotfiles/skills/shared/scripts/longrun.sh` by its checkout path because it is outside the Pi shell's PATH.

Start every Pi heavy job with `--serial ubuntu-heavy:1` as the same login user.
The single-slot queue waits in the kernel and serves queued jobs in arrival order on the Pi.
A job that polls `status` or `flock -n` can lose the slot each time it becomes free.
Passing a larger slot count allows another job to run.

For a privileged command, put `sudo -n` inside the queued command so it uses the login user's queue.
Running longrun itself under sudo opens a separate root queue.
If sudo needs a password, `-n` fails immediately.

```sh
lr=~/dotfiles/skills/shared/scripts/longrun.sh
"$lr" start privileged-job --serial ubuntu-heavy:1 -- sudo -n sleep 8
```

Give each long-running job a name and keep its log path and stop command.
Wait for jobs you start to finish, or report the exact job, log, and stop command if the user asks to leave it running.
On reconnect, inspect existing jobs before retrying, and stop only your own stale jobs or jobs the user has identified for cleanup.
After work completes, clean up your own disposable build output once no job is using it.

## Before large builds

- Check `free -h`, `df -h /`, `df -i /`, and `systemd-cgtop -b -n 1`.
  Check for jobs already running in other sessions before starting another compiler, full test suite, or container build.
- Prefer a larger host when the build cannot fit with headroom for SSH, Tailscale, and Paseo.
  On a 4 GiB host, treat less than 2 GiB available RAM or a root filesystem at 80% as a reason to investigate before starting.

`tests/run.sh` does the same for itself on a Linux host under 6 GiB of RAM: it runs the suites one at a time inside a user scope capped at what the login user's slice has left, less 128 MiB reserved for the agents' own growth, because seven suites at once filled the Pi's slice and the kernel killed an agent, then Paseo.
A test worker killed at that cap fails the run; the agents keep their memory.

Run the build in the shared queue and a named, memory-limited user scope.

```sh
lr=~/dotfiles/skills/shared/scripts/longrun.sh
"$lr" start project-build --serial ubuntu-heavy:1 -- \
  systemd-run --user --scope --unit=project-build -p MemoryHigh=256M -p MemoryMax=256M -- make -j1
```

On the Pi, use this 256 MiB cap only when `free -m` shows at least 1280 MiB available.
That leaves at least 1 GiB available for SSH, Tailscale, Paseo, and other processes at launch.
The limits require the systemd user manager's `cgroup.controllers` file at `/sys/fs/cgroup/user.slice/user-<uid>.slice/user@<uid>.service/cgroup.controllers` to list `memory`.
The queue and limits apply only to jobs launched with those options.
https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html

Replace `/path/to/build.log` with the log path printed by the start command.
Wait for the result, inspect the queue, or stop the job as needed.

```sh
lr=~/dotfiles/skills/shared/scripts/longrun.sh
"$lr" wait /path/to/build.log
"$lr" status
"$lr" stop /path/to/build.log
```

If a build hits its limit, stop the whole build scope, confirm its processes are gone, and keep the log.
Move the build to a larger host or reduce its memory use before another attempt.

## After jobs and once a week

- Stop completed or abandoned jobs through their owning tool or named unit.
  Use `loginctl list-sessions` and `loginctl session-status ID` to check old logins.
  Terminate only a confirmed abandoned login with `loginctl terminate-session ID`, which ends all processes in that login.
  Preserve intentional tmux sessions and keep user lingering enabled for services such as Paseo.
  https://www.freedesktop.org/software/systemd/man/latest/loginctl.html
- Use `ncdu -x -rr "$HOME"` to find large directories without enabling deletion or shell commands in the browser.
  On an SD-card host, scan the relevant directory while builds are idle.
  Reclaim confirmed throwaway build output, unused dependency trees, and old tool caches first.
  Check that no job uses a directory before removing it.
  https://dev.yorhel.nl/ncdu/man
- Review old worktrees with `git worktree list` and use the repository's worktree cleanup workflow.
  Keep dirty or unmerged work, session history, credentials, and local planning files.
  Use `journalctl --disk-usage` to check log growth and keep previous-boot evidence through incident review.
  Use package-manager or container-specific previews before removing packages or images.
  Exclude volumes and user data from routine pruning.

## Job log retention

The optional user timer reports completed longrun jobs older than 30 days once a day.
It scans default log directories in the primary checkout and linked worktrees.
The report lists only paths and leaves every file in place.

Enable it from the installed `~/dotfiles` checkout.

```sh
mkdir -p ~/.config/systemd/user
ln -s ~/dotfiles/config/systemd/user/dotfiles-longrun-retention.service ~/.config/systemd/user/
ln -s ~/dotfiles/config/systemd/user/dotfiles-longrun-retention.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now dotfiles-longrun-retention.timer
```

Read the report with `journalctl --user -u dotfiles-longrun-retention.service`.
For a custom log directory, run `python3 ~/dotfiles/skills/shared/scripts/longrun_retention.py --dir <path>`.
Before reviewing a report for manual cleanup, put an empty `<job>.log.keep` beside evidence for an open PR or incident.
Keep the log, PID sidecar and exit sidecar together.
Preserve session history and service journals under their own retention policies.

## Planned automation

Validate the shared build queue and hard memory limits on the Pi before enabling pane-close or stale-session cleanup.
The canary should stop an over-limit build while SSH and Paseo remain responsive.
Storage stalls need a separate check.

There is no daily stale-session cleanup enabled.
Start any future daily review in report-only mode.
A managed session needs at least 48 hours of verified inactivity, with no attachment, active turn, running or queued job, or keep marker, to be eligible.
Recheck those conditions just before closing and skip unknown state.
Preserve session history, worktrees, and diagnostic logs.

## CLI tools

- **One host:** SSH with `loginctl` for login sessions, `systemctl --user` for managed jobs, and open-source `ncdu` for disk inventory.
- **Several hosts:** Run Ansible Core from a workstation over SSH for repeatable audits and reviewed cleanup.
  Use check mode for modules that support it and keep destructive tasks out of unattended runs.
  https://github.com/ansible/ansible
- **After an incident:** Start with `journalctl --list-boots`, the affected boot's journal, and existing `sar` history.
  For per-process history, consider `atop` with short retention and a sampling interval sized for the SD card.
  https://github.com/Atoptool/atop
