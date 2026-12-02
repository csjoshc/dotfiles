"""`dt up --record`: stamp what bootstrap already applied, by check alone, never running apply.

Same fixture as up_test.py (dtcase.DtCase): a fixture git repo, a throwaway HOME and a hand-written ledger.
"""
import json

from dtcase import NOW, DtCase, component, sh


class RecordTests(DtCase):
    def ledger(self):
        return json.loads(self.state.read_text())

    def record(self, *args, **env):
        return self.dt("up", "--record", *args, DT_NOW=NOW, **env)

#     def test_record_stamps_passing_and_checkless_components_without_applying(self):
#         ran = self.base / "apply-ran"
#         self.set_manifest(
#             component("a", apply=sh(f"touch '{ran}'"), check=["true"]),
#             component("b", apply=sh(f"touch '{ran}'"), check=["false"]),
#             component("c", apply=sh(f"touch '{ran}'")),
#         )
#         result = self.record()
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertFalse(ran.exists(), "record ran an apply step")
#         self.assertEqual(sorted(self.ledger()["components"]), ["a", "c"])
#         self.assertIn("b: not recorded, check failed", result.stdout)
#         self.assertEqual(self.states(), {"a": "ok", "b": "unknown", "c": "ok"})

#     def test_record_runs_each_check_once(self):
#         runs = self.base / "check-runs"
#         self.set_manifest(component("a", check=sh(f"echo run >> '{runs}'")))
#         self.assertEqual(self.record().returncode, 0)
#         self.assertEqual(runs.read_text().count("run"), 1)

#     def test_record_never_stamps_activation(self):
#         self.set_manifest(component("a", check=["true"], activate={"kind": "reload", "safe": True,
#                                                                    "command": ["true"]}))
#         self.assertEqual(self.record().returncode, 0)
#         self.assertEqual(list(self.ledger()["components"]["a"]), ["applied"])
#         self.assertEqual(self.states(), {"a": "pending-activation"})

#     def test_record_restamps_changed_but_leaves_drift_and_ok_alone(self):
#         self.set_manifest(component("a", check=["true"]), component("b", check=["false"]), component("c"))
#         self.stamp("a", "b", "c")
#         self.write("a/one.txt", "edited\n")
#         before = self.ledger()["components"]
#         self.assertEqual(self.states(), {"a": "changed", "b": "drift", "c": "ok"})
#         self.assertEqual(self.record().returncode, 0)
#         after = self.ledger()["components"]
#         self.assertNotEqual(after["a"], before["a"])
#         self.assertEqual((after["b"], after["c"]), (before["b"], before["c"]))

#     def test_record_dry_run_writes_nothing(self):
#         self.set_manifest(component("a", check=["true"]))
#         result = self.record("--dry-run")
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertIn("a: would record", result.stdout)
#         self.assertFalse(self.state.exists())

#     def test_record_refused_on_repo_mismatch_and_in_linked_worktree(self):
#         self.set_manifest(appliable("a", self.base / "marker"))
#         self.stamp("a")
#         data = self.ledger()
#         data["repo"] = str(self.base / "other-checkout")
#         self.write_ledger(data)
#         before = self.state.read_bytes()
#         self.assertNotEqual(self.record().returncode, 0)
#         self.assertEqual(self.state.read_bytes(), before)
#         wt = self.base / "wt"
#         self.git("worktree", "add", "-q", "-b", "wt", str(wt))
#         result = self.record(DT_REPO=str(wt))
#         self.assertNotEqual(result.returncode, 0)
#         self.assertIn("linked worktree", result.stderr)
#         self.assertEqual(self.state.read_bytes(), before)

#     def test_record_rejects_yes_and_activate(self):
#         self.set_manifest(component("a"))
#         for flag in ("--yes", "--activate"):
#             result = self.record(flag, "a")
#             self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
#             self.assertFalse(self.state.exists())

    def test_commands_dt_runs_see_dt_parent(self):
        self.set_manifest(component("a", check=sh('test "$DT_PARENT" = 1')))
        self.assertEqual(self.record().returncode, 0)
        self.assertEqual(self.states(), {"a": "ok"})
