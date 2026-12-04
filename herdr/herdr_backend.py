import json
import os
import re
import shlex
import socket
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path


def active(env):
    return bool(env.get("HERDR_SOCKET_PATH") and
                (env.get("HERDR_ACTIVE_PANE_ID") or env.get("HERDR_PANE_ID")))


def valid_pane(value):
    return bool(re.fullmatch(r"w[0-9A-Z]+:p[0-9A-Z]+", value))


def session_socket(env: dict) -> Path:
    """The dotfiles session's socket, for callers outside any Herdr pane (attach, the WezTerm GUI)."""
    return Path(env.get("XDG_CONFIG_HOME") or Path(env["HOME"]) / ".config") / "herdr/sessions/dotfiles/herdr.sock"


def runtime_directory(env):
    directory = Path(env.get("XDG_STATE_HOME") or Path(env["HOME"]) / ".local/state") / "dotfiles/herdr"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = directory.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ValueError("Herdr runtime directory must be private to this user")
    return directory


def identity(pane):
    return pane["pane_id"], pane["terminal_id"], pane["tab_id"]


class HerdrError(ValueError):
    def __init__(self, method, code):
        super().__init__(f"Herdr {method}: {code}")
        self.code = code


def copy_text(text):
    if sys.platform == "darwin":
        command = ["pbcopy"]
    elif os.environ.get("WSL_DISTRO_NAME"):
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                   "[Console]::InputEncoding=[Text.UTF8Encoding]::new($false); "
                   "Set-Clipboard -Value ([Console]::In.ReadToEnd())"]
    else:
        raise ValueError("clipboard delivery requires macOS or Windows/WSL")
    subprocess.run(command, input=text, encoding="utf-8", capture_output=True, check=True, timeout=10)


def read_text() -> str:
    """The clipboard's text. A server on another host reads that host's clipboard, not the client's."""
    if sys.platform == "darwin":
        command = ["pbpaste"]
    elif os.environ.get("WSL_DISTRO_NAME"):
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"]
    else:
        raise ValueError("clipboard reads require macOS or Windows/WSL")
    return subprocess.run(command, encoding="utf-8", capture_output=True, check=True, timeout=10).stdout


class Client:
    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        self.path = Path(self.env.get("HERDR_SOCKET_PATH", ""))
        if not self.path.is_absolute():
            raise ValueError("Herdr requires an explicit absolute socket path")
        self.identity = self.socket_identity()

    def socket_identity(self):
        metadata = self.path.lstat()
        if not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise ValueError("Herdr socket is not private to this user")
        return f"{self.path}:{metadata.st_dev}:{metadata.st_ino}:{metadata.st_ctime_ns}"

    def call(self, method, **params):
        if self.socket_identity() != self.identity:
            raise ValueError("Herdr server socket changed")
        request_id = uuid.uuid4().hex
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(self.path))
            client.sendall(json.dumps({"id": request_id, "method": method, "params": params}).encode() + b"\n")
            with client.makefile("rb") as stream:
                raw = stream.readline(64 * 1024 * 1024 + 1)
        if not raw.endswith(b"\n") or len(raw) > 64 * 1024 * 1024:
            raise ValueError("Herdr response is incomplete or too large")
        response = json.loads(raw)
        if self.socket_identity() != self.identity or response.get("id") != request_id:
            raise ValueError("Herdr response identity changed")
        if "error" in response:
            raise HerdrError(method, response["error"].get("code", "request_failed"))
        return response["result"]

    def current(self):
        pane = self.env.get("HERDR_ACTIVE_PANE_ID") or self.env.get("HERDR_PANE_ID")
        # Outside any pane (the WezTerm GUI's link clicks) the server's focused pane stands in.
        return self.get(pane) if pane else self.call("pane.current")["pane"]

    def get(self, pane):
        if not valid_pane(pane):
            raise ValueError("invalid Herdr pane identity")
        return self.call("pane.get", pane_id=pane)["pane"]

    def split(self, pane, cwd, direction, ratio=.5):
        self.get(pane)
        if direction not in {"right", "down"} or not 0 < ratio < 1 or not Path(cwd).is_absolute():
            raise ValueError("invalid Herdr split layout or directory")
        return self.call("pane.split", target_pane_id=pane, cwd=cwd, direction=direction,
                         ratio=1 - ratio, focus=False)["pane"]["pane_id"]

    def send_text(self, pane, text):
        self.get(pane)
        self.call("pane.send_text", pane_id=pane, text=text)

    def close(self, pane):
        self.get(pane)
        self.call("pane.close", pane_id=pane)

    def process_id(self, pane):
        self.get(pane)
        return self.call("pane.process_info", pane_id=pane)["process_info"]["shell_pid"]

    def dimensions(self, pane):
        current = self.get(pane)
        layout = self.call("pane.layout", pane_id=current["pane_id"])["layout"]
        rect = next(item["rect"] for item in layout["panes"] if item["pane_id"] == current["pane_id"])
        return rect["width"], rect["height"]

    def history(self, pane):
        for _ in range(3):
            before = self.get(pane)
            scroll = before["scroll"]
            end = {"row": scroll["max_offset_from_bottom"] + scroll["viewport_rows"] - 1, "col": 0}
            try:
                first = self.call("pane.copy_motion", pane_id=pane, cursor=end, motion="line_end")
                last = self.call("pane.copy_motion", pane_id=pane, cursor=end, motion="line_end",
                                 content_revision=first["content_revision"])
                text = self.call("pane.selection.read", pane_id=pane, anchor={"row": 0, "col": 0},
                                 cursor=last["cursor"], content_revision=last["content_revision"])["text"]
            except HerdrError as error:
                if error.code not in {"stale_content", "copy_motion_unavailable", "selection_unavailable"}:
                    raise
                continue
            after = self.get(pane)
            if (before["terminal_id"] == after["terminal_id"] and
                    all(scroll[key] == after["scroll"][key] for key in ("max_offset_from_bottom", "viewport_rows"))):
                return text
        raise ValueError("Herdr history changed during export; pause output and retry")

    def launch(self, cwd, argv, **placement):
        """Run argv exactly, with no shell, in a pane the runtime plugin opens at placement."""
        if not Path(cwd).is_absolute() or not argv or not all(isinstance(arg, str) and "\0" not in arg for arg in argv):
            raise ValueError("invalid Herdr process launch")
        result = self.call("plugin.pane.open", plugin_id="dotfiles.runtime", entrypoint="launch", cwd=cwd,
                           env={"DOTFILES_HERDR_ARGV": json.dumps(argv)}, **placement)
        pane = result["plugin_pane"]["pane"]["pane_id"]
        self.call("pane.rename", pane_id=pane, label="")
        return pane

    def spawn(self, target, cwd, direction, argv, ratio=.5):
        target = self.get(target)["pane_id"]
        if direction not in {"right", "down"} or not 0 < ratio < 1:
            raise ValueError("invalid Herdr process launch")
        pane = self.launch(cwd, argv, placement="split", target_pane_id=target, direction=direction, focus=False)
        if ratio != .5:
            root = self.call("layout.export", pane_id=pane)["layout"]["root"]

            def split_path(node, path):
                if node["type"] != "split":
                    return None
                if node["first"].get("pane_id") == target and node["second"].get("pane_id") == pane:
                    return path
                first = split_path(node["first"], [*path, False])
                return first if first is not None else split_path(node["second"], [*path, True])

            path = split_path(root, [])
            if path is None:
                raise ValueError("Herdr split layout changed; new pane retained: " + pane)
            self.call("layout.set_split_ratio", pane_id=pane, path=path, ratio=1 - ratio)
        return pane


def side_pane(mode, command, env):
    client = Client(env)
    if mode == "close":
        try:
            client.close(command)
        except HerdrError as error:
            if error.code != "pane_not_found":
                raise
        return
    origin = client.current()["pane_id"]
    cwd = os.getcwd()
    if mode == "run":
        shell = env.get("SHELL", "/bin/sh")
        pane = client.spawn(origin, cwd, "right", [shell, "-lc", command + "; exec " + shlex.quote(shell)])
    elif mode == "stage":
        if any(char in command for char in "\r\n\0"):
            raise ValueError("stage takes a single line")
        pane = client.split(origin, cwd, "right")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if client.call("pane.read", pane_id=pane, source="visible")["read"]["text"].strip():
                break
            time.sleep(.1)
        client.send_text(pane, command)
    else:
        raise ValueError("unknown side-pane mode")
    print(f"side-pane: Herdr pane {pane} ({mode})")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 4 or sys.argv[1] != "side-pane":
            raise ValueError("usage: herdr_backend.py side-pane run|stage|close COMMAND")
        side_pane(sys.argv[2], sys.argv[3], dict(os.environ))
    except (OSError, ValueError, KeyError) as error:
        print("side-pane: Herdr: " + str(error), file=sys.stderr)
        sys.exit(1)
