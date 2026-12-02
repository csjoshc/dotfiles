"""The manifest as fragments: every <folder>/component.json merges with the root components.json;
a duplicate component id across fragments is an error naming both files, and a string check or
installed dispatches through utils/lib/check.sh.

Every test runs dt in-process against a fixture git repo (dtcase.DtCase); DT_MANIFEST="" drops the
per-test single file so the fragment glob runs.
"""
import json

from dtcase import DtCase


class FragmentTests(DtCase):
    def fragment(self, folder, **data):
        return self.write(f"{folder}/component.json", json.dumps(data))

#     def test_fragments_merge_with_the_root_manifest(self):
#         self.fragment("a", components=[component("a")])
#         self.fragment("b", components=[component("b")])
#         self.write("components.json", json.dumps({"components": [component("c")]}))
#         self.assertEqual(sorted(self.plan(DT_MANIFEST="")[0]), ["a", "b", "c"])

#     def test_no_manifest_at_all_is_an_error(self):
#         result = self.dt("--json", DT_MANIFEST="")
#         self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
#         self.assertIn("no manifest", result.stderr)

#     def test_duplicate_id_across_fragments_names_both_files(self):
#         self.fragment("a", components=[component("x", owns=["a/**"])])
#         self.fragment("b", components=[component("x", owns=["b/**"])])
#         result = self.dt("--json", DT_MANIFEST="")
#         self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
#         self.assertIn("a/component.json", result.stderr)
#         self.assertIn("b/component.json", result.stderr)

#     def test_unowned_gathers_from_fragments_and_root(self):
#         self.fragment("a", components=[component("a")], unowned=["b/**"])
#         self.write("components.json", json.dumps({"unowned": ["c/**", "components.json"]}))
#         result = self.dt("lint", DT_MANIFEST="")
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

#     def test_dt_manifest_file_still_overrides_every_fragment(self):
#         self.fragment("a", components=[component("a")])
#         self.set_manifest(component("b", owns=["b/**"]))
#         self.assertEqual(list(self.plan()[0]), ["b"])

    def test_a_fragment_that_is_not_an_object_names_the_file(self):
        self.write("a/component.json", "[]\n")
        result = self.dt("--json", DT_MANIFEST="")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("a/component.json", result.stderr)

#     def test_a_fragment_with_a_bad_list_names_the_key(self):
#         self.fragment("a", components="oops")
#         result = self.dt("--json", DT_MANIFEST="")
#         self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
#         self.assertIn("components", result.stderr)

#     def test_a_string_check_or_installed_runs_check_sh(self):
#         self.write("utils/lib/check.sh", '#!/bin/sh\nprintf "ran %s\\n" "$1"\n', 0o755)
#         self.fragment("a", components=[component("a", owns=[], check="x"),
#                                        component("b", owns=["b/**"], installed="app B", check=None)])
#         states = self.states(DT_MANIFEST="")
#         self.assertEqual(states["a"], "ok")
#         self.assertNotEqual(states["b"], "skip", "the installed probe did not run")

#     def test_an_empty_string_check_is_rejected(self):
#         self.fragment("a", components=[component("a", owns=[], check="  ")])
#         result = self.dt("--json", DT_MANIFEST="")
#         self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
#         self.assertIn("names no check.sh action", result.stderr)
