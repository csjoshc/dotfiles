"""Shared appearance operations for WSL terminals."""

import fcntl
import os
import subprocess
import sys
import tempfile
from pathlib import Path

MODES = frozenset(("dark", "light"))


def state_path():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "dotfiles/appearance"


def read_mode(path):
    try:
        return "light" if path.read_text(encoding="utf-8").strip() == "light" else "dark"
    except FileNotFoundError:
        return "dark"


def toggle(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / "appearance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = read_mode(path)
        mode = "dark" if previous == "light" else "light"
        fd, name = tempfile.mkstemp(prefix=".appearance-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                output.write(mode + "\n")
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)
    return mode


def repaint_tmux(command):
    def query(*args):
        return subprocess.run(command + list(args), capture_output=True, text=True, timeout=5, check=False).stdout.strip()

    for row in set(query("list-panes", "-a", "-F", "#{pane_id} #{@bootstrap_agent}").splitlines()):
        fields = row.split()
        if len(fields) != 2 or fields[1] not in ("waiting", "done", "error"):
            continue
        pane, kind = fields
        if not query("show-options", "-pqv", "-t", pane, "window-active-style"):
            continue
        tint = query("show-options", "-gqv", "@th_tint_" + kind)
        if not tint:
            continue
        dim = query("show-options", "-gwv", "window-style")
        subprocess.run(command + ["set-option", "-p", "-t", pane, "window-style", dim + ",bg=" + tint],
                       capture_output=True, timeout=5, check=True)
        subprocess.run(command + ["set-option", "-p", "-t", pane, "window-active-style", "bg=" + tint],
                       capture_output=True, timeout=5, check=True)


def sync_wezterm(mode, server=None):
    if mode not in MODES:
        raise ValueError("Invalid appearance")
    wezterm_tmux = ["tmux", "-L", server or os.environ.get("WEZTERM_TMUX_SERVER") or "wezterm"]
    # The server's own tmux.conf publishes its directory; a server without it is not ours to repaint,
    # and asking the server keeps this shared module out of the wezterm/ folder's layout.
    published = subprocess.run(wezterm_tmux + ["show-environment", "-g", "WEZTERM_TMUX_DIR"],
                               capture_output=True, text=True, timeout=5, check=False).stdout.strip()
    directory = published.removeprefix("WEZTERM_TMUX_DIR=")
    if not published.startswith("WEZTERM_TMUX_DIR=") or not directory:
        return
    result = subprocess.run(wezterm_tmux + ["source-file", f"{directory}/theme-{mode}.conf"],
                            capture_output=True, timeout=5, check=False)
    if result.returncode == 0:
        repaint_tmux(wezterm_tmux)


def apply_wsl_tmux(mode):
    root = Path(__file__).resolve().parent
    subprocess.run(["tmux", "source-file", str(root / f"theme-{mode}.conf")],
                   capture_output=True, timeout=5, check=False)


def toggle_system():
    return toggle(state_path())


def main():
    if sys.argv[1:] != ["toggle"]:
        raise ValueError("Expected toggle")
    mode = toggle_system()
    apply_wsl_tmux(mode)
    sync_wezterm(mode)
    print(mode)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"appearance: {error}", file=sys.stderr)
        raise SystemExit(1) from None
