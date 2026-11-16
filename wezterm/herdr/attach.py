import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def write_config(config, content):
    if config.exists() and config.read_text() == content:
        return
    fd, name = tempfile.mkstemp(dir=config.parent, prefix=".config-")
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(content)
        os.replace(name, config)
    finally:
        Path(name).unlink(missing_ok=True)


def connect(env):
    from herdr_backend import Client

    client = Client(env)
    client.call("ping")
    return client


def start_server(command, env, cwd, log_path):
    log_fd = os.open(log_path, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(log_fd, "a") as log:
        process = subprocess.Popen([*command, "server"], env=env, cwd=cwd, start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    deadline = time.monotonic() + 10
    while True:
        if process.poll() is not None:
            raise ValueError("Herdr server exited; inspect " + str(log_path)) from None
        try:
            return connect(env)
        except (FileNotFoundError, ConnectionRefusedError):
            if time.monotonic() >= deadline:
                raise ValueError("Herdr server did not become ready; inspect " + str(log_path)) from None
            time.sleep(.05)


def prepare(environment, *, start=True):
    from config import render, reviewr

    sys.path.insert(0, str(ROOT.parents[1] / "herdr"))
    sys.path.insert(0, str(ROOT.parents[1] / "wsl"))
    from appearance import read_mode
    from herdr_backend import runtime_directory, session_socket
    from reviewr_plugin import link_config

    env = dict(environment)
    binary = shutil.which("herdr", path=env.get("PATH"))
    if not binary:
        raise ValueError("Herdr is not installed; install it or select WEZTERM_FRONTEND=tmux explicitly")
    home = Path(env["HOME"])
    directory = runtime_directory(env)
    config = directory / "config.toml"
    socket_path = session_socket(env)
    for key in ("HERDR_SOCKET_PATH", "HERDR_CLIENT_SOCKET_PATH", "HERDR_PANE_ID", "HERDR_ACTIVE_PANE_ID",
                "HERDR_TAB_ID", "HERDR_WORKSPACE_ID", "HERDR_ACTIVE_TAB_ID", "HERDR_ACTIVE_WORKSPACE_ID",
                "HERDR_ACTIVE_PANE_CWD", "HERDR_ENV", "TMUX", "TMUX_PANE"):
        env.pop(key, None)
    env.update(HERDR_CONFIG_PATH=str(config), HERDR_SOCKET_PATH=str(socket_path),
               DOTFILES_HERDR_ROOT=str(ROOT.parents[1] / "herdr"),
               # Panes refresh through this (wsl/herdr_commands.py appearance) so no wsl/ path
               # ever names the wezterm/ adapter.
               DOTFILES_HERDR_ATTACH=str(ROOT / "attach.sh"))
    command = [binary, "--session", "dotfiles"]
    lock_fd = os.open(directory / "attach.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if config.is_symlink():
            raise ValueError("Herdr generated config must not be a symlink")
        appearance = directory.parent / "appearance"
        try:
            fd = os.open(appearance, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as stream:
                stream.write("dark\n")
        mode = read_mode(appearance)
        write_config(config, render(mode, home))
        # reviewr's config link points here. Its macOS watcher misses an atomic replace
        # behind the link, so write in place; a torn read lasts only until the write's own event.
        theme, content = directory / "reviewr.toml", reviewr(mode)
        if not theme.exists() or theme.read_text() != content:
            fd = os.open(theme, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as stream:
                stream.write(content)
        link_config(env, theme)
        checked = subprocess.run([*command, "config", "check"], env=env, capture_output=True,
                                 text=True, timeout=10)
        if checked.returncode:
            raise ValueError("Herdr config validation failed: " + (checked.stdout + checked.stderr).strip())
        try:
            client = connect(env)
        except (FileNotFoundError, ConnectionRefusedError):
            if not start:
                return command, env
            client = start_server(command, env, home, directory / "server.log")
        client.call("plugin.link", path=str(ROOT.parents[1] / "herdr"))
        client.call("server.reload_config")
        if start and not client.call("workspace.list")["workspaces"]:
            client.call("workspace.create", cwd=str(home), focus=True)
    return command, env


def main():
    args = sys.argv[1:]
    if args not in ([], ["--refresh"]):
        raise ValueError("usage: attach.py [--refresh]")
    argv, environment = prepare(os.environ, start=not args)
    if not args:
        os.execvpe(argv[0], argv, environment)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("Herdr attach: " + str(error), file=sys.stderr)
        sys.exit(1)
