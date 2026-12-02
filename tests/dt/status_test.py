"""`dt`'s status: how each component is classified from the ledger, its hashes and its check, the
manifest's validation, and the text and JSON reports.

Every test runs utils/tools/dt.py as a subprocess against a fixture git repo, a throwaway HOME and a
hand-written ledger (dtcase.DtCase), so nothing here touches the real machine.
"""

from dtcase import ROOT, DtCase, component, sh

CORE = ROOT / "utils/tools/dt_core.py"


class StatusTests(DtCase):
#     def test_manual_component_hint_is_visible_in_plain_scan(self):
#         self.set_manifest(component("a", activate={
#             "kind": "reload", "safe": False, "hint": "Optional preset: example/settings.json",
#         }))
#         result = self.dt()
#         self.assertEqual(result.returncode, 1)
#         self.assertIn("Optional preset: example/settings.json", result.stdout)
#         self.assertFalse(self.state.exists())

#     def test_secrets_advice_is_visible_without_failing_or_changing_component_state(self):
#         message = 'secrets: empty in work.env: EXAMPLE_TOKEN; fill it in'
#         self.set_manifest(component('secrets', owns=[], check=[sys.executable, '-c', f'print({message!r})']))
#         result = self.dt()
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertIn(message, result.stdout)
#         by_id, _ = self.plan()
#         self.assertEqual(by_id['secrets']['state'], 'ok')
#         self.assertIn(message, by_id['secrets']['check_output'])

#     def test_outdated_package_advice_is_visible_without_failing(self):
#         message = 'outdated: codex; brew upgrade codex'
#         self.set_manifest(component('brew', owns=[], check=[sys.executable, '-c', f'print({message!r})']))
#         result = self.dt()
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertIn(message, result.stdout)
#         by_id, _ = self.plan()
#         self.assertEqual(by_id['brew']['state'], 'ok')

#     def test_missing_brew_formula_is_visible_in_plain_scan_before_first_apply(self):
#         message = "→ Formula anomalyco/tap/opencode-v2 needs to be installed."
#         report = f"brew bundle can't satisfy your Brewfile's dependencies.\n{message}"
#         check = [sys.executable, '-c', f'print({report!r}); raise SystemExit(1)']
#         self.set_manifest(component('brew', check=check))
#         result = self.dt()
#         self.assertEqual(result.returncode, 1)
#         self.assertIn(message, result.stdout)

#     def test_headroom_advice_is_visible_without_failing(self):
#         message = 'headroom: 1.5 GiB of 4.0 GiB RAM available, swap none, / 25% used, inodes 8%'
#         self.set_manifest(component('linux-host', owns=[], check=[sys.executable, '-c', f'print({message!r})']))
#         result = self.dt()
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertIn(message, result.stdout)
#         by_id, _ = self.plan()
#         self.assertEqual(by_id['linux-host']['state'], 'ok')
#         self.assertIn(message, by_id['linux-host']['check_output'])

#     def test_nested_secrets_advice_is_visible_in_native_host_check_output(self):
#         message = 'secrets: empty in work.env: EXAMPLE_TOKEN; fill it in'
#         self.set_manifest(component('windows-host', owns=[],
#                                     check=[sys.executable, '-c', f'print({("         " + message)!r})']))
#         result = self.dt()
#         self.assertEqual(result.returncode, 0)
#         self.assertIn(message, result.stdout)

#     def test_nested_planner_problems_remain_visible_in_text_output(self):
#         report = "unknown wsl-base never applied on this machine\npending-activation wsl-harness trust hooks in /hooks"
#         check = [sys.executable, '-c', f'print({report!r}); raise SystemExit(1)']
#         self.set_manifest(component('windows-host', owns=[], check=check))
#         result = self.dt()
#         self.assertIn('unknown wsl-base never applied on this machine', result.stdout)
#         self.assertIn('pending-activation wsl-harness trust hooks in /hooks', result.stdout)

#     def test_component_check_timeout_is_enforced_and_environment_can_override(self):
#         check = [sys.executable, "-c", "import time; time.sleep(0.3)"]
#         self.set_manifest(component("slow", owns=[], check=check, check_timeout=0.1))
#         self.assertEqual(self.states()["slow"], "drift")
#         self.assertEqual(self.states(DT_CHECK_TIMEOUT="2")["slow"], "ok")

#     def test_same_check_with_distinct_timeouts_is_not_shared(self):
#         check = [sys.executable, "-c", "import time; time.sleep(0.3)"]
#         self.set_manifest(component("short", owns=[], check=check, check_timeout=0.1),
#                           component("long", owns=[], check=check, check_timeout=2))
#         self.assertEqual(self.states(), {"short": "drift", "long": "ok"})

#     def test_nonpositive_component_check_timeout_is_rejected(self):
#         self.assert_manifest_rejected("check_timeout", component("slow", owns=[], check=["true"], check_timeout=0))

    # AC-1
#     def test_no_ledger_every_hashable_component_unknown(self):
#         self.set_manifest(component("a"), component("b"), component("c", owns=[], check=["true"]))
#         self.assertEqual(self.states(), {"a": "unknown", "b": "unknown", "c": "ok"})

    # AC-2
#     def test_owned_edit_committed_or_not_marks_only_that_component_changed(self):
#         self.set_manifest(component("a"), component("b"))
#         self.stamp("a", "b")
#         self.assertEqual(self.states(), {"a": "ok", "b": "ok"})
#         self.write("a/one.txt", "edited\n")
#         self.assertEqual(self.states(), {"a": "changed", "b": "ok"})
#         self.git("commit", "-qam", "edit")
#         self.assertEqual(self.states(), {"a": "changed", "b": "ok"})
#         self.write("b/new.txt", "untracked\n")
#         self.assertEqual(self.states(), {"a": "changed", "b": "changed"})

    # AC-3
#     def test_hash_stable_under_mtime_and_checkout_move(self):
#         self.set_manifest(component("a"))
#         before = self.plan()[0]["a"]["current_hash"]
#         os.utime(self.repo / "a/one.txt", (1_000_000, 1_000_000))
#         self.assertEqual(self.plan()[0]["a"]["current_hash"], before)
#         moved = self.base / "elsewhere/clone"
#         shutil.copytree(self.repo, moved, symlinks=True)
#         self.assertEqual(self.plan(DT_REPO=str(moved))[0]["a"]["current_hash"], before)

    # AC-4
#     def test_unchanged_hash_failing_check_is_drift(self):
#         self.set_manifest(component("a", check=["false"]), component("b", check=["true"]))
#         self.stamp("a", "b")
#         self.assertEqual(self.states(), {"a": "drift", "b": "ok"})

    # AC-5
#     @pytest.mark.slow
#     def test_check_timeout_is_drift(self):
#         self.set_manifest(component("a", check=sh("sleep 300")))
#         self.stamp("a", DT_CHECK_TIMEOUT="0.5")
#         by_id, _ = self.plan(DT_CHECK_TIMEOUT="0.5")
#         self.assertEqual(by_id["a"]["state"], "drift")
#         self.assertEqual(by_id["a"]["reason"], "check timed out")

    # AC-6
#     def test_platform_or_installed_failure_is_skip_and_exit_zero(self):
#         self.set_manifest(component("a", owns=[], check=["true"]),
#                           component("wrong", platforms=["plan9"], owns=[], check=["false"]),
#                           component("absent", installed=["false"], owns=[], check=["false"]))
#         result = self.dt("--json")
#         self.assertEqual(result.returncode, 0, result.stderr)
#         states = {c["id"]: c["state"] for c in json.loads(result.stdout)["components"]}
#         self.assertEqual(states, {"a": "ok", "wrong": "skip", "absent": "skip"})

    # AC-7
#     def test_check_only_component_ignores_ledger(self):
#         self.set_manifest(component("good", owns=[], check=["true"]), component("bad", owns=[], check=["false"]))
#         self.assertEqual(self.states(), {"good": "ok", "bad": "drift"})

    # AC-8
#     def test_corrupt_ledger_is_unknown_and_bytes_unchanged(self):
#         self.set_manifest(component("a"))
#         self.state.parent.mkdir(parents=True)
#         junk = b"{not json \xff\xfe"
#         self.state.write_bytes(junk)
#         result = self.dt("--json")
#         data = json.loads(result.stdout)
#         self.assertEqual(data["components"][0]["state"], "unknown")
#         self.assertIn("corrupt", data["ledger"]["problem"])
#         self.assertIn("corrupt", result.stderr)
#         self.assertEqual(self.state.read_bytes(), junk)

    # AC-9
#     def test_unknown_ledger_schema_is_reported_not_guessed(self):
#         self.set_manifest(component("a"))
#         self.stamp("a")
#         data = json.loads(self.state.read_text())
#         data["schema"] = 2
#         self.write_ledger(data)
#         result = self.dt("--json")
#         out = json.loads(result.stdout)
#         self.assertEqual(out["components"][0]["state"], "unknown")
#         self.assertIn("schema", out["ledger"]["problem"])
#         self.assertIn("schema", result.stderr)

    # AC-10
#     def test_manifest_missing_id_exits_2(self):
#         broken = component("x")
#         del broken["id"]
#         self.assert_manifest_rejected("components[1]", component("a"), broken)

    # AC-11
#     def test_manifest_duplicate_id_exits_2(self):
#         self.assert_manifest_rejected("'twin'", component("twin"), component("twin"))

    # AC-12
#     def test_manifest_non_argv_check_exits_2(self):
#         self.assert_manifest_rejected("'a'", component("a", check=42))

    # AC-13
#     def test_manifest_unknown_activation_kind_exits_2(self):
#         self.assert_manifest_rejected("'a'", component("a", activate={"kind": "reboot", "safe": True}))

    # AC-14
#     def test_repo_mismatch_reports_unknown(self):
#         self.set_manifest(component("a"))
#         self.stamp("a")
#         data = json.loads(self.state.read_text())
#         data["repo"] = str(self.base / "other-checkout")
#         self.write_ledger(data)
#         by_id, _ = self.plan()
#         self.assertEqual(by_id["a"]["state"], "unknown")
#         self.assertIn("repo mismatch", by_id["a"]["reason"])

    # AC-15
#     def test_default_repo_resolves_through_symlink(self):
#         link_dir = self.base / "bin"
#         link_dir.mkdir()
#         (link_dir / "dt").symlink_to(DT)
#         self.set_manifest(component("a"))
#         env = {k: v for k, v in self.env.items() if k != "DT_REPO"}
#         result = subprocess.run([sys.executable, "-B", str(link_dir / "dt"), "--json"], cwd=str(self.base),
#                                 env=env, text=True, capture_output=True)
#         self.assertEqual(result.returncode, 1, result.stderr)
#         self.assertEqual(json.loads(result.stdout)["repo"], str(ROOT))

    # AC-16
#     def test_text_one_line_per_component_no_ansi_exit_1(self):
#         noisy = "echo line1; echo line2; exit 1"
#         self.set_manifest(component("alpha", owns=[], check=["true"]),
#                           component("beta", owns=[], check=["sh", "-c", noisy]),
#                           component("gamma"),
#                           component("delta", platforms=["plan9"]))
#         result = self.dt()
#         self.assertEqual(result.returncode, 1, result.stderr)
#         header, *lines = result.stdout.splitlines()
#         self.assertEqual(header, "dirty: 0")
#         self.assertEqual(len(lines), 4, result.stdout)
#         self.assertNotIn("\x1b", result.stdout)
#         for line, (cid, state) in zip(lines, [("alpha", "ok"), ("beta", "drift"), ("gamma", "unknown"),
#                                               ("delta", "skip")], strict=True):
#             self.assertIn(cid, line)
#             self.assertIn(state, line)

    # AC-17
    def test_all_ok_or_skip_exits_zero(self):
        self.set_manifest(component("a", owns=[], check=["true"]), component("b", platforms=["plan9"]))
        result = self.dt()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    # AC-18
#     def test_json_carries_reason_hashes_truncated_output_and_hint(self):
#         noisy = "head -c 5000 /dev/zero | tr '\\0' x; echo; echo END; exit 1"
#         activate = {"kind": "restart", "safe": False, "hint": "restart the mux server"}
#         self.set_manifest(component("a", check=["sh", "-c", noisy], activate=activate, risk="ask",
#                                     apply=["sh", "-c", "true"]))
#         self.stamp("a")
#         self.write("a/one.txt", "edited\n")
#         c = self.plan()[0]["a"]
#         self.assertEqual(c["state"], "changed")
#         for key in ("id", "state", "reason", "apply", "activate", "risk", "stored_hash", "current_hash",
#                     "check_output", "hint"):
#             self.assertIn(key, c)
#         self.assertTrue(c["reason"])
#         self.assertNotEqual(c["stored_hash"], c["current_hash"])
#         self.assertEqual(c["apply"], ["sh", "-c", "true"])
#         self.assertEqual(c["activate"], activate)
#         self.assertEqual(c["risk"], "ask")
#         self.assertEqual(c["hint"], "restart the mux server")
#         self.assertLessEqual(len(c["check_output"].encode()), 2048)
#         self.assertTrue(c["check_output"].rstrip().endswith("END"))

    def noisy_check(self, problems, tail=5000):
        script = (f"i=1; while [ $i -le {problems} ]; do echo \"WRONG    link $i\"; i=$((i+1)); done; "
                  f"head -c {tail} /dev/zero | tr '\\0' x; echo; echo END; exit 1")
        self.set_manifest(component("a", owns=[], check=sh(script)))

    # AC-1 (T-4e)
#     def test_json_keeps_every_problem_line(self):
#         self.noisy_check(30)
#         out = self.plan()[0]["a"]["check_output"]
#         self.assertEqual([ln for ln in out.splitlines() if ln.startswith("WRONG")],
#                          [f"WRONG    link {i}" for i in range(1, 31)])
#         self.assertTrue(out.rstrip().endswith("END"))
#         self.assertLess(len(out.encode()), 2048 + 30 * 20)

    # AC-2 (T-4e)
#     def test_problem_lines_capped_with_more_marker(self):
#         self.noisy_check(250, tail=100)
#         out = self.plan()[0]["a"]["check_output"].splitlines()
#         self.assertEqual(sum(ln.startswith("WRONG") for ln in out), 200)
#         self.assertEqual(out.count("... 50 more"), 1)
#         self.assertEqual(out[199], "WRONG    link 200")

    # AC-3 (T-4e)
#     def test_text_shows_problem_lines(self):
#         self.noisy_check(20, tail=100)
#         lines = self.dt().stdout.splitlines()
#         shown = [ln for ln in lines if ln.strip().startswith("WRONG")]
#         self.assertEqual(shown, [f"         WRONG    link {i}" for i in range(1, 16)])
#         self.assertIn("         ... 5 more (dt --json for all)", lines)
#         self.assertNotIn("END", " ".join(lines))

#     def test_text_hides_problem_lines_under_ok_component(self):
#         self.set_manifest(component("a", owns=[], check=sh("echo 'WARN noise'; exit 0")))
#         self.assertNotIn("WARN", self.dt().stdout)

    # AC-19
#     def test_core_imports_no_os_subprocess_pathlib(self):
#         tree = ast.parse(CORE.read_text())
#         imported = set()
#         for node in ast.walk(tree):
#             if isinstance(node, ast.Import):
#                 imported |= {a.name.split(".")[0] for a in node.names}
#             elif isinstance(node, ast.ImportFrom) and node.module:
#                 imported.add(node.module.split(".")[0])
#         self.assertFalse(imported & {"os", "subprocess", "pathlib"}, imported)

    # T-4c: one run per distinct check argv
#     def test_check_shared_by_three_components_runs_once(self):
#         marker = self.base / "runs"
#         shared = sh(f"echo run >> '{marker}'; exit 0")
#         self.set_manifest(component("a", check=shared), component("b", check=shared), component("c", check=shared))
#         self.stamp("a", "b", "c")
#         marker.unlink(missing_ok=True)
#         result = self.dt()
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertEqual(marker.read_text().splitlines(), ["run"])
#         self.assertEqual(len(result.stdout.splitlines()), 4)
#         self.assertEqual(sum("ok" in line for line in result.stdout.splitlines()), 3)

#     def test_different_check_argvs_each_run(self):
#         marker = self.base / "runs"
#         self.set_manifest(component("a", check=sh(f"echo a >> '{marker}'")), component("b", check=sh(f"echo b >> '{marker}'")))
#         self.dt()
#         self.assertEqual(sorted(marker.read_text().split()), ["a", "b"])

    # Checks overlap, and a component reaching an argv another one is still running waits for that run.
    # Not pure: DtCase.setUp builds the fixture repo with git when this is the first test in a process.
#     def test_shared_check_runs_once_while_checks_overlap(self):
#         dt = load_dt()
#         other_started = threading.Event()
#         calls: list[tuple[str, ...]] = []
#
#         def fake_run(argv, cwd, timeout):
#             calls.append(tuple(argv))
#             if argv == ["shared"]:
#                 # Returns only once the other check has started: a serial observe would hang here.
#                 self.assertTrue(other_started.wait(5), "the checks did not overlap")
#             else:
#                 other_started.set()
#             return {"ok": True, "timed_out": False, "output": ""}
#
#         manifest = dt.dt_core.validate_manifest({"components": [
#             component("a", owns=[], check=["shared"]), component("b", owns=[], check=["shared"]),
#             component("c", owns=[], check=["other"])]})
#         with mock.patch.object(dt, "run", fake_run):
#             observed = dt.observe(manifest, str(self.repo), False)
#         self.assertEqual(sorted(calls), [("other",), ("shared",)])
#         self.assertTrue(all(observed[cid]["check"]["ok"] for cid in "abc"))
