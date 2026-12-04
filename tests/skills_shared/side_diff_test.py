import os
import pty
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/shared/scripts/side-diff.sh"


class SideDiffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.repo = self.root / "repo with spaces"
        self.repo.mkdir()
        (self.repo / "subdir").mkdir()
        self.env = {
            "HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin",
            "SHELL": "/bin/sh", "TMUX": "fixture", "TERM": "xterm-256color",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_PAGER": "cat",
            "PANE_ARGS": str(self.root / "pane-args"),
            "DELTA_ARGS": str(self.root / "delta-args"),
            "DELTA_INPUT": str(self.root / "delta-input"),
        }
        git = shutil.which("git")
        assert git is not None
        (self.bin / "git").symlink_to(git)
        self.executable("tmux", 'printf "%s\\n" "$@" > "$PANE_ARGS"\nprintf "%%17\\n"')
        self.executable("delta", 'printf "%s\\n" "$@" > "$DELTA_ARGS"\ncat > "$DELTA_INPUT"')
        self.git("init", "-q")
        (self.repo / "file with spaces.txt").write_text("before\n")
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "fixture")
        (self.repo / "file with spaces.txt").write_text("after\n")

    def executable(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def git(self, *args):
        # The difftool fake delta reads stdin; an inherited open stdin (CI, agents) would hang it.
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=True)

    def launch(self, revision):
        return subprocess.run(["bash", str(SCRIPT), revision], cwd=self.repo / "subdir",
                              env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)

    def test_delta_renders_the_requested_revision_without_external_diff(self):
        self.git("branch", "topic;false")
        self.env["GIT_EXTERNAL_DIFF"] = "false"
        for revision in ("HEAD", "topic;false"):
            with self.subTest(revision=revision):
                result = self.launch(revision)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("side-pane: tmux pane %17 (run)", result.stdout)
                args = (self.root / "pane-args").read_text().splitlines()
                self.assertEqual(args[0], "split-window")
                self.assertEqual(args[args.index("-c") + 1], str(self.repo))
                command = shlex.split(args[-1])[-1]
                master, slave = pty.openpty()
                try:
                    rendered = subprocess.run(["bash", "-c", command], cwd=self.repo, env=self.env,
                                              stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, timeout=10)
                finally:
                    os.close(slave)
                    os.close(master)
                self.assertEqual(rendered.returncode, 0)
                self.assertTrue((self.root / "delta-input").exists(), "the diff did not reach delta")
                diff = re.sub(r"\x1b\[[0-9;]*m", "", (self.root / "delta-input").read_text())
                self.assertIn("file with spaces.txt", diff)
                self.assertIn("-before", diff)
                self.assertIn("+after", diff)
                self.assertIn("--navigate", (self.root / "delta-args").read_text().splitlines())

    @pytest.mark.slow
    def test_missing_delta_fails_without_opening_a_pane(self):
        (self.bin / "delta").unlink()
        result = self.launch("HEAD")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("delta", result.stderr)
        self.assertFalse((self.root / "pane-args").exists())

    @pytest.mark.slow
    def test_difftool_passes_file_paths_with_spaces_to_delta(self):
        self.git("-c", f"include.path={ROOT / 'git/gitconfig'}", "difftool", "--no-prompt", "HEAD")
        args = (self.root / "delta-args").read_text().splitlines()
        self.assertEqual(len(args), 3)
        self.assertEqual(args[0], "--")
        self.assertEqual(args[-1], "file with spaces.txt")

    @pytest.mark.slow
    def test_invalid_revision_fails_without_opening_a_pane(self):
        result = self.launch("missing-reference")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown revision", result.stderr)
        self.assertFalse((self.root / "pane-args").exists())


if __name__ == "__main__":
    unittest.main()
