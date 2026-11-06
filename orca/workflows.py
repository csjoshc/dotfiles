import importlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wsl"))
leases = importlib.import_module("program_clone_lease")
procinfo = importlib.import_module("procinfo")
_spec = importlib.util.spec_from_file_location(
    "orca_terminal_policy", Path(__file__).resolve().parents[1] / "iterm2/lib/agent.py",
)
assert _spec and _spec.loader
terminal_policy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(terminal_policy)
SHELLS = terminal_policy.SHELLS - {"login"}


class WorkflowRefusal(ValueError):
    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def launch_argv(argv, directory):
    if (not isinstance(argv, list) or not argv
            or not all(isinstance(arg, str) and "\0" not in arg for arg in argv)
            or not isinstance(directory, str) or not directory.startswith("/")
            or any(char in directory for char in "\0\r\n")):
        raise ValueError("Unavailable program arguments or directory")
    first = leases.codex_arg_start(argv)
    name = Path(argv[0]).name
    if first is not None:
        command = ["codex", *argv[first:]]
    elif name in {"claude", "omp", "opencode"}:
        command = [name, *argv[1:]]
    else:
        raise WorkflowRefusal("unsupported_process", "Unverified agent executable; clone refused")
    if name == "claude" and any(
        arg.split("=", 1)[0] in {
            "--resume", "-r", "--continue", "-c", "--session-id", "--fork-session",
        } or arg.startswith("-r") and not arg.startswith("--")
        for arg in command[1:]
    ):
        raise WorkflowRefusal(
            "unsupported_resume", "Claude saved-session cloning needs a verified distinct-session fork",
        )
    try:
        leases.validate_session_launch(command)
    except ValueError as error:
        raise WorkflowRefusal("unsupported_resume", "Saved-session cloning is unsupported") from error
    return leases.rewrite(command, directory)


def launch_command(argv, directory):
    return "cd -- " + shlex.quote(directory) + " && " + shlex.join(launch_argv(argv, directory))


def inspect(terminal, *, root_pid, pids=None, reader=procinfo, uid=None):
    if not isinstance(terminal, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", terminal):
        raise ValueError("Invalid terminal handle")
    uid = os.getuid() if uid is None else uid
    if type(root_pid) is not int or root_pid <= 0:
        raise ValueError("An authoritative terminal root is required")
    if pids is None:
        output = subprocess.run(
            ["ps", "-u", str(uid), "-o", "pid=,ppid="], capture_output=True,
            text=True, check=True, timeout=4,
        ).stdout
        parents = dict(tuple(map(int, line.split())) for line in output.splitlines())
        selected = {root_pid}
        while children := {pid for pid, parent in parents.items() if parent in selected} - selected:
            selected.update(children)
        pids = selected
    rows = {}
    for pid in pids:
        try:
            info = reader.stat(pid)
            if info.uid != uid:
                continue
            rows[pid] = info
        except FileNotFoundError:
            continue
    root = rows.get(root_pid)
    if not root or root.tty == "0":
        raise WorkflowRefusal("stale_ownership", "Terminal root ownership is unavailable")
    argv_root = reader.argv(root_pid)
    shell = Path(argv_root[0]).name.lstrip("-") if argv_root else ""
    shell_executable = reader.executable(root_pid)
    # macOS /bin/sh dispatches to /bin/bash without changing its sh argv.
    system_sh = sys.platform == "darwin" and shell == "sh" and shell_executable == "/bin/bash"
    if shell not in SHELLS or (Path(shell_executable).name != shell and not system_sh):
        raise WorkflowRefusal("unsupported_process", "Terminal root is not a verified shell")
    pid = root.tpgid
    front = rows.get(pid)
    if not front or front.tty != root.tty or front.tpgid != pid:
        raise WorkflowRefusal("stale_ownership", "Foreground process does not own the terminal")
    ancestor, visited = pid, set()
    while ancestor != root_pid:
        if ancestor in visited or ancestor not in rows:
            raise WorkflowRefusal("stale_ownership", "Foreground process is outside the shell ancestry")
        visited.add(ancestor)
        ancestor = rows[ancestor].ppid
    argv, executable, directory = reader.argv(pid), reader.executable(pid), reader.cwd(pid)
    if not argv or not directory.startswith("/") or any(c in directory for c in "\0\r\n"):
        raise ValueError("Foreground process facts are unavailable")
    name = Path(argv[0]).name.lstrip("-")
    kind, agent, exit_text = "unknown", None, None
    if name in SHELLS:
        if (pid == root_pid
                and all(arg in {"-l", "-i", "-il", "-li", "--login", "--interactive"} for arg in argv[1:])
                and len([info for info in rows.values() if info.tty == root.tty]) == 1
                and not any(info.ppid == root_pid for info in rows.values())):
            kind = "shell"
    elif name in {"codex", "claude", "omp", "opencode"} and Path(executable).name == name:
        kind, agent = "agent", name
        exit_text = {"claude": "/exit", "codex": "/quit"}.get(name)
    elif leases.codex_arg_start(argv) == 2 and Path(executable).name in {"node", "nodejs"}:
        kind, agent, exit_text = "agent", "codex", "/quit"
    if (reader.stat(root_pid) != root or reader.stat(pid) != front
            or any(reader.stat(ancestor) != rows[ancestor] for ancestor in visited)):
        raise WorkflowRefusal("stale_ownership", "Terminal process changed during inspection")
    return {
        "terminal": terminal, "root_pid": root_pid, "root_start": root.start,
        "pid": pid, "start": front.start, "tty": front.tty, "directory": directory,
        "argv": argv, "executable": executable, "kind": kind, "agent": agent,
        "exit_text": exit_text, "shell_command": "cd -- " + shlex.quote(directory),
    }


def dispatch(operation, payload):
    if operation == "grid":
        cols, rows = payload["cols"], payload["viewportRows"]
        if any(type(value) is not int or not 1 <= value <= 10000 for value in (cols, rows)):
            raise ValueError("Invalid terminal dimensions")
        columns, rows = terminal_policy.fan_grid(cols, rows)
        return {"columns": columns, "rows": rows}
    if operation == "inspect":
        return inspect(payload["terminal"], root_pid=payload["root_pid"])
    if operation in {"validate", "allocate"}:
        proof = payload["proof"]
        current = inspect(proof["terminal"], root_pid=proof["root_pid"])
        if operation == "validate":
            return {"matches": current == proof}
        if current != proof:
            raise WorkflowRefusal("stale_ownership", "Source process changed; no lease allocated")
        if current["kind"] != "agent":
            raise WorkflowRefusal("unsupported_process", "Foreground process is unsupported")
        argv = launch_argv(current["argv"], current["directory"])
        receipt = leases.allocate(argv, dict(os.environ), cwd=current["directory"])
        try:
            receipt["command"] = launch_command(receipt.pop("argv"), receipt["lease"])
            if inspect(proof["terminal"], root_pid=proof["root_pid"]) != proof:
                raise WorkflowRefusal("stale_ownership", "Source process changed during allocation")
            return receipt
        except BaseException:
            leases.rollback(receipt, dict(os.environ))
            raise
    if operation == "rollback":
        receipt = payload["receipt"]
        required = {"lease", "lease_id", "holder", "revision"}
        if (not required.issubset(receipt) or set(receipt) - required - {"command"}
                or not all(isinstance(receipt[key], str) and receipt[key] for key in required)
                or not receipt["lease"].startswith("/")
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", receipt["lease_id"])
                or not re.fullmatch(r"bootstrap-fanout-[a-f0-9]{32}", receipt["holder"])):
            raise ValueError("Invalid owned allocation receipt")
        return {"returned": leases.rollback(
            {key: receipt[key] for key in required}, dict(os.environ),
        )}
    raise ValueError("Unsupported workflow operation")


def main(stdin=None, stdout=None):
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    try:
        text = stdin.read(1024 * 1024 + 1)
        if len(text.encode("utf-8")) > 1024 * 1024:
            raise ValueError("Workflow request is too large")
        request = json.loads(text)
        if (not isinstance(request, dict) or set(request) != {"operation", "payload"}
                or request["operation"] not in {"inspect", "validate", "allocate", "rollback", "grid"}
                or not isinstance(request["payload"], dict)):
            raise ValueError("Invalid workflow request")
        result = dispatch(request["operation"], request["payload"])
        response = {"ok": True, "result": result}
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        response = {"ok": False, "error": "Workflow safety check failed"}
        if isinstance(error, WorkflowRefusal):
            response["reason"] = error.reason
    json.dump(response, stdout, ensure_ascii=True)
    stdout.write("\n")
    return 0 if response["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
