# Small Ubuntu host housekeeping

On a 4 GiB host such as the Pi 400, run one heavy build or test suite at a time.
Prune confirmed disposable data weekly and after large builds, starting with completed jobs and their artifacts.
For installation and Paseo startup, see [native Linux setup](docs/linux-native.md).

## When agents share a host

Two or three agent sessions can share the Pi when most are idle or doing light work.
Allow one heavy job across the host, including jobs launched by subagents or left running after disconnect.
Agents should check the shared job list before starting a build and use the same host-wide queue for heavy jobs.
With this repo's runner, use `longrun.sh status` to inspect jobs and `--serial ubuntu-heavy:1` when starting heavy work.

Give each long-running job a name and keep its log path and stop command.
Wait for jobs you start to finish, or report the exact job, log, and stop command if the user asks to leave it running.
On reconnect, inspect existing jobs before retrying, and stop only your own stale jobs or jobs the user has identified for cleanup.
After work completes, clean up your own disposable build output once no job is using it.

## Before large builds

- Check `free -h`, `df -h /`, `df -i /`, and `systemd-cgtop -b -n 1`.
  Check for jobs already running in other sessions before starting another compiler, full test suite, or container build.
- Prefer a larger host when the build cannot fit with headroom for SSH, Tailscale, and Paseo.
  On a 4 GiB host, treat less than 2 GiB available RAM or a root filesystem at 80% as a reason to investigate before starting.
- Use the repository's long-running command workflow to record output and exit status.
  For a memory-heavy build, run the build command in a named user scope, for example with `systemd-run --user --scope --unit=project-build -p MemoryHigh=1536M -p MemoryMax=2G -- make -j1`.
  These are starting limits for a 4 GiB host.
  A build unable to fit can be killed inside the scope.
  Inspect the unit before retrying or moving the job to a larger box.
  https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html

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

## CLI tools

- **One host:** SSH with `loginctl` for login sessions, `systemctl --user` for managed jobs, and open-source `ncdu` for disk inventory.
- **Several hosts:** Run Ansible Core from a workstation over SSH for repeatable audits and reviewed cleanup.
  Use check mode for modules that support it and keep destructive tasks out of unattended runs.
  https://github.com/ansible/ansible
- **After an incident:** Start with `journalctl --list-boots`, the affected boot's journal, and existing `sar` history.
  For per-process history, consider `atop` with short retention and a sampling interval sized for the SD card.
  https://github.com/Atoptool/atop
