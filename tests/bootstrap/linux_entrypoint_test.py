"""The Linux bootstrap entry point: argument handling and the order of its steps."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class EntryPoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        (self.repo / "linux/wsl").mkdir(parents=True)
        (self.repo / "bootstrap-wsl.sh").write_bytes((REPO / "bootstrap-wsl.sh").read_bytes())
        (self.repo / "linux/wsl/packages.sh").write_text('wsl_platform() { :; }\nwsl_install_packages() { echo packages; return "${PACKAGE_EXIT:-0}"; }\nwsl_status_packages() { echo package-status; return "${PACKAGE_EXIT:-0}"; }\n')
        (self.repo / "wsl").mkdir(parents=True)
        (self.repo / "wsl/config.sh").write_text('echo config-loaded\nwsl_configure() { echo configure; }\ndt_record() { echo record; }\n'
            # bootstrap-wsl.sh links qwen-38 then runs harness-apply and `qwen-38 auto-up`; stub them all quiet.
            'link_to() { mkdir -p "$(dirname "$2")"; printf "#!/bin/sh\\nexit 0\\n" > "$2"; chmod +x "$2"; }\n')
        self.home = self.repo / "home"
        self.home.mkdir()
        # bootstrap-wsl.sh runs harness-apply by its installed name after wsl_configure; stub it on PATH.
        installed = self.home / ".local/bin/harness-apply"
        installed.parent.mkdir(parents=True)
        installed.write_text("#!/bin/sh\nexit 0\n")
        installed.chmod(0o755)

    def invoke(self, *args, **env):
        path = str(self.home / ".local/bin") + ":" + os.environ["PATH"]
        return subprocess.run(["bash", str(self.repo / "bootstrap-wsl.sh"), *args],
                              env=dict(os.environ, HOME=str(self.home), PATH=path, **env), capture_output=True, text=True)

    def test_packages_before_config(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["packages", "config-loaded", "configure", "record"])

    def test_failed_packages_never_load_config(self):
        result = self.invoke(PACKAGE_EXIT="32")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("config-loaded", result.stdout)

    def test_no_packages_skips_only_the_package_step(self):
        # red-first: exempt keeps --no-packages behavior now that the pack arguments it carried moved to dt
        result = self.invoke("--no-packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["config-loaded", "configure", "record"])

    def test_the_admin_flags_dt_took_over_exit_2_before_any_step_and_name_dt(self):
        for args in (["--add-pack", "x"], ["--remove-pack", "x"], ["--order", "07"], ["--add-vault", "x"],
                     ["--capture-vault", "x"], ["--remove-vault", "x"], ["--update"], ["--git-hooks"]):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("dt pack", result.stderr)

    def test_retired_status_does_not_load_packages_or_configuration(self):
        result = self.invoke("--status", PACKAGE_EXIT="1")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertIn('dt', result.stderr)

    def test_missing_config_cannot_succeed(self):
        (self.repo / "wsl/config.sh").unlink()
        result = self.invoke("--no-packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("configuration module missing", result.stderr)


@pytest.mark.skipif(sys.platform != "linux", reason="the package lists read /etc/os-release")
def test_bootstrap_installs_missing_shellcheck(tmp_path):
    bin = tmp_path / "bin"
    bin.mkdir()
    log = tmp_path / "calls"
    for name, body in {
        # The check decides a package is missing from dpkg-query, never from a shellcheck on PATH,
        # so the fake dpkg-query is what hides the real one. sudo is stubbed too: the container
        # user is not root, and a real sudo would decide whether apt-get is reached at all.
        "dpkg-query": '[[ ${@: -1} != shellcheck ]] || exit 1; echo installed',
        "apt-get": f'echo "apt $*" >> "{log}"; [[ $1 != install ]] || exit 42',
        "sudo": 'exec "$@"',
    }.items():
        exe = bin / name
        exe.write_text("#!/bin/bash\n" + body + "\n")
        exe.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path / "home"), PATH=f"{bin}:/usr/bin:/bin")
    result = subprocess.run(["bash", str(REPO / "bootstrap-wsl.sh"), "--no-sync"],
                            env=env, capture_output=True, text=True)
    calls = log.read_text().splitlines() if log.exists() else []
    assert calls == ["apt update", "apt install -y -- shellcheck"]
    assert result.returncode == 42, result.stderr


if __name__ == "__main__":
    unittest.main()
