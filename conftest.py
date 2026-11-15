"""Hooks every pytest run in this repo loads: the testpaths in pyproject.toml and the skills tests run.sh passes.

Git in every test, and in the code under test, reads no config or template from the caller, and no
variable in tests/caller_env.txt reaches them: a bare `pytest` skips tests/host_env.sh.

A `pure` test must start no process, or `-m pure` stops being the sub-second edit loop. Its setup and call
run with every way of starting one replaced by a failure that names the marker.
"""

import contextlib
import os
import subprocess
from collections.abc import Callable, Generator, Iterator
from pathlib import Path

import pytest

# Every GIT_CONFIG_* name too. A caller in a git hook exports GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE.
CALLER_GIT = ("GIT_TEMPLATE_DIR", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def caller_env(names: list[str]) -> list[str]:
    """The names in `names` that tests/caller_env.txt drops; NAME_* there matches a prefix."""
    lines = (Path(__file__).parent / "tests/caller_env.txt").read_text().splitlines()
    entries = [line.split()[0] for line in lines if line.strip() and not line.startswith("#")]
    exact = {e for e in entries if not e.endswith("*")}
    prefixes = tuple(e[:-1] for e in entries if e.endswith("*"))
    return [n for n in names if n in exact or n.startswith(prefixes)]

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
        for name in caller_env(list(os.environ)):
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
