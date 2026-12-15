"""The throwaway home, the in-process runner and the scripted CLI every harness test builds on."""
import contextlib
import functools
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parents[1]
RUNNER = HARNESS / "probe_setup.py"
AGENTS = ("claude", "codex", "devin", "opencode", "omp")
sys.path.insert(0, str(HARNESS))
# The runner probe tests drive in-process; the alias keeps the old seam name for importers.
import probe_setup as apply  # noqa: E402
import python_runtime  # noqa: E402  (harnesslib put lib/ on sys.path)


@functools.lru_cache(maxsize=None)
def clean_path(path: str) -> str:
    """PATH without the directories that hold a real agent CLI; the same string for every test."""
    hidden = (*AGENTS, "cc-safety-net")  # a real global guard would be found instead of the test's
    return os.pathsep.join(d for d in path.split(os.pathsep) if not any((Path(d) / a).exists() for a in hidden))


class HarnessCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="harness home ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(os.environ)  # the root conftest.py already dropped lib/caller_env.txt
        self.env["HOME"] = str(self.home)
        self.env.pop("XDG_CONFIG_HOME", None)
        # A real agent CLI on PATH counts as installed and would create its root in the throwaway home,
        # so the filter runs once per test run rather than once per test.
        self.env["PATH"] = clean_path(self.env.get("PATH", ""))
        # Hooks render the tooling interpreter under HOME (lib/python_runtime.py); the tests run them.
        self.python = Path(python_runtime.tooling_python(home=self.home))
        if self.python.is_relative_to(self.home):
            self.python.parent.mkdir(parents=True, exist_ok=True)
            self.python.symlink_to(sys.executable)

    def install(self, agent: str) -> None:
        """A stand-in CLI where the agent's own installer would put it."""
        exe = self.home / ".local/bin" / agent
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)

    def apply(self, *args: str, profile: str = "mac") -> subprocess.CompletedProcess[str]:
        """probe_setup.main in this process; cwd is the home, so a relative-path write lands where a test looks."""
        argv = ["--profile", profile, "--stamp", "test", *args]
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, self.env, clear=True), contextlib.chdir(self.home),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = apply.main(argv)
        return subprocess.CompletedProcess(argv, code, out.getvalue(), err.getvalue())

    def script(self, *args: str, profile: str = "mac") -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", str(RUNNER), "--profile", profile, "--stamp", "test", *args],
                              capture_output=True, text=True, env=self.env, check=False, cwd=self.home)

    def settings(self, data: object = None) -> Path:
        path = self.home / ".claude/settings.json"
        path.parent.mkdir(exist_ok=True)
        if data is not None:
            path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def commands(self, event: str) -> list[str]:
        data = json.loads(self.settings().read_text())
        return [h["command"] for g in data["hooks"].get(event, []) for h in g["hooks"]]

    def backups(self, directory: Path) -> list[Path]:
        return list(directory.glob("*.pre-bootstrap.*"))

    def pack_profiles(self, data: object, name: str = "50-pack-profiles.json") -> None:
        """Stand in for utils/lib/packs.sh linking a pack's harness/profiles.json into harness.d."""
        dropins = self.home / ".config/bootstrap/harness.d"
        dropins.mkdir(parents=True, exist_ok=True)
        (dropins / name).write_text(data if isinstance(data, str) else json.dumps(data))
