"""The CLI contract: which keys a bare run writes, which agents it skips, and the codex lint part installed once."""
import json
import re
import unittest
from unittest import mock

from harness_case import HarnessCase, apply


class ProfileDefault(unittest.TestCase):
    def test_profile_defaults_to_the_classified_runtime(self):
        """A bare apply.py call writes this host's keys; native Linux must not fall back to wsl."""
        for runtime, expected in (("mac", "mac"), ("wsl", "wsl"), ("linux", "linux"), ("windows", "wsl")):
            with self.subTest(runtime=runtime), mock.patch.object(
                    apply.host_platform, "current_host", return_value={"host": "x", "runtime": runtime}):
                self.assertEqual(apply.build_parser().parse_args([]).profile, expected)


class HeaderPartsTests(unittest.TestCase):
    def test_the_header_part_list_matches_the_adapters(self):
        """The docstring enumeration is hand-kept static text, so this test is what keeps it honest:
        every harness.part it names must be in that adapter's PARTS, and every part must be named.
        The header also states exit 2 and the windows-to-wsl profile default."""
        doc = apply.__doc__ or ""
        listed = set(re.findall(r"\b(?:claude|codex|devin|opencode|omp)\.[a-z]+", doc))
        adapters = apply.adapters([])
        expected = {f"{name}.{part}" for name, module in adapters.items() for part in module.PARTS}
        self.assertEqual(listed, expected)
        self.assertIn("Exit 2", doc)
        self.assertIn("defaults to wsl", doc)
        codex = adapters["codex"]
        self.assertEqual(set(codex.HOOK_PARTS), set(codex.PARTS) - {"provider"})


class CliSkipTests(HarnessCase):
    def test_a_named_part_runs_without_an_unrelated_adapter(self):
        (self.home / "sitecustomize.py").write_text(
            "import pathlib, sys\npathlib.Path(__file__).with_name('poisoned').write_text('1')\nsys.modules['claude'] = None\n")
        self.env["PYTHONPATH"] = str(self.home)
        self.install("devin")
        result = self.script("devin.lint")
        # The red half needs the poisoned module to load: without this the test would pass on the old code.
        self.assertTrue((self.home / "poisoned").exists(), "the probe never loaded")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("changed  devin.lint", result.stdout)

    def test_a_devin_root_without_the_cli_is_not_an_install(self):
        # skillshare links Devin's skills, which makes ~/.config/devin on a machine with no Devin;
        # its parts would all report MISSING there and dt would chase a tool nobody installed.
        (self.home / ".config/devin/skills").mkdir(parents=True)
        result = self.apply("--check", "devin")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("skip     devin: devin is not installed", result.stdout)
        self.assertNotIn("devin.", result.stdout)
        self.assertFalse((self.home / ".config/devin/config.json").exists())


class CodexLintTests(HarnessCase):
    def test_codex_edit_check_is_installed_once(self):
        profile = self.home / ".codex"
        profile.mkdir()
        path = profile / "hooks.json"
        other = {"hooks": [{"type": "command", "command": "/bin/true"}]}
        path.write_text(json.dumps({"hooks": {"PostToolUse": [other]}}))

        result = self.apply("codex.lint")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("/hooks", result.stdout)
        groups = json.loads(path.read_text())["hooks"]["PostToolUse"]
        self.assertEqual(len(groups), 2)
        self.assertIn(other, groups)
        owned = next(group for group in groups if group != other)
        self.assertEqual(owned["matcher"], "^apply_patch$")
        self.assertTrue(owned["hooks"][0]["command"].endswith("lib/tools/edit_check.py"))  # link-ok: base package owns the repository tooling
        before = path.read_bytes()
        self.assertEqual(self.apply("codex.lint").returncode, 0)
        self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
