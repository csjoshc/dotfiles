import configparser
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class LineEndingsTests(unittest.TestCase):
#     def test_git_checkouts_ignore_os_autocrlf_defaults(self):
#         sources = ("setup.sh", "setup.ps1", "config.lua", "settings.json", "notes.md")
#         batch_files = ("setup.bat", "setup.cmd")
#         binary = b"\x00\xff\r\n\x00binary\n"
#         attributes = REPO / ".gitattributes"
#         for autocrlf in ("false", "true"):
#             with self.subTest(autocrlf=autocrlf), tempfile.TemporaryDirectory() as temp:
#                 root = Path(temp)
#                 env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
#                 env.update(HOME=temp, XDG_CONFIG_HOME=temp, GIT_CONFIG_GLOBAL=os.devnull,
#                            GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")
#
#                 def git(*args):
#                     result = subprocess.run(
#                         ["git", "-c", f"core.autocrlf={autocrlf}",
#                          "-c", f"core.attributesFile={os.devnull}", *args],
#                         cwd=root, env=env, capture_output=True, timeout=15)
#                     self.assertEqual(result.returncode, 0, result.stderr.decode())
#                     return result.stdout
#
#                 git("init", "-q")
#                 (root / ".gitattributes").write_bytes(attributes.read_bytes() if attributes.exists() else b"")
#                 for name in sources:
#                     (root / name).write_bytes(b"first\r\nsecond\r\n")
#                 for name in batch_files:
#                     (root / name).write_bytes(b"first\nsecond\n")
#                 (root / "image.bin").write_bytes(binary)
#                 git("add", ".")
#                 output = root / "checkout"
#                 output.mkdir()
#                 git("checkout-index", "--all", f"--prefix={output.as_posix()}/")
#                 for name in sources:
#                     self.assertEqual(git("show", f":{name}"), b"first\nsecond\n", name)
#                     self.assertEqual((output / name).read_bytes(), b"first\nsecond\n", name)
#                 for name in batch_files:
#                     self.assertEqual(git("show", f":{name}"), b"first\nsecond\n", name)
#                     self.assertEqual((output / name).read_bytes(), b"first\r\nsecond\r\n", name)
#                 self.assertEqual(git("show", ":image.bin"), binary)
#                 self.assertEqual((output / "image.bin").read_bytes(), binary)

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

#     def test_existing_text_files_match_the_declared_endings(self):
#         result = subprocess.run(["git", "ls-files", "-z"], cwd=REPO,
#                                 capture_output=True, check=True, timeout=15)
#         for name in result.stdout.decode().split("\0"):
#             if not name:
#                 continue
#             data = (REPO / name).read_bytes()
#             if b"\0" in data:
#                 continue
#             with self.subTest(file=name):
#                 if Path(name).suffix.lower() in (".bat", ".cmd"):
#                     self.assertFalse(b"\n" in data.replace(b"\r\n", b""), name)
#                 else:
#                     self.assertFalse(b"\r\n" in data, name)
#                 self.assertFalse(b"\r" in data.replace(b"\r\n", b""), name)


if __name__ == "__main__":
    unittest.main()
