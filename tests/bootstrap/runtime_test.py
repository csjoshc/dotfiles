import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MISE = shutil.which("mise") or ""  # "" keeps skipUnless falsy and the type str
# Drives a real mise, whose behavior moves with upgrades.
pytestmark = pytest.mark.e2e


@unittest.skipUnless(MISE, "mise is required for runtime integration tests")
class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{Path(MISE).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
            "TERM": "xterm-256color",
            "MISE_CONFIG_DIR": str(self.home / ".config/mise"),
            "MISE_DATA_DIR": str(self.home / ".local/share/mise"),
            "MISE_CACHE_DIR": str(self.home / ".cache/mise"),
            "MISE_STATE_DIR": str(self.home / ".local/state/mise"),
        }
        for version in ("20.19.0", "22.22.2"):
            install = self.home / version
            (install / "bin").mkdir(parents=True)
            node = install / "bin/node"
            node.write_text(f"#!/bin/sh\necho v{version}\n")
            node.chmod(0o755)
            self.run_command(MISE, "link", f"node@{version}", str(install))
        config = self.home / ".config/mise/config.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[tools]\nnode = "20.19.0"\n')
        self.project = self.home / "project"
        self.project.mkdir()
        (self.project / ".nvmrc").write_text("22.22.2\n")

    def run_command(self, *args):
        result = subprocess.run(args, cwd=self.home, env=self.env, text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def shell(self, commands):
        return self.run_command("/bin/zsh", "-dfi", "-c",
                                f'source "{REPO}/zsh/zshrc"\n{commands}')

#     def test_global_node_is_available_without_a_prompt(self):
#         output = self.shell('printf "NODE="; node --version')
#         self.assertIn("NODE=v20.19.0", output)

    def test_entering_and_leaving_project_selects_its_node(self):
        output = self.shell('cd "$HOME/project"\nprintf "PROJECT="; node --version\n'
                            'cd "$HOME"\nprintf "GLOBAL="; node --version')
        self.assertIn("PROJECT=v22.22.2", output)
        self.assertIn("GLOBAL=v20.19.0", output)

#     def test_old_nvm_path_and_function_are_retired(self):
#         old_bin = self.home / ".nvm/versions/node/v20.19.0/bin"
#         old_bin.mkdir(parents=True)
#         (self.home / ".nvm/nvm.sh").write_text('nvm() { print old-nvm; }\n')
#         self.env["PATH"] = f"{old_bin}:{self.env['PATH']}"
#         self.env["NVM_DIR"] = str(self.home / ".nvm")
#         output = self.shell('printf "NVM=%s\\n" "${NVM_DIR-unset}"\n'
#                             '(( $+functions[nvm] )) && print OLD_FUNCTION\n'
#                             'print -l -- $path')
#         self.assertIn("NVM=unset", output)
#         self.assertNotIn("OLD_FUNCTION", output)
#         self.assertNotIn(str(old_bin), output)


if __name__ == "__main__":
    unittest.main()
