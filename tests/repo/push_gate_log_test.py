"""Catch-up, board smoke logs and failure parsing for the push gate (lib/tools/push_gate.py).  # link-ok: base package owns the repository tooling

Split from push_gate_test.py, which sits at the 600-line ratchet ceiling; the log-writing
helpers mirror that file."""

import fcntl
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling

TREE = "1" * 40
OTHER = "2" * 40
SHA = "a" * 40
ZERO = "0" * 40
BRANCH = [("refs/heads/feature", SHA)]
LISTED = """
[[failure]]
kind = "test"
match = "wsl/tests/test_flaky.py::FlakyTests::test_flake"
why = "known flake"
follow_up = "fix the race"
review_by = 2030-01-10
"""
TODAY = date(2030, 1, 1)
FAST = "tests/run.sh --fast"
BOARD_UI = "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke"
BOARD_UI_RUN = str(push_gate.impact.LONGRUN) + " start board-ui -- " + BOARD_UI


def write_log(root: Path, name: str, tree: str = TREE, command: str = "tests/run.sh --strict",
              code: int | None = 0, body: str = "pass wsl 20s\n", ran_in: Path | None = None, pid: str = "") -> Path:
    """A longrun.sh log in root's .agent-local/logs, of `command` started in `ran_in` (default: root).
    For an unfinished run, pid holds the contents of its optional .pid sidecar."""
    logs = root / ".agent-local/logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{name}.log"
    log.write_text(f"state={tree}\nlongrun: {name} in {ran_in or root}: {command} \n{body}")
    if code is not None:
        (logs / f"{name}.log.exit").write_text(f"{code}\n")
    elif pid:
        (logs / f"{name}.log.pid").write_text(pid + "\n")
    return log


def board_gate(root: Path, allowlist: str = LISTED) -> str:
    return push_gate.check(BRANCH, root, {SHA: TREE}.__getitem__, lambda sha: allowlist, lambda sha: {},
                           today=lambda: TODAY, touches_gate=lambda sha: True,
                           smoke_of=lambda sha: BOARD_UI.split(), source_of=lambda sha: "av/web/src/")


@pytest.mark.pure
def test_board_smoke_checks_selection_and_results(tmp_path):
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    root = tmp_path / "checkout"
    # A --fast log does not stand in for it, nor a different pytest selection or one on another tree.
    write_log(root, "fast", command=FAST)
    write_log(root, "full-board", command="uv run pytest -q -n 4 tests/av/board_ui")
    write_log(root, "stale", tree=OTHER, command=BOARD_UI)
    write_log(root, "elsewhere", command=BOARD_UI, ran_in=tmp_path / "primary")
    write_log(root, "malformed", command="python3 -c 'unterminated")
    assert "no finished" in board_gate(root)
    # A run in which every test skipped (no agent-browser, no Chrome, no board packages) exits 0 and proves nothing.
    write_log(root, "board-ui", command=BOARD_UI, body="sssss\n5 skipped in 1.83s\n")
    assert "suite extra_gate skipped (missing: a prerequisite; no test passed)" in board_gate(root)
    # Pytest subtest summaries include multi-word labels (`160 subtests passed`); they still count as passed.
    write_log(
        root,
        "board-ui",
        command=BOARD_UI,
        body="5 passed, 1 warning, 4 subtests passed in 10.1s\n",
    )
    assert board_gate(root) == ""
    failed = ("FAILED tests/av/board_ui/board_ui_cards_test.py::test_card - boom\n"
              "1 failed, 80 passed in 30.1s\n")
    write_log(root, "board-ui", command=BOARD_UI, code=1, body=failed)
    message = board_gate(root)
    assert "tests/av/board_ui/board_ui_cards_test.py::test_card" in message and BOARD_UI_RUN in message
    listed = LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake",
                            "tests/av/board_ui/board_ui_cards_test.py::test_card")
    assert board_gate(root, allowlist=listed) == ""
    # A failing exit that names no test is a failure no entry excuses.
    write_log(root, "board-ui", command=BOARD_UI, code=1, body="INTERNALERROR> boom\n")
    assert "suite extra_gate failed with no test id it names" in board_gate(root, allowlist=listed)


@pytest.mark.pure
def test_board_smoke_requires_journeys_that_skip_to_run(tmp_path):
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    root = tmp_path / "checkout"
    write_log(root, "board-ui", command=BOARD_UI, body="4 passed, 1 skipped in 10.1s\n")
    assert "suite extra_gate skipped (missing: 1 skipped)" in board_gate(root)


@pytest.mark.pure
def test_extra_gate_absent_section_refuses(tmp_path):
    # Checkout mode: the reader in a checkout naming no [extra_gates] section refuses
    # instead of passing silently as if the gate were disabled.
    (tmp_path / "test-impact.toml").write_text("jobs = 2\n")

    with pytest.raises(ValueError, match=r"\[extra_gates\] is missing"):
        push_gate.impact.extra_gate(tmp_path)


@pytest.mark.pure
def test_pushed_checks_feature_refs_only():
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    stdin = (
        f"refs/heads/main {SHA} refs/heads/main {OTHER}\n"
        f"refs/heads/master {SHA} refs/heads/master {OTHER}\n"
        f"(delete) {ZERO} refs/heads/old {OTHER}\n"
        f"refs/tags/v1 {SHA} refs/tags/v1 {ZERO}\n"
        f"refs/heads/feature {SHA} refs/heads/feature {ZERO}\n"
    )
    assert push_gate.pushed({}, stdin) == BRANCH


@pytest.mark.pure
@pytest.mark.parametrize(("body", "count", "test_id"), [
    pytest.param(
        "FAILED wsl/tests/test_flaky.py::test_flake - boom\n"
        "3 failed, 40 passed in 9.1s\n",
        3, "wsl/tests/test_flaky.py::test_flake", id="pytest",
    ),
    pytest.param(
        "FAIL: test_flake (wsl.tests.test_flaky.FlakyTests.test_flake)\n"
        "FAILED (failures=1, errors=1)\n",
        2, "wsl.tests.test_flaky.FlakyTests.test_flake", id="unittest",
    ),
    pytest.param(
        "ERROR wsl/tests/test_flaky.py::test_flake - setup\n"
        "1 error in 2.0s\n"
        "1 failed in 3.0s\n",
        2, "wsl/tests/test_flaky.py::test_flake", id="two-pytest-runs",
    ),
])
def test_truncated_failure_output_reports_the_missing_test_ids(body, count, test_id):
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    assert push_gate.failures(body + "fail wsl 20s\n", 1) == [
        ("suite", f"suite wsl names 1 of {count} failed tests: its log cut the output short"), ("test", test_id),
    ]


@pytest.mark.pure
@pytest.mark.parametrize(("body", "code", "expected"), [
    pytest.param(
        "skip wsl: missing: docker 1s\nstrict: wsl skipped (missing: docker)\npass skills 107s\n",
        1, [("suite", "suite wsl skipped under --strict")], id="strict",
    ),
    pytest.param(
        "skip wsl: missing: docker 1s\npass skills 107s\n",
        0, [("suite", "suite wsl skipped (missing: docker)")], id="missing-tool",
    ),
    pytest.param(
        "skip wsl: left out under --fast (no fast tier) 0s\npass skills 30s\n",
        0, [], id="intentional",
    ),
])
def test_failure_parser_distinguishes_skip_reasons(body, code, expected):
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    assert push_gate.failures(body, code) == expected


@pytest.mark.pure
def test_a_named_crash_still_refuses_a_log_with_an_allowlisted_failure(tmp_path):
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    body = (
        "FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\n"
        "1 failed, 10 passed in 5.0s\n"
    )
    crashed = "tests/bootstrap/notes_store_test.py::failed-naming-no-test"
    write_log(tmp_path, "board", command=BOARD_UI, code=1, body=body)
    assert board_gate(tmp_path, allowlist=LISTED.replace("2030-01-10", TODAY.isoformat())) == ""
    write_log(tmp_path, "board", command=BOARD_UI, code=1, body=body + f"FAILED {crashed}\n")
    message = board_gate(tmp_path)
    assert crashed in message
    assert "test_flake" not in message


@pytest.mark.pure
@pytest.mark.parametrize(("pid", "process_exists", "started", "status"), [
    pytest.param("", False, "", "died without finishing", id="missing-pid"),
    pytest.param("123 0 board", False, "", "died without finishing", id="gone"),
    pytest.param("123 0 board Mon Jan  1 00:00:00 2001", True, "Tue Jan  2 00:00:00 2001\n",
                 "died without finishing", id="reused-pid"),
    pytest.param("123 0 board Mon Jan  1 00:00:00 2001", True, "Mon Jan  1 00:00:00 2001\n",
                 "still running", id="live"),
])
def test_unfinished_board_log_reports_whether_the_job_can_finish(
    tmp_path, monkeypatch, pid, process_exists, started, status,
):
    # red-first: exempt moved unchanged from push_gate_test.py at its 600-line ceiling
    def kill(number, sig):
        assert (number, sig) == (123, 0)
        if not process_exists:
            raise ProcessLookupError

    def ps(argv, **kwargs):
        assert argv == ["ps", "-o", "lstart=", "-p", "123"]
        return subprocess.CompletedProcess(argv, 0, stdout=started)

    monkeypatch.setattr(push_gate.os, "kill", kill)
    monkeypatch.setattr(push_gate.subprocess, "run", ps)
    log = write_log(tmp_path, "board", command=BOARD_UI, code=None, pid=pid)
    message = board_gate(tmp_path)
    assert status in message and log.name in message


def test_push_and_post_merge_share_a_catch_up_during_launch(tmp_path, monkeypatch):
    impact = push_gate.impact
    monkeypatch.setattr(impact, "primary", lambda root: True)
    monkeypatch.setattr(impact, "stale_units", lambda root: {"demo": []})
    runner = tmp_path / "longrun.sh"
    runner.write_text(f'#!/bin/sh\ncase "$1" in state) echo state={TREE} ;; wait) exit 0 ;; esac\n')
    runner.chmod(0o755)
    monkeypatch.setattr(impact, "LONGRUN", runner)
    launching, competing = threading.Event(), threading.Event()
    starts = []
    published = []
    flock = fcntl.flock

    def lock(fd, mode):
        if launching.is_set():
            competing.set()
        return flock(fd, mode)

    def launch(root):
        log = root / "impact.log"
        starts.append(root)
        if launching.is_set():
            competing.set()  # Without serialization a second launch beats publication.
        launching.set()
        assert competing.wait(5)
        published.append((log, f"state={TREE}"))
        return log

    monkeypatch.setattr(fcntl, "flock", lock)
    monkeypatch.setattr(impact, "start", launch)
    monkeypatch.setattr(impact, "running", lambda root: next(iter(published), None))
    with ThreadPoolExecutor(1) as other:
        post_merge = other.submit(impact.catch_up, tmp_path)
        assert launching.wait(5)
        assert push_gate.refresh(tmp_path, TREE) == (True, "")
        assert post_merge.result() == 0
    assert starts == [tmp_path]


def test_post_merge_reports_unusable_log_directory_without_launch(tmp_path, monkeypatch, capsys):
    impact = push_gate.impact
    monkeypatch.setattr(impact, "primary", lambda root: True)
    monkeypatch.setattr(impact, "stale_units", lambda root: {"demo": []})
    blocked = tmp_path / "occupied"
    blocked.touch()
    monkeypatch.setenv("LONGRUN_DIR", str(blocked))
    assert impact.catch_up(tmp_path) == 0
    assert "could not start" in capsys.readouterr().out
