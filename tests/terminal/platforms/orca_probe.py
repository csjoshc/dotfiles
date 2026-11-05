import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any


def isolated_environment(root: Path) -> dict[str, str]:
    root = root.resolve(strict=True)
    home = root / "home"
    data = root / "data"
    temporary = root / "tmp"
    for directory in (home, data, temporary):
        directory.mkdir(mode=0o700)
    return {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "SHELL": "/bin/sh",
        "LANG": "en_US.UTF-8",
        "TMPDIR": str(temporary),
        "ZDOTDIR": str(home),
        "ORCA_USER_DATA_PATH": str(data),
        "ORCA_SERVE_USER_DATA_PATH": str(data),
        "CODEX_HOME": str(home / ".codex"),
        "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "PI_CODING_AGENT_DIR": str(home / ".omp/agent"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_DATA_HOME": str(root / "share"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def runtime_ready(status: dict[str, Any]) -> bool:
    runtime = status.get("runtime", {})
    return (
        status.get("target", {}).get("kind") == "local"
        and status.get("app", {}).get("running") is True
        and runtime.get("state") == "ready"
        and runtime.get("reachable") is True
        and isinstance(runtime.get("runtimeId"), str)
        and bool(runtime["runtimeId"])
        and status.get("graph", {}).get("state") == "ready"
    )


def hooks_disabled(status: dict[str, Any], root: Path, *, allow_errors: bool = False) -> bool:
    settings = status.get("settingsPath", "")
    if status.get("enabled") is not False or not Path(settings).resolve().is_relative_to(root / "data"):
        return False
    agents = status.get("statuses")
    if not isinstance(agents, list) or not agents:
        return False
    for agent in agents:
        path = agent.get("configPath")
        if path and not Path(path).resolve().is_relative_to(root):
            return False
        if agent.get("state") == "error" and not allow_errors:
            return False
    return True


def terminal_output_matches(
    terminal: dict[str, Any], handle: str, marker: str, project: Path, *extra: str,
) -> bool:
    lines = terminal.get("tail", [])
    expected = [marker, str(project), *extra]
    return (
        terminal.get("handle") == handle
        and terminal.get("status") == "running"
        and terminal.get("source") == "stream"
        and isinstance(lines, list)
        and any(lines[index:index + len(expected)] == expected for index in range(len(lines)))
    )


def worktree_context_errors(terminal: dict[str, Any], worktree: dict[str, Any]) -> list[str]:
    expected = {
        "executionHostId": "local",
        "worktreeId": worktree["id"],
        "worktreePath": worktree["path"],
        "branch": worktree["branch"],
    }
    return [field for field, value in expected.items() if terminal.get(field) != value]


def prepare_worktree(project: Path, env: dict[str, str]) -> Path:
    def git(*args: str) -> None:
        subprocess.run(
            ["/usr/bin/git", "-C", str(project), *args], env=env, cwd=project,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=15,
        )

    git("init", "--initial-branch=probe-source", "--template=")
    (project / "marker.txt").write_text("source\n")
    git("add", "marker.txt")
    git("-c", "user.name=Probe", "-c", "user.email=probe@example.invalid", "commit", "-m", "fixture")
    child = project.parent / "linked Ω worktree"
    git("worktree", "add", "-b", "probe-child", str(child))
    (child / "marker.txt").write_text("child\n")
    return child


def probe_worktree_routing(
    call: Callable[..., dict[str, Any]], project: Path, child: Path,
    source: dict[str, Any], handles: list[str],
) -> dict[str, Any]:
    worktree = call("worktree", "show", "--worktree", "path:" + str(child))["worktree"]
    if worktree.get("path") != str(child) or worktree.get("branch") != "refs/heads/probe-child":
        raise RuntimeError("External worktree discovery did not match the fixture's path and Git branch")
    before = call("terminal", "read", "--terminal", source["handle"])["terminal"]
    call(
        "terminal", "split", "--terminal", "term_" + str(uuid.uuid4()),
        "--direction", "horizontal", expected_error="terminal_handle_stale",
    )
    marker = "ORCA_WORKTREE_" + uuid.uuid4().hex
    command = f"printf '%s\\n' {marker}; pwd; git branch --show-current; cat marker.txt; exec sleep 180"
    direct = call(
        "terminal", "create", "--worktree", "path:" + str(child), "--command", command,
    )["terminal"]
    handles.append(direct["handle"])
    split = call(
        "terminal", "split", "--terminal", source["handle"], "--direction", "horizontal",
        "--command", f"cd -- {shlex.quote(str(child))} && {command}",
    )["split"]
    handles.append(split["handle"])
    for handle in (direct["handle"], split["handle"]):
        def child_ready(handle: str = handle) -> bool:
            return terminal_output_matches(
                call("terminal", "read", "--terminal", handle)["terminal"],
                handle, marker, child, "probe-child", "child",
            )

        wait_for(child_ready, "child worktree cwd, branch and file contents")
    listing = call("terminal", "list")
    if listing.get("truncated") is not False or "local" not in listing.get("hostScope", {}).get("hostIds", []):
        raise RuntimeError("Terminal inventory did not establish complete local coverage")
    records = {item["handle"]: item for item in listing["terminals"]}
    if worktree_context_errors(records[direct["handle"]], worktree):
        raise RuntimeError("Direct external-worktree terminal has incorrect workspace context")
    after = call("terminal", "read", "--terminal", source["handle"])["terminal"]
    identity = ("ptyId", "incarnationId", "tabId", "worktreeId", "executionHostId")
    if any(records[source["handle"]].get(key) != source.get(key) for key in identity):
        raise RuntimeError("Split or rejected operation changed the original terminal identity")
    if after.get("status") != "running" or after.get("tail") != before.get("tail"):
        raise RuntimeError("Split or rejected operation changed the original terminal output")
    if (project / "marker.txt").read_text() != "source\n":
        raise RuntimeError("Child worktree changed the source fixture file")
    observed = records[split["handle"]]
    if observed.get("tabId") != source["tabId"] or split["handle"] == source["handle"]:
        raise RuntimeError("Split did not create a distinct pane in the source tab")
    return {
        "externalWorktreeDiscovered": True,
        "directWorkspaceContextCorrect": True,
        "bothChildProcessesVerified": True,
        "sourcePreservedAfterRejectedSplit": True,
        "splitInSourceTab": True,
        "expected": {key: worktree[key] for key in ("id", "path", "branch")},
        "observedSplit": {key: observed.get(key) for key in (
            "executionHostId", "worktreeId", "worktreePath", "branch",
        )},
        "mismatches": worktree_context_errors(observed, worktree),
    }


def wait_for(check: Callable[[], bool], description: str, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.25)
    raise RuntimeError(f"Timed out: {description}")


def process_identity(pid: int) -> str:
    result = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "lstart=", "-o", "comm="],
        capture_output=True, text=True, timeout=5,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def stop_runtime(process: subprocess.Popen[str], daemon: tuple[int, str] | None) -> None:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGINT)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
    if daemon:
        pid, identity = daemon
        if identity and process_identity(pid) == identity:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            wait_for(lambda: process_identity(pid) != identity, "isolated terminal daemon stopped", 5)


def run_probe(cli: str, root: Path, *, worktrees: bool = False) -> dict[str, Any]:
    env = isolated_environment(root)
    project = root / "project"
    project.mkdir()
    child = prepare_worktree(project, env) if worktrees else None
    checks: list[str] = []
    routing = None

    def call(*args: str, expected_error: str | None = None) -> dict[str, Any]:
        result = subprocess.run(
            [cli, *args, "--json"], env=env, cwd=root, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=15,
        )
        with (root / "cli.log").open("a") as log:
            log.write(f"\n{shlex.join(args)}: exit={result.returncode}\n{result.stdout}\n{result.stderr}\n")
        reply = json.loads(result.stdout) if result.stdout.strip() else {}
        if expected_error:
            if (result.returncode == 0 or reply.get("ok") is not False
                    or reply.get("error", {}).get("code") != expected_error):
                raise RuntimeError(f"orca {' '.join(args[:2])} did not reject {expected_error}; see cli.log")
            return reply["error"]
        if result.returncode or reply.get("ok") is not True or not isinstance(reply.get("result"), dict):
            raise RuntimeError(f"orca {' '.join(args[:2])} returned no successful result; see cli.log")
        return reply["result"]

    disabled = call("agent", "hooks", "off")
    if not hooks_disabled(disabled, root, allow_errors=True):
        raise RuntimeError("Could not disable hooks in the isolated profile; runtime was not started")
    handles: list[str] = []
    daemon = None
    with (root / "serve.log").open("w") as log:
        process = subprocess.Popen(
            [cli, "serve", "--port", "0", "--no-pairing", "--json"], env=env, cwd=root,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, text=True,
        )
        try:
            def ready() -> bool:
                if process.poll() is not None:
                    raise RuntimeError(f"Isolated runtime exited {process.returncode}; see serve.log")
                return runtime_ready(call("status"))

            wait_for(ready, "local runtime and graph ready", 30)
            status = call("status")
            version = status["runtime"].get("appVersion")
            checks.append("headless_runtime_ready")
            daemon_status = call("terminal-daemon", "status")["daemon"]
            if not isinstance(daemon_status, dict) or daemon_status.get("verdict") != "live":
                raise RuntimeError("Daemon ownership is unverified; synthetic terminal was not started")
            pid = daemon_status.get("pid")
            if type(pid) is not int or pid <= 1:
                raise RuntimeError("Runtime did not identify its terminal daemon")
            identity = process_identity(pid)
            if not identity:
                raise RuntimeError("Terminal daemon disappeared before its identity was recorded")
            daemon = (pid, identity)
            if not hooks_disabled(call("agent", "hooks", "status"), root):
                raise RuntimeError("Live runtime did not confirm isolated, disabled, healthy hook configuration")
            checks.append("status_hooks_disabled")
            call("repo", "add", "--path", str(project), "--kind", "git" if worktrees else "folder")
            marker = "ORCA_PROBE_" + uuid.uuid4().hex
            terminal = call(
                "terminal", "create", "--worktree", "path:" + str(project),
                "--title", "dotfiles capability probe",
                "--command", f"printf '%s\\n' {shlex.quote(marker)}; pwd; exec sleep 180",
            )["terminal"]
            handle = terminal["handle"]
            handles.append(handle)
            if terminal.get("executionHostId") != "local":
                raise RuntimeError("Synthetic terminal was not placed on the local host")
            wait_for(
                lambda: terminal_output_matches(
                    call("terminal", "read", "--terminal", handle)["terminal"], handle, marker, project
                ),
                "synthetic output and workspace cwd",
            )
            checks.append("terminal_output_and_cwd")
            if child:
                routing = probe_worktree_routing(call, project, child, terminal, handles)
        finally:
            try:
                failures = []
                for handle in reversed(handles):
                    try:
                        closed = call("terminal", "close", "--terminal", handle)["close"]
                        if closed.get("handle") != handle or closed.get("ptyKilled") is not True:
                            failures.append(handle)
                    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
                        failures.append(handle)
                if failures:
                    raise RuntimeError("Runtime did not confirm closure of: " + ", ".join(failures))
                if handles:
                    checks.append("synthetic_terminal_closed")
            finally:
                stop_runtime(process, daemon)
    stopped = call("status")
    if stopped["app"].get("running") is not False or stopped["runtime"].get("reachable") is not False:
        raise RuntimeError("Isolated runtime remained available after shutdown")
    checks.append("isolated_runtime_stopped")
    result: dict[str, Any] = {"appVersion": version, "checks": checks, "closedTerminalCount": len(handles)}
    if routing is not None:
        result["worktreeRouting"] = routing
        result["gaps"] = (
            ["Split runs in the child worktree but remains bound to the source workspace"]
            if routing["mismatches"] else []
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe a fresh, headless Orca profile without launching agents.")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--cli", default=shutil.which("orca"))
    parser.add_argument("--worktrees", action="store_true", help="Also test independent worktree split context.")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This first live probe supports macOS only")
    if not args.cli or not args.scratch.is_dir():
        parser.error("Install stablyai/orca/orca and provide an existing scratch directory")
    os.umask(0o077)
    root = Path(tempfile.mkdtemp(prefix="orca-probe-", dir=args.scratch)).resolve()
    report: dict[str, Any] = {
        "ok": False, "fixture": str(root),
        "unverified": [
            "desktop appearance and input",
            "agent permissions and guard enforcement",
            "clone and fan-out lease semantics",
            "full scrollback export",
            "desktop persistence",
            "Windows/WSL",
            "Android pairing and reconnect",
        ],
    }
    try:
        report.update(run_probe(args.cli, root, worktrees=args.worktrees))
        report["ok"] = not report.get("gaps")
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
    (root / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
