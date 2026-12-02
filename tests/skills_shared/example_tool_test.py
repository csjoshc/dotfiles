import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HELPER = Path(os.environ.get(
    "CREDENTIAL_EXEC_HELPER", str(REPO / "skills/shared/credential_exec.py")
))


class ExampleToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        shared = self.home / "dotfiles/skills/shared"
        shared.mkdir(parents=True)
        shutil.copyfile(HELPER, shared / "credential_exec.py")
        secrets = self.home / ".config/secrets"
        secrets.mkdir(parents=True, mode=0o700)
        self.work = secrets / "work.env"
        self.work.write_text("EXAMPLE_TOKEN=fake-work\nUNRELATED_TOKEN=fake-unrelated\n")
        self.work.chmod(0o600)
        personal = secrets / "personal.env"
        personal.write_text("EXAMPLE_TOKEN=fake-personal\n")
        personal.chmod(0o600)
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").symlink_to(sys.executable)
        consumer = bin_dir / "example-tool"
        consumer.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "print('consumer-ran')\n"
            "assert os.environ.get('EXAMPLE_TOKEN') == 'fake-work'\n"
            "assert 'UNRELATED_TOKEN' not in os.environ\n"
            "assert 'INHERITED_TOKEN' not in os.environ\n"
            "assert sys.argv[1:] == ['two words', '', '*.txt', '$(echo not-executed)']\n"
            "sys.exit(37)\n"
        )
        consumer.chmod(0o700)
        self.env = {
            "HOME": str(self.home),
            "BOOTSTRAP_DIR": str(self.home / "dotfiles"),
            "PATH": f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin",
            "EXAMPLE_TOKEN": "fake-inherited",
            "INHERITED_TOKEN": "fake-inherited-unrelated",
        }

    def launch(self):
        return subprocess.run(
            ["/bin/zsh", "-df", "-c",
             'source "$1"; shift; example-tool "$@"; rc=$?; '
             '[[ $EXAMPLE_TOKEN == fake-inherited && -z ${UNRELATED_TOKEN+x} ]] || exit 99; '
             'exit "$rc"',
             "example-test", str(REPO / "work_template/shell/example.zsh"),  # link-ok: the test verifies the template itself, so it must read it
             "two words", "", "*.txt", "$(echo not-executed)"],
            cwd=self.home, env=self.env, text=True, capture_output=True, timeout=15,
        )

    @pytest.mark.slow
    def test_only_named_credentials_reach_child_with_exact_arguments_and_exit_status(self):
        result = self.launch()
        self.assertEqual(result.returncode, 37, result.stderr)
        self.assertEqual(result.stdout, "consumer-ran\n")

    def test_missing_or_empty_work_value_never_falls_back(self):
        for content in ("OTHER_TOKEN=fake-other\n", "EXAMPLE_TOKEN=\n"):
            with self.subTest(content=content.split("=")[0]):
                self.work.write_text(content)
                result = self.launch()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("consumer-ran", result.stdout)
                self.assertIn("EXAMPLE_TOKEN", result.stderr)
                self.assertNotIn("fake-", result.stderr + result.stdout)

    @pytest.mark.slow
    def test_missing_or_public_work_file_does_not_launch_consumer(self):
        self.work.chmod(0o644)
        result = self.launch()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("consumer-ran", result.stdout)
        self.assertIn("private owner-readable file required", result.stderr)
        self.work.unlink()
        result = self.launch()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("consumer-ran", result.stdout)
        self.assertIn("cannot read credential file", result.stderr)


if __name__ == "__main__":
    unittest.main()
