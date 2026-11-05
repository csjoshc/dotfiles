"""A pytest plugin that counts the processes a suite starts, and what they cost.

  PYTHONPATH=~/dotfiles/skills/tdd/scripts python3 -m pytest -p spawn_profile -p no:xdist <paths>

Prints, after the run, the commands that cost the most wall time (count, mean ms) and the tests that
started the most. Run it serial: under xdist each worker would print its own partial table. It sees
what Python starts (`subprocess`, `os.popen`); a process a script starts for itself shows up inside
that script's time, so a slow `bootstrap.sh` row is a prompt to profile the script, not to trust the row.
"""

import collections
import os
import subprocess
import time

import pytest

TOP = 15
_by_command: dict[str, list[float]] = collections.defaultdict(lambda: [0, 0.0])
_by_test: dict[str, list[float]] = collections.defaultdict(lambda: [0, 0.0])
_current: list[str] = [""]


def _label(args: object) -> str:
    words = [str(a) for a in (args if isinstance(args, (list, tuple)) else [args])]
    if not words:
        return "?"
    name = os.path.basename(words[0])
    # The word after git's -C is a directory, not the subcommand: `git -C repo status` is `git status`.
    rest = [w for w, before in zip(words[1:], words)
            if not w.startswith("-") and "=" not in w and not (name == "git" and before == "-C")]
    # git and the interpreters are named by what they run: `git commit`, `python dt.py`.
    if name == "git" or name.startswith("python") or name in ("bash", "sh", "zsh", "uv"):
        return " ".join([name, *(os.path.basename(w) for w in rest[:1])])
    return name


_init = subprocess.Popen.__init__
_wait = subprocess.Popen.wait


def _timed_init(self: subprocess.Popen, args: object, *a: object, **kw: object) -> None:
    self._spawn_label = _label(args)  # type: ignore[attr-defined]
    self._spawn_start = time.perf_counter()  # type: ignore[attr-defined]
    _init(self, args, *a, **kw)  # type: ignore[arg-type]


def _timed_wait(self: subprocess.Popen, *a: object, **kw: object) -> int:
    code = _wait(self, *a, **kw)  # type: ignore[arg-type]
    if getattr(self, "_spawn_label", None) and not getattr(self, "_spawn_done", False):
        self._spawn_done = True  # type: ignore[attr-defined]
        took = time.perf_counter() - self._spawn_start  # type: ignore[attr-defined]
        for table, key in ((_by_command, self._spawn_label), (_by_test, _current[0])):  # type: ignore[attr-defined]
            table[key][0] += 1
            table[key][1] += took
    return code


def pytest_configure(config: pytest.Config) -> None:
    subprocess.Popen.__init__ = _timed_init  # type: ignore[method-assign]
    subprocess.Popen.wait = _timed_wait  # type: ignore[method-assign]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> object:
    _current[0] = item.nodeid
    try:
        return (yield)
    finally:
        _current[0] = ""


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    total = sum(int(c) for c, _ in _by_command.values())
    seconds = sum(t for _, t in _by_command.values())
    write = terminalreporter.write_line
    write(f"spawn profile: {total} processes, {seconds:.1f} s waiting on them")
    for title, table in (("by command", _by_command), ("by test", _by_test)):
        write(f"  {title}:")
        for key, (count, took) in sorted(table.items(), key=lambda kv: -kv[1][1])[:TOP]:
            write(f"    {took:7.2f} s {int(count):5d}x {took / max(count, 1) * 1000:7.1f} ms  {key or '(outside a test)'}")
