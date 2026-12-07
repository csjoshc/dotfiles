import configparser
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class LineEndingsTests(unittest.TestCase):
    def test_git_checkouts_ignore_os_autocrlf_defaults(self):
        sources = ("setup.sh", "setup.ps1", "config.lua", "settings.json", "notes.md")
        batch_files = ("setup.bat", "setup.cmd")
        binary = b"\x00\xff\r\n\x00binary\n"
        attributes = REPO / ".gitattributes"
        for autocrlf in ("false", "true"):
            with self.subTest(autocrlf=autocrlf), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
                env.update(HOME=temp, XDG_CONFIG_HOME=temp, GIT_CONFIG_GLOBAL=os.devnull,
                           GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")

                # Bind the loop values: the closure runs in its iteration, and late binding is the bug B023 names.
                def git(*args, autocrlf=autocrlf, root=root, env=env):
                    result = subprocess.run(
                        ["git", "-c", f"core.autocrlf={autocrlf}",
                         "-c", f"core.attributesFile={os.devnull}", *args],
                        cwd=root, env=env, capture_output=True, timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                    return result.stdout

                git("init", "-q")
                (root / ".gitattributes").write_bytes(attributes.read_bytes())
                for name in sources:
                    (root / name).write_bytes(b"first\r\nsecond\r\n")
                for name in batch_files:
                    (root / name).write_bytes(b"first\nsecond\n")
                (root / "image.bin").write_bytes(binary)
                git("add", ".")
                output = root / "checkout"
                output.mkdir()
                git("checkout-index", "--all", f"--prefix={output.as_posix()}/")
                for name in sources:
                    self.assertEqual((output / name).read_bytes(), b"first\nsecond\n", name)
                for name in batch_files:
                    self.assertEqual((output / name).read_bytes(), b"first\r\nsecond\r\n", name)
                self.assertEqual((output / "image.bin").read_bytes(), binary)
                indexed = dict(line.split("\t", 1)[::-1] for line in git("ls-files", "--eol").decode().splitlines())
                for name in (*sources, *batch_files):
                    self.assertTrue(indexed[name].startswith("i/lf "), indexed[name])
                self.assertEqual(git("show", ":image.bin"), binary)

    def test_editorconfig_matches_git_policy_without_other_formatting_changes(self):
        path = REPO / ".editorconfig"
        config = configparser.ConfigParser()
        config.read_string("[DEFAULT]\n" + (path.read_text() if path.exists() else ""))
        self.assertEqual(config.get("DEFAULT", "root", fallback=None), "true")
        self.assertEqual(config.get("*", "end_of_line", fallback=None), "lf")
        self.assertEqual(config.get("*.{bat,cmd}", "end_of_line", fallback=None), "crlf")
        self.assertEqual(set(config.sections()), {"*", "*.{bat,cmd}"})
        for section in config.sections():
            self.assertEqual(set(config[section]), {"root", "end_of_line"})

    @pytest.mark.slow  # Validates line endings across the whole tracked worktree.
    def test_existing_text_files_match_the_declared_endings(self):
        entries = subprocess.run(
            ["git", "ls-files", "--eol", "-z"], cwd=REPO, capture_output=True, check=True, timeout=5,
        ).stdout.decode().split("\0")
        for entry in filter(None, entries):
            eol, name = entry.split("\t", 1)
            worktree = eol.split()[1]
            if worktree == "w/-text":
                # Git also calls a file with a bare carriage return binary.
                data = (REPO / name).read_bytes()
                if b"\0" not in data:
                    self.assertNotIn(b"\r", data.replace(b"\r\n", b""), name)
                continue
            batch = Path(name).suffix.lower() in (".bat", ".cmd")
            self.assertIn(worktree, ("w/crlf" if batch else "w/lf", "w/none", "w/"), name)


if __name__ == "__main__":
    unittest.main()
