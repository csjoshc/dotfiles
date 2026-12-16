"""`dt lint`: every tracked file is owned by a component or listed as unowned, and no glob is dead.

Every test runs utils/tools/dt.py as a subprocess against a fixture git repo, a throwaway HOME and a
hand-written ledger (dtcase.DtCase), so nothing here touches the real machine.
"""
import json

import pytest
from dtcase import DtCase, component


class LintTests(DtCase):
    # T-4c: lint
    def lint(self, *components, unowned=None, **env):
        data = {"components": list(components)}
        if unowned is not None:
            data["unowned"] = unowned
        self.manifest.write_text(json.dumps(data))
        return self.dt("lint", **env)

    @pytest.mark.slow
    def test_lint_passes_when_every_file_is_owned(self):
        result = self.lint(component("a"), component("b"), component("c"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @pytest.mark.slow
    def test_lint_fails_on_unowned_tracked_file(self):
        result = self.lint(component("a"), component("b"), unowned=[])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("c/three.txt", result.stdout + result.stderr)

    @pytest.mark.slow
    def test_lint_fails_on_dead_glob(self):
        result = self.lint(component("a"), component("b"), component("c", owns=["c/**", "nope/**"]))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("nope/**", result.stdout + result.stderr)
        result = self.lint(component("a"), component("b"), component("c"), unowned=["gone/*.md"])
        self.assertIn("gone/*.md", result.stdout + result.stderr)
        self.assertEqual(result.returncode, 1)

    @pytest.mark.slow
    def test_lint_fails_on_argv_script_outside_owns(self):
        result = self.lint(component("a", apply=["./b/two.txt"]), component("b"), component("c"))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("a", (result.stdout + result.stderr))
        self.assertIn("b/two.txt", result.stdout + result.stderr)

    @pytest.mark.slow
    def test_lint_fails_on_emit_script_outside_owns(self):
        result = self.lint(component("a", emit=["./b/two.txt"]), component("b"), component("c"))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout + result.stderr, r"component 'a' emit runs b/two\.txt, outside its owns")

    @pytest.mark.slow
    def test_lint_exempts_shared_check_dispatcher(self):
        self.write("utils/lib/check.sh", "#!/bin/sh\n")
        result = self.lint(component("a", check=["utils/lib/check.sh", "x"]), component("b"), component("c"), unowned=["utils/lib/**"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @pytest.mark.slow
    def test_lint_allows_unowned_glob(self):
        result = self.lint(component("a"), component("b"), unowned=["c/*.txt"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def sourcing_fixture(self, owner_of_lib=None, unowned=None):
        self.write("s/run.sh", '#!/bin/sh\n. "$REPO/utils/lib/x.sh"\n', 0o755)
        self.write("utils/lib/x.sh", "x=1\n")
        comps = [component("a"), component("b"), component("c"), component("s", apply=["./s/run.sh"])]
        if owner_of_lib:
            comps.append(component("lib", owns=owner_of_lib))
        return self.lint(*comps, unowned=unowned if unowned is not None else [])

    @pytest.mark.slow
    def test_lint_flags_unowned_sourced_file(self):
        result = self.sourcing_fixture()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"component 's' apply runs s/run\.sh, which sources utils/lib/x\.sh")

    def test_lint_accepts_sourced_file_that_is_owned_or_listed_unowned(self):
        for kwargs in ({"owner_of_lib": ["utils/lib/**"]}, {"unowned": ["utils/lib/**"]}):
            with self.subTest(kwargs):
                result = self.sourcing_fixture(**kwargs)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @pytest.mark.slow
    def test_lint_counts_untracked_unignored_file(self):
        self.write("d/new.txt", "x\n")
        result = self.lint(component("a"), component("b"), component("c"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("d/new.txt", result.stdout + result.stderr)

    @pytest.mark.slow
    def test_manifest_bad_unowned_exits_2(self):
        self.manifest.write_text(json.dumps({"components": [component("a")], "unowned": "docs/**"}))
        result = self.dt("lint")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("unowned", result.stderr)
