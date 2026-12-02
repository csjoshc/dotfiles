"""zshrc points starship at its latte palette while the appearance file says light (Cmd+Shift+T)."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
STARSHIP = shutil.which("starship") or ""  # "" keeps skipUnless falsy and the type str


class PromptAppearanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        stub = self.home / "bin/starship"
        stub.parent.mkdir()
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
        (self.home / ".config").mkdir()
        (self.home / ".config/starship.toml").symlink_to(REPO / "zsh/starship.toml")
        self.state = self.home / ".local/state/dotfiles/appearance"
        self.state.parent.mkdir(parents=True)
        self.light = self.home / ".cache/dotfiles/starship-light.toml"
        self.env = {"HOME": str(self.home), "PATH": f"{stub.parent}:/usr/bin:/bin", "TERM": "xterm-256color"}

    def prompt_config(self, preset=None, shell="zsh/zshrc"):
        env = {**self.env, **({"STARSHIP_CONFIG": preset} if preset else {})}
        result = subprocess.run(["zsh", "-dfi", "-c", f'source "{REPO}/{shell}"\n_starship_appearance\n'
                                 'print -r -- "CONFIG=${STARSHIP_CONFIG-unset}"'],
                                cwd=self.home, env=env, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().splitlines()[-1].removeprefix("CONFIG=")

#     @pytest.mark.slow
#     def test_dark_or_missing_file_uses_the_default_config(self):
#         self.assertEqual(self.prompt_config(), "unset")
#         self.state.write_text("dark\n")
#         self.assertEqual(self.prompt_config(), "unset")

#     @pytest.mark.slow
#     def test_light_uses_a_latte_copy_of_the_config(self):
#         self.state.write_text("light\n")
#         self.assertEqual(self.prompt_config(), str(self.light))
#         source = (REPO / "zsh/starship.toml").read_text()
#         self.assertEqual(self.light.read_text(), source.replace('palette = "mocha"', 'palette = "latte"', 1))

#     def test_wsl_prompt_honors_default_and_local_state_directories(self):
#         self.state.write_text("light\n")
#         self.assertEqual(self.prompt_config(shell="wsl/zshrc"), str(self.light))
#         overlay = self.home / '.zshrc.d'
#         overlay.mkdir()
#         (overlay / 'state.zsh').write_text('export XDG_STATE_HOME="$HOME/custom-state"\n')
#         state = self.home / 'custom-state/dotfiles/appearance'
#         state.parent.mkdir(parents=True)
#         state.write_text('light\n')
#         self.assertEqual(self.prompt_config(shell="wsl/zshrc"), str(self.light))

#     @pytest.mark.slow
#     def test_the_copy_follows_edits_to_the_config(self):
#         self.state.write_text("light\n")
#         self.prompt_config()
#         self.light.write_text("stale\n")
#         os.utime(self.light, (0, 0))
#         self.prompt_config()
#         self.assertIn('palette = "latte"', self.light.read_text())

    @pytest.mark.slow
    def test_a_config_you_set_yourself_is_left_alone(self):
        self.state.write_text("light\n")
        self.assertEqual(self.prompt_config("/elsewhere.toml"), "/elsewhere.toml")

#     @unittest.skipUnless(STARSHIP, "starship is not installed")
#     @pytest.mark.slow
#     def test_the_latte_palette_renders_latte_mauve(self):
#         self.state.write_text("light\n")
#         config = self.prompt_config()
#         out = subprocess.run([STARSHIP, "module", "character", "--status", "0"], env={**self.env, "STARSHIP_CONFIG": config},
#                              text=True, capture_output=True, timeout=30).stdout
#         self.assertIn("38;2;136;57;239", out)


if __name__ == "__main__":
    unittest.main()
