"""`dt up`: apply, the ledger it writes, activation, asking before a risky apply, and adopting a moved repo.

Every test runs utils/tools/dt.py as a subprocess against a fixture git repo, a throwaway HOME and a
hand-written ledger (dtcase.DtCase), so nothing here touches the real machine.
"""
import json
import os
import pty
import select
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest import mock

import pytest
from dtcase import DT, NOW, DtCase, appliable, component, load_dt, sh


class UpTests(DtCase):
    def dt_pty(self, *args, answer, cwd=None, **env):
        """Run dt with stdin and stdout on a pty and feed it one answer; skip when no pty is available."""
        try:
            master, slave = pty.openpty()
        except OSError as exc:
            self.skipTest(f"no pty: {exc}")
        proc = subprocess.Popen([sys.executable, "-B", str(DT), *args], cwd=str(cwd or self.base),
                                env={**self.env, **env}, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        os.write(master, answer.encode())
        out = b""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.2)[0]:
                try:
                    chunk = os.read(master, 4096)
                except OSError:  # EIO once the child closed the slave side
                    break
                if not chunk:
                    break
                out += chunk
            elif proc.poll() is not None:
                break
        os.close(master)
        proc.wait(timeout=10)
        return SimpleNamespace(returncode=proc.returncode, stdout=out.decode(errors="replace"))

    def ledger(self):
        return json.loads(self.state.read_text())

    def head(self):
        return self.git("rev-parse", "HEAD").strip()

    # AC-1 (T-3)
    def test_up_stamps_after_apply_and_passing_check(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker))
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "ok")
        applied = self.ledger()["components"]["a"]["applied"]
        self.assertEqual(applied, {"hash": by_id["a"]["current_hash"], "commit": self.head(), "at": NOW})

    # AC-2 (T-3)
    def test_failed_apply_leaves_ledger_bytes_unchanged(self):
        self.set_manifest(component("b"), component("a", apply=sh("exit 1")))
        self.stamp("b")
        before = self.state.read_bytes()
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("apply failed", result.stdout)
        self.assertEqual(self.state.read_bytes(), before)

    # AC-3 (T-3)
    def test_passing_apply_failing_check_leaves_ledger_unchanged(self):
        marker = self.base / "marker"
        self.set_manifest(component("b"), component("a", apply=sh(f"touch '{marker}'"), check=["false"]))
        self.stamp("b")
        before = self.state.read_bytes()
        result = self.up()
        self.assertTrue(marker.exists())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("check failed after apply", result.stdout)
        self.assertEqual(self.state.read_bytes(), before)

    # AC-4 (T-3)
    def test_up_continues_past_failed_component(self):
        marker = self.base / "marker"
        self.set_manifest(component("a", apply=sh("exit 1")), appliable("b", marker))
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.ledger()["components"]), ["b"])

    # AC-5 (T-3)
    def test_dry_run_runs_no_apply_and_keeps_ledger(self):
        marker = self.base / "marker"
        self.set_manifest(component("z"), appliable("a", marker, activate={"kind": "reload", "safe": True,
                                                                           "command": sh(f"touch '{marker}.act'")}))
        self.stamp("z")
        before = self.state.read_bytes()
        result = self.up("--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(marker.exists())
        self.assertFalse((self.base / "marker.act").exists())
        self.assertEqual(self.state.read_bytes(), before)
        self.assertIn("would apply", result.stdout)

    # AC-6 (T-3)
    def test_unsafe_activation_stays_pending_until_activate(self):
        marker = self.base / "marker"
        hint = "restart the mux server"
        self.set_manifest(appliable("a", marker, activate={"kind": "restart", "safe": False, "hint": hint}))
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(hint, result.stdout)
        self.assertEqual(self.states(), {"a": "pending-activation"})
        self.assertNotIn("activated", self.ledger()["components"]["a"])
        self.assertEqual(self.states(), {"a": "pending-activation"})

    # AC-7 (T-3)
    def test_activate_runs_restart_and_clears_pending(self):
        marker, counter, act = self.base / "marker", self.base / "counter", self.base / "act"
        self.set_manifest(component("a", apply=sh(f"echo x >> '{counter}'; touch '{marker}'"),
                                    check=["test", "-f", str(marker)],
                                    activate={"kind": "restart", "safe": False, "hint": "h",
                                              "command": sh(f"touch '{act}'")}))
        self.up()
        self.assertFalse(act.exists(), "unsafe activation ran without --activate")
        result = self.up("--activate", "a")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(act.exists())
        self.assertEqual(self.states(), {"a": "ok"})
        self.assertEqual(counter.read_text().count("x"), 1, "activation re-applied the component")

    # AC-8 (T-3)
    @pytest.mark.slow
    def test_activate_newshell_records_without_running(self):
        marker, act = self.base / "marker", self.base / "act"
        self.set_manifest(appliable("a", marker, activate={"kind": "newshell", "safe": False, "hint": "open a tab",
                                                           "command": sh(f"touch '{act}'")}))
        self.up()
        self.assertEqual(self.states(), {"a": "pending-activation"})
        result = self.up("--activate", "a")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(act.exists())
        self.assertEqual(self.states(), {"a": "ok"})
        self.assertIn("activated", self.ledger()["components"]["a"])

    # AC-9 (T-3)
    def test_activated_not_recorded_for_kind_none(self):
        self.set_manifest(appliable("a", self.base / "marker"))
        self.up()
        self.assertEqual(list(self.ledger()["components"]["a"]), ["applied"])

    # AC-10 (T-3)
    def test_apply_null_safe_activation_stamps_ok(self):
        self.set_manifest(component("a", check=["true"], activate={"kind": "reload", "safe": True}))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.assertEqual(self.states(), {"a": "changed"})
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "ok")
        entry = self.ledger()["components"]["a"]
        self.assertEqual(entry["applied"]["hash"], by_id["a"]["current_hash"])
        self.assertEqual(entry["activated"]["hash"], by_id["a"]["current_hash"])

    # AC-11 (T-3)
    def test_apply_null_unsafe_activation_is_pending(self):
        self.set_manifest(component("a", check=["true"], activate={"kind": "restart", "safe": False, "hint": "h"}))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.up()
        by_id, _ = self.plan()
        self.assertEqual(by_id["a"]["state"], "pending-activation")
        self.assertEqual(self.ledger()["components"]["a"]["applied"]["hash"], by_id["a"]["current_hash"])

    # T-4d: an owns-bearing entry with no apply and no check is a valid notify-only component
    @pytest.mark.slow
    def test_notify_only_entry_needs_a_human_step_to_reach_ok(self):
        self.set_manifest(component("a", activate={"kind": "restart", "safe": False, "hint": "do the thing"}))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        self.assertEqual(self.states(), {"a": "changed"})
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.states(), {"a": "pending-activation"})
        self.assertEqual(self.up("--activate", "a").returncode, 0)
        self.assertEqual(self.states(), {"a": "ok"})

    # AC-12 (T-3)
    def test_ask_without_tty_or_yes_skips(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker, risk="ask"))
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipped", result.stdout)
        self.assertFalse(marker.exists())
        self.assertFalse(self.state.exists())

    # AC-13 (T-3)
    @pytest.mark.slow
    def test_ask_on_pty_answer_y_applies(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker, risk="ask"))
        result = self.dt_pty("up", answer="y\n", DT_NOW=NOW)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(marker.exists())
        self.assertEqual(self.states(), {"a": "ok"})

    # AC-14 (T-3)
    @pytest.mark.slow
    def test_ask_on_pty_answer_n_skips(self):
        marker = self.base / "marker"
        self.set_manifest(component("z"), appliable("a", marker, risk="ask"))
        self.stamp("z")
        before = self.state.read_bytes()
        result = self.dt_pty("up", answer="n\n", DT_NOW=NOW)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse(marker.exists())
        self.assertEqual(self.state.read_bytes(), before)

    # AC-15 (T-3)
    def test_yes_for_other_id_does_not_apply(self):
        marker, other = self.base / "marker", self.base / "other"
        self.set_manifest(appliable("a", marker, risk="ask"), appliable("b", other, risk="ask"))
        self.up("--yes", "b")
        self.assertFalse(marker.exists())
        self.assertTrue(other.exists())
        self.up("--yes", "a")  # control: the exact id does apply
        self.assertTrue(marker.exists())

    # AC-16 (T-3)
    @pytest.mark.slow
    def test_apply_timeout_fails_up_and_keeps_the_ledger(self):
        self.set_manifest(component("z"), component("a", apply=sh("sleep 300"), apply_timeout=0.5))
        self.stamp("z")
        before = self.state.read_bytes()
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertIn("half-applied", result.stdout)

    # AC-17 (T-3)
    def test_corrupt_ledger_kept_as_bad_before_rewrite(self):
        self.set_manifest(appliable("a", self.base / "marker"))
        self.state.parent.mkdir(parents=True)
        junk = b"{not json \xff\xfe"
        self.state.write_bytes(junk)
        result = self.up()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        bad = self.state.parent / "applied.json.bad.20261103T102030"
        self.assertEqual(bad.read_bytes(), junk)
        self.assertIn("a", self.ledger()["components"])

    # AC-18 (T-3)
    def test_interrupted_ledger_write_keeps_old_file(self):
        dt = load_dt()
        self.set_manifest(component("a"))
        self.stamp("a")
        before = self.state.read_bytes()
        with mock.patch.dict(os.environ, {"DT_STATE": str(self.state), "DT_NOW": NOW}), \
                mock.patch("os.replace", side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                dt.write_ledger({"schema": 1, "repo": "elsewhere", "components": {}}, "ok")
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(os.listdir(self.state.parent), ["applied.json"], "temp file left behind")

    def mismatched_ledger(self, marker):
        self.set_manifest(appliable("a", marker))
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        data = self.ledger()
        data["repo"] = str(self.base / "other-checkout")
        self.write_ledger(data)
        return self.state.read_bytes()

    # AC-19 (T-3)
    def test_up_refuses_on_repo_mismatch(self):
        marker = self.base / "marker"
        before = self.mismatched_ledger(marker)
        result = self.up()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("repo", result.stdout + result.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(self.state.read_bytes(), before)

    # AC-20 (T-3)
    @pytest.mark.slow
    def test_adopt_repo_prompts_then_rewrites(self):
        marker = self.base / "marker"
        before = self.mismatched_ledger(marker)
        declined = self.dt_pty("up", "--adopt-repo", answer="n\n", DT_NOW=NOW)
        self.assertNotEqual(declined.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertFalse(marker.exists())
        no_tty = self.up("--adopt-repo")
        self.assertNotEqual(no_tty.returncode, 0)
        self.assertEqual(self.state.read_bytes(), before)
        confirmed = self.dt_pty("up", "--adopt-repo", answer="y\n", DT_NOW=NOW)
        self.assertEqual(confirmed.returncode, 0, confirmed.stdout)
        self.assertEqual(self.ledger()["repo"], str(self.repo))
        self.assertTrue(marker.exists())

    # AC-21 (T-3)
    @pytest.mark.slow
    def test_adopt_repo_refused_in_linked_worktree(self):
        marker = self.base / "marker"
        self.set_manifest(appliable("a", marker))
        self.stamp("a")
        before = self.state.read_bytes()
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        result = self.dt_pty("up", "--adopt-repo", answer="y\n", DT_REPO=str(wt), DT_NOW=NOW)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("linked worktree", result.stdout)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertFalse(marker.exists())

    # AC-22 (T-3)
    def test_up_with_id_applies_only_that_component(self):
        first, second = self.base / "first", self.base / "second"
        self.set_manifest(appliable("a", first), appliable("b", second))
        result = self.up("b")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(second.exists())
        self.assertFalse(first.exists())
        self.assertEqual(list(self.ledger()["components"]), ["b"])

    def test_up_generator_alone_runs_emit_before_render(self):
        # The generator is first in the manifest on purpose: single-id up must still run the
        # emit inside the generator apply, and must not run the producer component's own apply.
        order = self.base / "order.log"
        emit_marker = self.base / "emit.marker"
        producer_applied = self.base / "producer-apply.marker"
        self.write("prod/emit.py", "import pathlib\n"
                                   f"pathlib.Path({str(order)!r}).write_text('emit\\n')\n"
                                   f"pathlib.Path({str(emit_marker)!r}).write_text('emit\\n')\n"
                                   "print('{}')\n")
        self.write("gen/gen.py", "import pathlib, subprocess, sys\n"
                                 f"base = pathlib.Path({str(self.base)!r})\n"
                                 "subprocess.run([sys.executable, '-B', str(base / 'repo/prod/emit.py')], check=True, capture_output=True)\n"
                                 "assert (base / 'emit.marker').exists()\n"
                                 "with open(base / 'order.log', 'a') as log:\n    log.write('gen\\n')\n"
                                 "(base / 'repo/out/result.txt').parent.mkdir(exist_ok=True)\n"
                                 "(base / 'repo/out/result.txt').write_text('generated\\n')\n")
        generator = component("terminal-bindings", owns=["out/**"],
                              apply=["python3", "-B", "gen/gen.py"], check=["test", "-f", "out/result.txt"],
                              emit=["python3", "-B", "prod/emit.py"])
        producer = component("producer", owns=["prod/**"], apply=sh(f"touch '{producer_applied}'"))
        self.set_manifest(generator, producer)
        result = self.up("terminal-bindings")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(order.read_text().splitlines(), ["emit", "gen"])
        self.assertFalse(producer_applied.exists())
        self.assertEqual(list(self.ledger()["components"]), ["terminal-bindings"])

    def test_record_gates_on_failing_generator_check(self):
        self.write("out/result.txt", "stale\n")
        self.set_manifest(component("terminal-bindings", owns=["out/**"], check=["false"],
                                    apply=sh(f"touch '{self.base / 'ran.marker'}'")))
        result = self.up("--record", "terminal-bindings")
        self.assertIn("not recorded, check failed", result.stdout)
        self.assertFalse((self.base / "ran.marker").exists())
        self.assertFalse(self.state.exists())

    def test_up_unknown_id_exits_2(self):
        self.set_manifest(component("a"))
        for flag in ([], ["--yes"], ["--activate"]):
            result = self.up(*flag, "nope")
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("nope", result.stderr)

    def test_manifest_bad_apply_timeout_or_activate_command_exits_2(self):
        self.assert_manifest_rejected("'a'", component("a", apply_timeout="soon"))
        self.assert_manifest_rejected("'b'", component("b", activate={"kind": "restart", "safe": False,
                                                                     "command": "systemctl restart x"}))

    # T-2 review: the predicate the repo guard and the hook share, tested on its own.
    def test_is_primary_checkout_true_for_primary_false_for_linked_worktree(self):
        dt = load_dt()
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        self.assertTrue(dt.is_primary_checkout(str(self.repo)))
        self.assertTrue(dt.is_primary_checkout(str(self.repo / "a")))
        self.assertFalse(dt.is_primary_checkout(str(wt)))
        self.assertFalse(dt.is_primary_checkout(str(wt / "a")))
        self.assertTrue(dt.is_primary_checkout(str(self.base)), "a path git cannot read counts as primary")
