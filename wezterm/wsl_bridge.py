"""Linux process/file operations for the native Windows WezTerm GUI.

Invoked through wsl.exe with argument arrays, never through a Windows shell.
The zsh hook records pane identity; a GUI callback reads that pane's Linux tty
instead of mistaking wsl.exe for the program to clone.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# Linux process/TTY ownership is validated by the shared WSL runtime, not here.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wsl"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import appearance  # noqa: E402
from program_clone_lease import allocate, repository_root, rewrite, rollback, sweep_later
from project_label import agent_title  # noqa: E402
from terminal_target import open_shell, shell_identity  # noqa: E402


def pane_path(pane, metadata=False):
    if not re.fullmatch(r"\d+", pane):
        raise ValueError("pane id must be numeric")
    root = Path(os.environ["WEZTERM_AGENT_STATUS_DIR"])
    root.mkdir(parents=True, exist_ok=True)
    return root / (f"pane-{pane}.json" if metadata else pane)


def atomic_write(path, text):
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_state(pane):
    try:
        data = json.loads(pane_path(pane, True).read_text())
        if shell_identity(data["pid"]) != (data["start"], data["tty"]):
            return None
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def foreground_snapshot(pane):
    state = read_state(pane)
    if not state or not state["tty"].startswith("/dev/pts/"):
        return None
    result = subprocess.run(
        ["ps", "-t", state["tty"].removeprefix("/dev/"), "-o", "pid=,tpgid="],
        capture_output=True, text=True, timeout=5, check=False,
    )
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == fields[1]:
            process = Path("/proc") / fields[0]
            try:
                if process.stat().st_uid != os.getuid():
                    return None
                identity = shell_identity(int(fields[0]))
                if identity[1] != state["tty"]:
                    return None
                argv = [arg.decode("utf-8") for arg in (process / "cmdline").read_bytes().split(b"\0")[:-1]]
                directory = os.readlink(process / "cwd")
                if shell_identity(int(fields[0])) != identity or read_state(pane) != state:
                    return None
                return dict(pid=int(fields[0]), start=identity[0], tty=identity[1], argv=argv, directory=directory)
            except (OSError, ValueError):
                return None
    return None


def environment():
    env = dict(os.environ)
    env["PATH"] = str(Path.home() / ".local/bin") + os.pathsep + env.get("PATH", "")
    return env


def run(argv, cwd, capture=False):
    return subprocess.run(
        argv, cwd=Path(cwd).expanduser(), env=environment(),
        capture_output=capture, text=True, timeout=20, check=False,
    )


def foreground(pane):
    snapshot = foreground_snapshot(pane)
    return snapshot["argv"] if snapshot else None


def clone(pane):
    """Share lease/session policy; a GUI pane id never substitutes for Linux ownership."""
    before = foreground_snapshot(pane)
    if not before or not before["argv"]:
        raise ValueError("Cannot identify the source foreground process")
    env = environment()
    source = repository_root(env, before["directory"])
    receipt = allocate(before["argv"], env, before["directory"])
    try:
        if foreground_snapshot(pane) != before:
            raise ValueError("Clone source changed while acquiring its lease")
        root = Path(receipt.get("lease", receipt.get("cwd"))).resolve()
        relative = Path(before["directory"]).resolve().relative_to(source) if source else Path()
        destination = (root / relative).resolve()
        if not destination.is_relative_to(root):
            raise ValueError("Working directory escapes the leased worktree")
        destination.mkdir(parents=True, exist_ok=True)
        receipt["cwd"] = str(destination)
        receipt["argv"] = rewrite(before["argv"], str(destination))
    except BaseException:
        rollback(receipt, env)
        raise
    print(json.dumps(receipt))


def appearance_state_home():
    if os.environ.get("XDG_STATE_HOME"):
        return os.environ["XDG_STATE_HOME"]
    command = 'print -r -- "BOOTSTRAP_STATE=${XDG_STATE_HOME:-$HOME/.local/state}"'
    result = subprocess.run(["zsh", "-lic", command], capture_output=True, text=True, timeout=10, check=True)
    values = [line.removeprefix("BOOTSTRAP_STATE=") for line in result.stdout.splitlines()
              if line.startswith("BOOTSTRAP_STATE=")]
    if len(values) != 1 or not values[0].startswith("/"):
        raise ValueError("Cannot resolve WSL appearance directory")
    return values[0]


def repaint_native_tints(mode):
    shades = {
        "dark": {"waiting": "#4a3524", "error": "#4a2430", "done": "#24392a"},
        "light": {"waiting": "#f8e0c8", "error": "#f6d3dc", "done": "#d6eed3"},
    }
    if mode not in shades:
        raise ValueError("Invalid appearance")
    root = Path(os.environ["WEZTERM_AGENT_STATUS_DIR"])
    for record in root.glob("pane-*.json"):
        pane = record.stem.removeprefix("pane-")
        if not re.fullmatch(r"\d+", pane):
            continue
        try:
            status = pane_path(pane).read_text(encoding="utf-8").split(":", 1)[0]
            state = read_state(pane)
            if status not in shades[mode] or not state:
                continue
            fd = open_shell(state["pid"], state["start"], state["tty"])
            try:
                os.write(fd, ("\x1b]11;" + shades[mode][status] + "\x1b\\").encode())
            finally:
                os.close(fd)
        except (OSError, ValueError, KeyError):
            continue


def apply_appearance(mode, server):
    try:
        appearance.sync_wezterm(mode, server)
    finally:
        repaint_native_tints(mode)


def main():
    # Native GUI launches omit the user-installed tools that login shells put first.
    os.environ["PATH"] = environment()["PATH"]
    operation, *args = sys.argv[1:]
    if operation == "appearance-path":
        print(Path(appearance_state_home()) / "dotfiles/appearance")
        return 0
    elif operation == "herdr-refresh":
        if args:
            raise ValueError("Herdr refresh takes no arguments")
        os.environ["XDG_STATE_HOME"] = appearance_state_home()
        return subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "herdr/attach.py"),
                               "--refresh"], check=False, timeout=20).returncode
    elif operation == "appearance-apply":
        server, = args
        mode = appearance.read_mode(Path(appearance_state_home()) / "dotfiles/appearance")
        apply_appearance(mode, server)
        return 0
    elif operation == "appearance-toggle":
        server, = args
        os.environ["XDG_STATE_HOME"] = appearance_state_home()
        mode = appearance.toggle_system()
        appearance.apply_wsl_tmux(mode)
        apply_appearance(mode, server)
        print(mode)
        return 0
    elif operation == "run":
        cwd, *argv = args
        if not argv:
            raise ValueError("Missing program")
        return run(argv, cwd).returncode
    if operation == "foreground":
        print(json.dumps(foreground(args[0])))
    elif operation == "clone":
        clone(args[0])
    elif operation == "sweep":
        # The GUI asks once per clone or fan-out, after its own leases; the pool is the source pane's.
        snapshot = foreground_snapshot(args[0])
        if snapshot:
            sweep_later(environment(), snapshot["directory"])
    elif operation == "return":
        receipt = json.loads(args[0])
        if "pane" in receipt:
            raise ValueError("A native GUI allocation cannot name a tmux pane")
        if not rollback(receipt, environment()):
            return 1
    elif operation == "notify":
        verb, pane = args
        if verb not in ("waiting", "done", "processing", "idle", "error", "clear"):
            raise ValueError("Invalid status")
        path = pane_path(pane)
        attention = {"waiting": "waiting", "done": "done", "error": "error"}.get(verb)
        if attention is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, f"{attention}:{int(time.time())}\n")
        # Background hooks have no tty. The shell's identity points to its tty;
        # never guess another pane's device or print escapes into captured stdout.
        state = read_state(pane)
        if state and re.fullmatch(r"/dev/pts/\d+", state["tty"]):
            # The same tints as notify.sh: orange needs you, red failed, green finished.
            colors = {"waiting": "\x1b]11;#4a3524\x1b\\", "error": "\x1b]11;#4a2430\x1b\\",
                      "done": "\x1b]11;#24392a\x1b\\", "clear": "\x1b]111\x1b\\",
                      "processing": "\x1b]111\x1b\\", "idle": "\x1b]111\x1b\\"}
            appearance_path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "dotfiles/appearance"
            try:
                light = appearance_path.read_text(encoding="utf-8").strip() == "light"
            except OSError:
                light = False
            if light:
                colors.update({"waiting": "\x1b]11;#f8e0c8\x1b\\", "error": "\x1b]11;#f6d3dc\x1b\\",
                               "done": "\x1b]11;#d6eed3\x1b\\"})
            try:
                fd = open_shell(state["pid"], state["start"], state["tty"])
                try:
                    # OSC 1 survives ConPTY's synthetic OSC 2 process titles;
                    # pane:get_title() prefers this explicit tab title.
                    os.write(fd, ("\x1b]1;" + agent_title(verb) + "\x1b\\" + colors[verb]).encode())
                finally:
                    os.close(fd)
            except (OSError, ValueError):
                pass  # Status remains available even after its terminal closes.
    else:
        raise ValueError("Unknown bridge operation")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"wezterm WSL: {error}", file=sys.stderr)
        raise SystemExit(1) from None
