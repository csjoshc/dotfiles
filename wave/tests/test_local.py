"""macOS local-shell adapter: owned config, zshrc hook, notification routing and installer."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
import runtime

ROOT = Path(__file__).resolve().parents[2]
BLOCK = "11111111-1111-4111-8111-111111111111"


class LocalConfigTests(unittest.TestCase):
    def test_local_config_owns_theme_and_option_meta_without_connections(self):
        desired = config.desired_local_config()
        self.assertEqual(set(desired), {"settings.json", "termthemes.json"})
        self.assertIs(desired["settings.json"]["term:macoptionismeta"], True)
        self.assertEqual(desired["settings.json"]["term:theme"], "dotfiles-mocha")

    def test_empty_env_connection_registers_as_local(self):
        # Observed in Wave 0.14.5 on macOS: a local block's WAVETERM_CONN is empty, not "local".
        self.assertEqual(runtime.connection_name(""), "local")
        self.assertEqual(runtime.connection_name(None), "local")
        self.assertEqual(runtime.connection_name("wsl://Ubuntu"), "wsl://Ubuntu")

    def test_config_directory_follows_release_precedence(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            self.assertEqual(config.default_config_dir({}, home), home / ".config/waveterm")
            self.assertEqual(config.default_config_dir({"XDG_CONFIG_HOME": "/x"}, home), Path("/x/waveterm"))
            env = {"XDG_CONFIG_HOME": "/x", "WAVETERM_CONFIG_HOME": "/y"}
            self.assertEqual(config.default_config_dir(env, home), Path("/y"))
            (home / ".waveterm").mkdir()
            (home / ".waveterm/wave.lock").write_text("")
            self.assertEqual(config.default_config_dir(env, home), home / ".waveterm/config")

    def test_local_apply_preserves_unrelated_keys(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            (directory / "settings.json").write_text(json.dumps({"keep": 1}))
            config.apply(config.plan(directory, config.desired_local_config()))
            settings = json.loads((directory / "settings.json").read_text())
            self.assertEqual(settings["keep"], 1)
            self.assertEqual(settings["term:scrollback"], 20000)
            self.assertEqual(config.plan(directory, config.desired_local_config()), [])


@unittest.skipUnless(sys.platform in ("linux", "darwin"), "requires a POSIX shell")
class LocalHookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.calls = self.home / "calls"
        script = "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$CALLS\"\nprintf registered-token\n"
        (self.home / "python3").write_text(script)
        (self.home / "python3").chmod(0o700)
        self.env = dict(os.environ, PATH=f"{self.home}:/usr/bin:/bin", CALLS=str(self.calls), TMUX="",
                        WAVETERM_BLOCKID=BLOCK, WAVETERM_CONN="", BOOTSTRAP_WAVE_TARGET="stale")

    def source(self, **overrides):
        env = dict(self.env, **overrides)
        driver = 'source "$1"\nprint -r -- "${BOOTSTRAP_WAVE_TARGET-unset}:${BOOTSTRAP_WAVE_DIR-unset}"\n'
        return subprocess.run(["zsh", "-c", driver, "driver", str(ROOT / "wave/local.zsh")], env=env,
                              capture_output=True, text=True, timeout=10)

    def test_registers_local_block_and_replaces_inherited_generation(self):
        result = self.source()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"registered-token:{ROOT / 'wave'}")
        self.assertIn("runtime.py register", self.calls.read_text())

    def test_option_arrows_move_by_word_only_inside_a_wave_block(self):
        driver = 'source "$1"\nbindkey "\\e[1;3D"\n'
        run = lambda env: subprocess.run(["zsh", "-c", driver, "driver", str(ROOT / "wave/local.zsh")],  # noqa: E731
                                         env=env, capture_output=True, text=True, timeout=10)
        self.assertIn("backward-word", run(self.env).stdout)
        outside = dict(self.env, WAVETERM_BLOCKID="")
        self.assertNotIn("backward-word", run(outside).stdout)

    def test_other_connections_outside_wave_and_tmux_are_untouched(self):
        for overrides in (dict(WAVETERM_CONN="wsl://Ubuntu"), dict(WAVETERM_BLOCKID=""), dict(TMUX="x,1,0")):
            self.calls.unlink(missing_ok=True)
            result = self.source(**overrides)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "stale:unset", overrides)
            self.assertFalse(self.calls.exists())

    def test_shared_notifier_routes_registered_wave_and_ignores_unregistered(self):
        env = dict(self.env, BOOTSTRAP_WAVE_TARGET="token", BOOTSTRAP_WAVE_DIR="/wave/dir",
                   WEZTERM_PANE="", ITERM_SESSION_ID="")
        result = subprocess.run(["bash", str(ROOT / "wezterm/notify.sh"), "waiting"], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().strip(), "/wave/dir/cli.py status waiting")
        self.calls.unlink()
        env.pop("BOOTSTRAP_WAVE_TARGET")
        subprocess.run(["bash", str(ROOT / "wezterm/notify.sh"), "waiting"], env=env,
                       capture_output=True, text=True, timeout=10)
        self.assertFalse(self.calls.exists())


class InstallerTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "reads the macOS app bundle")
    def test_missing_app_is_a_reported_skip_not_a_failure(self):
        if Path("/Applications/Wave.app").exists():
            self.skipTest("Wave is installed here")
        result = subprocess.run(["bash", str(ROOT / "wave/install.sh"), "--check"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout.split()[0]), (0, "skip"))

    @unittest.skipUnless(sys.platform in ("linux", "darwin"), "bash on Windows is the WSL launcher")
    def test_unknown_flag_is_rejected(self):
        result = subprocess.run(["bash", str(ROOT / "wave/install.sh"), "--bogus"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
