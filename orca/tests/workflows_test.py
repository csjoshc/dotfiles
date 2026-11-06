import importlib.util
import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location(
    "orca_workflows", Path(__file__).resolve().parents[1] / "workflows.py"
)
assert SPEC and SPEC.loader
workflows = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(workflows)
pytestmark = pytest.mark.pure


@pytest.mark.parametrize(("argv", "reason"), [
    (["claude", "--resume", "private"], "unsupported_resume"),
    (["codex", "resume", "private"], "unsupported_resume"),
    (["omp", "--continue"], "unsupported_resume"),
    (["opencode", "--session", "private"], "unsupported_resume"),
    (["vim", "private"], "unsupported_process"),
])
def test_bridge_returns_only_safe_launch_refusal_reasons(monkeypatch, argv, reason):
    monkeypatch.setattr(workflows, "dispatch", lambda *_: workflows.launch_argv(argv, "/source"))
    output = io.StringIO()
    assert workflows.main(io.StringIO('{"operation":"allocate","payload":{}}'), output) == 1
    assert json.loads(output.getvalue()) == {
        "ok": False, "error": "Workflow safety check failed", "reason": reason,
    }


def test_bridge_reports_stale_ownership_without_private_proof(monkeypatch):
    monkeypatch.setattr(workflows, "inspect", lambda *_args, **_kw: {"kind": "agent"})
    output = io.StringIO()
    request = {"operation": "allocate", "payload": {"proof": {
        "terminal": "term_source", "root_pid": 10, "argv": ["private"],
    }}}
    assert workflows.main(io.StringIO(json.dumps(request)), output) == 1
    assert json.loads(output.getvalue()) == {
        "ok": False, "error": "Workflow safety check failed", "reason": "stale_ownership",
    }


def test_clone_launch_preserves_codex_arguments_and_pins_lease_cwd():
    assert workflows.launch_command(
        ["/opt/bin/codex", "--model", "provider/model", "-C", "/source", "--", "a'b $HOME"],
        "/pool/work tree",
    ) == "cd -- '/pool/work tree' && codex --model provider/model -C '/pool/work tree' -- 'a'\"'\"'b $HOME'"


@pytest.mark.parametrize("argv", [
    ["codex", "resume", "--last"],
    ["omp", "--continue"],
    ["opencode", "--session", "ses_source"],
    ["claude", "--resume", "source"],
    ["node", "/unverified/agent.js"],
    ["vim", "/source/file"],
])
def test_unknown_or_resumed_programs_refuse_without_launch(argv):
    with pytest.raises(ValueError):
        workflows.launch_command(argv, "/pool/lease")


class ProcessReader:
    def __init__(self):
        self.rows = {
            10: (1, 20, "-zsh", "/bin/zsh"),
            20: (10, 20, "/bin/codex", "/bin/codex"),
        }
        self.keys = []

    def stat(self, pid):
        parent, front, _, _ = self.rows[pid]
        return SimpleNamespace(uid=501, ppid=parent, tty="42", tpgid=front, start=f"{pid}.1")

    def argv(self, pid):
        return [self.rows[pid][2]]

    def executable(self, pid):
        return self.rows[pid][3]

    def environ(self, pid, keys):
        self.keys.append(keys)
        return {"ORCA_TERMINAL_HANDLE": "term_source"}

    def cwd(self, pid):
        return "/source/nested"


def test_inspection_binds_foreground_generation_to_one_local_terminal():
    reader = ProcessReader()
    result = workflows.inspect("term_source", root_pid=10, pids=[10, 20], reader=reader, uid=501)
    assert result == {
        "terminal": "term_source", "root_pid": 10, "root_start": "10.1",
        "pid": 20, "start": "20.1", "tty": "42", "directory": "/source/nested",
        "argv": ["/bin/codex"], "executable": "/bin/codex", "kind": "agent",
        "agent": "codex", "exit_text": "/quit",
        "shell_command": "cd -- /source/nested",
    }
    assert reader.keys == []


def test_owned_root_does_not_depend_on_macos_shell_environment():
    reader = ProcessReader()
    reader.rows = {10: (1, 10, "-zsh", "/bin/zsh")}
    reader.environ = lambda *_: {}
    assert workflows.inspect(
        "term_source", root_pid=10, pids=[10], reader=reader, uid=501,
    )["kind"] == "shell"


def test_macos_system_sh_execs_bash_with_sh_argv(monkeypatch):
    monkeypatch.setattr(workflows.sys, "platform", "darwin")
    reader = ProcessReader()
    reader.rows = {10: (1, 10, "/bin/sh", "/bin/bash")}
    reader.argv = lambda _: ["/bin/sh", "-l"]
    assert workflows.inspect(
        "term_source", root_pid=10, pids=[10], reader=reader, uid=501,
    )["kind"] == "shell"


def test_inspection_reads_only_owned_root_descendants(monkeypatch):
    reader = ProcessReader()
    reader.environ = lambda *_: pytest.fail("Environment is not ownership evidence")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args, 0, stdout="10 1\n20 10\n99 1"))
    assert workflows.inspect("term_source", root_pid=10, reader=reader, uid=501)["kind"] == "agent"


@pytest.mark.parametrize("change", ["uid", "tty", "tpgid", "start"])
def test_foreign_missing_tty_or_replaced_process_refuses(change):
    reader = ProcessReader()
    original = reader.stat
    reads = 0

    def stat(pid):
        nonlocal reads
        reads += 1
        value = original(pid)
        if change == "start" and reads > 2:
            value.start = "reused"
        elif change == "uid":
            value.uid = 999
        elif change == "tty":
            value.tty = "0"
        elif change == "tpgid" and pid == 20:
            value.tpgid = 99
        return value

    reader.stat = stat
    with pytest.raises(ValueError):
        workflows.inspect("term_source", root_pid=10, pids=[10, 20], reader=reader, uid=501)


def test_shell_with_background_work_is_not_a_bare_shell():
    reader = ProcessReader()
    reader.rows[10] = (1, 10, "-zsh", "/bin/zsh")
    reader.rows[20] = (10, 10, "/bin/sleep", "/bin/sleep")
    assert workflows.inspect(
        "term_source", root_pid=10, pids=[10, 20], reader=reader, uid=501,
    )["kind"] == "unknown"


@pytest.mark.parametrize("args,expected", [
    (["/bin/zsh", "-l"], "shell"),
    (["/bin/zsh", "-l", "-i"], "shell"),
    (["/bin/zsh", "-il"], "shell"),
    (["/bin/zsh", "-lc", "a-command"], "unknown"),
    (["/bin/zsh", "/some/script"], "unknown"),
])
def test_login_shell_flags_do_not_mistake_an_orca_shell_for_a_program(args, expected):
    reader = ProcessReader()
    reader.rows = {10: (1, 10, "/bin/zsh", "/bin/zsh")}
    reader.argv = lambda pid: args
    assert workflows.inspect(
        "term_source", root_pid=10, pids=[10], reader=reader, uid=501,
    )["kind"] == expected


def test_shell_with_a_child_on_another_tty_is_not_a_bare_shell():
    reader = ProcessReader()
    reader.rows[10] = (1, 10, "-zsh", "/bin/zsh")
    original = reader.stat

    def stat(pid):
        value = original(pid)
        if pid == 20:
            value.tty = "0"
        return value

    reader.stat = stat
    assert workflows.inspect(
        "term_source", root_pid=10, pids=[10, 20], reader=reader, uid=501,
    )["kind"] == "unknown"


def test_foreground_outside_owned_root_refuses():
    reader = ProcessReader()
    reader.rows[30] = (1, 30, "-zsh", "/bin/zsh")
    reader.rows[10] = (1, 30, "-zsh", "/bin/zsh")
    with pytest.raises(ValueError, match="ancestry"):
        workflows.inspect("term_source", root_pid=10, pids=[10, 20, 30], reader=reader, uid=501)


def test_grid_service_reuses_the_existing_terminal_cell_budget():
    assert workflows.dispatch("grid", {"cols": 160, "viewportRows": 44}) == {
        "columns": 2, "rows": 2,
    }
    assert workflows.dispatch("grid", {"cols": 1200, "viewportRows": 100}) == {
        "columns": 4, "rows": 2,
    }
    with pytest.raises(ValueError):
        workflows.dispatch("grid", {"cols": -1, "viewportRows": 44})


def test_allocate_and_return_use_the_existing_owned_treehouse_receipt(monkeypatch, tmp_path):
    source, lease, common = (tmp_path / name for name in ("source", "lease", "common"))
    for directory in (source, lease, common):
        directory.mkdir()
    reader = ProcessReader()
    reader.cwd = lambda pid: str(source)
    for name in ("stat", "argv", "executable", "environ", "cwd"):
        monkeypatch.setattr(workflows.procinfo, name, getattr(reader, name))
    monkeypatch.setattr(workflows.os, "getuid", lambda: 501)
    monkeypatch.setattr(workflows.leases.uuid, "uuid4", lambda: SimpleNamespace(hex="a" * 32))
    holder = "bootstrap-fanout-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    steps = [
        (["ps", "-u", "501", "-o", "pid=,ppid="], "10 1\n20 10"),
        (["git", "rev-parse", "--show-toplevel"], str(source)),
        (["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], str(common)),
        (["git", "rev-parse", "HEAD"], "abc"),
        (["git", "branch", "--show-current"], "feature"),
        (["treehouse", "get", "--lease", "--json", "--lease-holder", holder, "--no-fetch",
          "--base", "feature"], json.dumps({
              "path": str(lease), "lease_id": "lease_1", "lease_holder": holder,
          })),
        (["git", "rev-parse", "--show-toplevel"], str(lease)),
        (["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], str(common)),
        (["git", "rev-parse", "HEAD"], "abc"),
        (["ps", "-u", "501", "-o", "pid=,ppid="], "10 1\n20 10"),
        (["git", "status", "--porcelain=v1", "--untracked-files=normal", "--ignored",
          "--ignore-submodules=none"], ""),
        (["git", "rev-parse", "HEAD"], "abc"),
        (["treehouse", "return", str(lease), "--if-lease-id=lease_1",
          "--if-lease-holder=" + holder], ""),
    ]

    def run(argv, **kwargs):
        expected, stdout = steps.pop(0)
        assert argv == expected
        assert kwargs.get("shell", False) is False
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    proof = workflows.inspect("term_source", root_pid=10, pids=[10, 20], reader=reader, uid=501)
    receipt = workflows.dispatch("allocate", {"proof": proof})
    assert receipt == {
        "lease": str(lease), "lease_id": "lease_1", "holder": holder, "revision": "abc",
        "command": f"cd -- {lease} && codex -C {lease}",
    }
    assert workflows.dispatch("rollback", {"receipt": receipt}) == {"returned": True}
    assert steps == []
