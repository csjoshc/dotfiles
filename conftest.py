"""Hooks every pytest run in this repo loads: the testpaths in pyproject.toml and the skills tests run.sh passes.

Git in every test, and in the code under test, reads no config or template from the caller.

A `pure` test must start no process, or `-m pure` stops being the sub-second edit loop. Its setup and call
run with every way of starting one replaced by a failure that names the marker.
"""

import contextlib
import os
import subprocess
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from _pytest.terminal import TerminalReporter

# Every GIT_CONFIG_* name too. A caller in a git hook exports GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE.
CALLER_GIT = ("GIT_TEMPLATE_DIR", "XDG_CONFIG_HOME", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")

# _execute_child is what every Popen runs, so subprocess.run, check_output, os.popen and asyncio's
# subprocesses fail too, as does Popen imported by name before the patch.
SPAWNERS = (
    (subprocess.Popen, "_execute_child", "subprocess"),
    (os, "system", "os.system"),
    (os, "fork", "os.fork"),
    (os, "forkpty", "os.forkpty"),
    (os, "posix_spawn", "os.posix_spawn"),
    (os, "posix_spawnp", "os.posix_spawnp"),
)


@pytest.fixture(autouse=True, scope="session")
def git_reads_no_caller_config(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    # A fresh HOME, not GIT_CONFIG_GLOBAL: global config then follows HOME, so a test that sets its own
    # HOME (the guard tests, bootstrap.sh in a sandbox) still owns `git config --global`.
    with pytest.MonkeyPatch.context() as patch:
        for name in list(os.environ):
            if name.startswith("GIT_CONFIG") or name in CALLER_GIT:
                patch.delenv(name)
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        home = tmp_path_factory.mktemp("home")
        patch.setenv("HOME", str(home))
        # bootstrap.sh links it there too; the copies of this checkout rely on it to leave .agent-local/ out.
        (home / ".config/git").mkdir(parents=True)
        (home / ".config/git/ignore").symlink_to(Path(__file__).parent / "git/ignore")
        yield


def _refuse(how: str) -> Callable[..., None]:
    def refused(*args: object, **kwargs: object) -> None:
        # pytest.fail raises a BaseException, so a test's `except Exception` cannot swallow it.
        pytest.fail(f"a test marked pure started a process through {how}: "
                    "drop the pure marker or keep the test in-process")
    return refused


@contextlib.contextmanager
def _no_processes(item: pytest.Item) -> Iterator[None]:
    if item.get_closest_marker("pure") is None:
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        for owner, name, how in SPAWNERS:
            if hasattr(owner, name):  # fork, forkpty and posix_spawn do not exist on Windows
                patch.setattr(owner, name, _refuse(how))
        yield


# Setup too, since a fixture that starts a process slows the loop as much. Not teardown: a session
# fixture an unmarked test set up is torn down after whichever test runs last.
@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    with _no_processes(item):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    with _no_processes(item):
        return (yield)


def pytest_addoption(parser: pytest.Parser) -> None:
    # A string, because pytest 8 has no float ini type; Budgets parses it, and -o still overrides it.
    for tier, limit in (("unmarked", 2.0), ("slow", 10.0), ("e2e", 30.0)):
        parser.addini(f"budget_{tier}", f"seconds of setup plus call a {tier} test may take", type="string", default=str(limit))


def pytest_configure(config: pytest.Config) -> None:
    mode = os.environ.get("TEST_BUDGETS", "")
    if mode not in ("", "enforce"):
        raise pytest.UsageError(f"TEST_BUDGETS={mode}: the only value is enforce, which fails a run over budget")
    if not hasattr(config, "workerinput"):  # the controller sums every worker's reports
        config.pluginmanager.register(Budgets(config, mode == "enforce"))


# Last, after tests/bootstrap's hook marks sandbox tests e2e. user_properties reach the controller under
# xdist; report.keywords would also match a directory named e2e.
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        item.user_properties.append(("tier", next((m for m in ("pure", "e2e", "slow") if item.get_closest_marker(m)), "unmarked")))


# pytest exits with this when the budget check is the run's only failure; tests/run.sh reads it.
BUDGET_ONLY = 7


class Budgets:
    """Setup plus call against the tier's limit times the slack; teardown is out, as for the pure guard."""

    def __init__(self, config: pytest.Config, enforce: bool) -> None:
        # Read before xdist starts workers: the limits come from -n auto runs, so their own load is inside them.
        # Windows has no load average; 0 keeps the slack at 1 instead of failing to import pytest at all.
        load = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
        self.load, self.cpus, self.enforce = load, os.cpu_count() or 1, enforce
        self.slack = 1 + self.load / self.cpus
        self.limits = {t: float(config.getini(f"budget_{t}")) * self.slack for t in ("unmarked", "slow", "e2e")}
        self.took: dict[tuple[str, str], float] = {}
        self.over: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        key = report.nodeid, dict(report.user_properties).get("tier", "")
        if report.when != "teardown" and key[1] in self.limits:
            self.took[key] = self.took.get(key, 0.0) + report.duration

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        self.over = [f"{n} {t} {s:.1f}s > {self.limits[t]:.1f}s" for (n, t), s in self.took.items() if s > self.limits[t]]
        if self.enforce and self.over and session.exitstatus == pytest.ExitCode.OK:
            # Its own exit code, so tests/run.sh can mark a suite that failed on budgets alone (the push gate excuses only that).
            session.exitstatus = BUDGET_ONLY

    def pytest_terminal_summary(self, terminalreporter: "TerminalReporter") -> None:
        if self.over:
            terminalreporter.write_line(f"over budget: slack x{self.slack:.2f} (load {self.load:.1f}, {self.cpus} cpus)")
            terminalreporter.write_line("\n".join(self.over))
            if self.enforce:
                terminalreporter.write_line("TEST_BUDGETS=enforce fails these: rewrite in-process, build setup once per "
                                            "worker, mark it slow if it needs real git hooks, tmux or timeouts, or e2e if it runs bootstrap.sh or "
                                            "a real external tool")
            terminalreporter.stats["over budget"] = self.over
