"""Contract checks for generated terminal shortcut records."""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "iterm2" / "lib"))
import iterm_profile as profile  # noqa: E402

sys.path.insert(0, str(ROOT / "utils" / "tools"))
import terminal_bindings as matrix  # noqa: E402

# tests/suites/wezterm.sh also runs this file under bare `python3 -I`, so it imports nothing outside the
# stdlib and carries no pytest mark. The producer tests start short python emits (fake ones, then the
# real fingerprint emits); the native emit equality test starts WezTerm only when a binary is present.


class NativeExportTests(unittest.TestCase):
    def test_iterm_export_preserves_native_actions_and_prerequisites(self):
        rows = {row["id"]: row for row in profile.binding_records()}
        self.assertEqual(rows["pane.split_right"]["chord"], "⌘D")
        self.assertEqual(rows["pane.split_right"]["action"]["Action"], profile.SPLIT_VERTICALLY)
        self.assertEqual(rows["pane.close"]["status"], "default-unverified")
        self.assertIn("asks first", rows["pane.close"]["description"])
        self.assertEqual(rows["pane.clone_right"]["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertEqual(len(rows), len(profile.BINDINGS) + len(profile.HELP_ONLY) + len(profile.GAPS))


class ReferenceTests(unittest.TestCase):
    """The committed reference is the native export's contract: it is checked without a WezTerm app."""

    data: dict[str, Any]
    rows: dict[str, dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.data = matrix.checked_reference()
        cls.rows = {row["id"]: row for row in cls.data["behaviors"]}

    def test_the_reference_is_current_and_names_every_target(self):
        self.assertEqual(sorted(self.data["sources"]), sorted(matrix.TARGETS))
        self.assertEqual(self.data["verification"], "Configuration inspection only; no live GUI behavior verified.")
        for row in self.data["behaviors"]:
            self.assertEqual(set(row["targets"]), set(matrix.TARGETS), row["id"])
        # Every allowed status is in use, so a retired target cannot leave an orphan in the legend.
        used = {cell["status"] for row in self.data["behaviors"] for cell in row["targets"].values()}
        self.assertEqual(used, matrix.STATUSES)

    def test_each_target_reports_its_native_chords(self):
        # Windows chords differ from the Mac ones on purpose: the same helper, a different modifier.
        table = (("pane.split_right", "⌘D", "Alt+D"), ("pane.previous", "⌘[", "Alt+["),
                 ("pane.close", "⌘W", "Alt+W"), ("tab.new", "⌘T", "Alt+T"), ("tab.rename", "⇧⌘L", "Alt+Shift+L"),
                 ("clipboard.copy_paste", "⌘C ⌘V", "Alt+C / Alt+V"), ("agent.jump", "⌘↓", "Alt+↓"),
                 ("agent.previous", None, "Alt+↑"), ("space.previous", None, "Alt+Shift+↑"),
                 ("space.next", None, "Alt+Shift+↓"),
                 ("pane.broadcast", "⌘B", "Alt+B"))
        for behavior, mac_chord, win_chord in table:
            with self.subTest(behavior=behavior):
                win = self.rows[behavior]["targets"]["wezterm-windows"]
                self.assertEqual((win["chord"], win["status"]), (win_chord, "configured"))
                if mac_chord is not None:
                    self.assertEqual(self.rows[behavior]["targets"]["wezterm-mac"]["chord"], mac_chord)
        # Not R: the NVIDIA overlay owns Alt+Shift+R on Windows (see tab.rename).
        self.assertEqual(self.rows["pane.previous"]["targets"]["wezterm-windows"]["key"], "phys:LeftBracket")
        # A default the profile does not set is not a configured binding, and a shell one is not the terminal's.
        for behavior, target in (("tab.new", "iterm2-mac"), ("clipboard.copy_paste", "wezterm-mac")):
            self.assertEqual(self.rows[behavior]["targets"][target]["status"], "default-unverified")
        self.assertEqual(self.rows["editing.word_back"]["targets"]["wezterm-windows"]["status"], "shell-configured")
        self.assertEqual(self.rows["font.disable_ctrl_equals"]["targets"]["wezterm-windows"]["status"], "disabled")
        self.assertIn("Herdr popup", self.rows["pane.broadcast"]["targets"]["wezterm-windows"]["description"])
        self.assertIn("Herdr sidebar", self.rows["agent.jump"]["targets"]["wezterm-windows"]["description"])
        self.assertNotIn("waiting, then failed", self.rows["agent.jump"]["targets"]["wezterm-windows"]["description"])

    def test_a_gap_names_its_reason_instead_of_reusing_a_chord(self):
        for behavior, word in (("space.previous", "space"), ("space.next", "space"),
                               ("agent.previous", "attention")):
            with self.subTest(behavior=behavior):
                cell = self.rows[behavior]["targets"]["iterm2-mac"]
                self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""))
                self.assertIn(word, cell["description"])
        self.assertEqual(self.rows["agent.jump"]["targets"]["iterm2-mac"]["chord"], "⌘↓")
        self.assertEqual(self.rows["pane.pick"]["targets"]["iterm2-mac"]["status"], "unsupported")
        # The same behavior, described per terminal: iTerm2 asks, WezTerm makes the agent exit first.
        self.assertIn("asks first", self.rows["pane.close"]["targets"]["iterm2-mac"]["description"])
        self.assertIn("agent exits first", self.rows["pane.close"]["targets"]["wezterm-windows"]["description"])

    def test_scrollback_handoff_path_covers_every_target(self):
        path = "Save scrollback to .agent-local/handoff/ and copy absolute path; a full-screen app saves only the visible page"
        for target, chord in (("iterm2-mac", "⇧⌘S"), ("wezterm-mac", "⇧⌘S"),
                              ("wezterm-windows", "Alt+Shift+S")):
            with self.subTest(target=target):
                cell = self.rows["scrollback.save_handoff"]["targets"][target]
                self.assertEqual((cell["status"], cell["chord"], cell["description"]),
                                 ("configured", chord, path))
        cell = self.rows["scrollback.save_handoff"]["targets"]["iterm2-mac"]
        self.assertEqual(cell["action"]["Text"], "bootstrap_save_scrollback()")
        self.assertEqual(cell["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertIn(("AllowClipboardAccess", True), profile.PREFERENCES)


class ValidationTests(unittest.TestCase):
    def test_stale_committed_record_fingerprint_is_rejected(self):
        # Each committed producer record carries its sources' fingerprints, so a changed
        # shortcut definition is caught against the live --fingerprint emits before it ships.
        with mock.patch.object(matrix, "live_fingerprints", return_value={"iterm2": {}, "wezterm-herdr": {}}):
            with self.assertRaisesRegex(ValueError, "Stale terminal binding"):
                matrix.checked_reference()

    def test_real_fingerprint_emits_match_the_committed_records_without_a_binary(self):
        committed = matrix.committed_records(ROOT)
        self.assertEqual(matrix.live_fingerprints(ROOT),
                         {pid: env["source_fingerprint"] for pid, env in committed.items()})

    def test_every_export_path_require_is_fingerprinted(self):
        # The records-mode export loads export_bindings.lua and everything it transitively
        # requires; a module missing from the emit fingerprints can change the exported
        # records while --check still passes. Computed live, so a future require fails here.
        import importlib.util

        spec = importlib.util.spec_from_file_location("wezterm_emit_probe", ROOT / "wezterm/herdr/emit_bindings.py")
        assert spec is not None and spec.loader is not None
        emit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(emit)
        fingerprinted = {path.resolve() for path in emit.SOURCES.values()}
        seen: set[Path] = set()
        stack = [(ROOT / "wezterm/export_bindings.lua").resolve()]
        while stack:
            path = stack.pop()
            if path in seen:
                continue
            seen.add(path)
            for name in re.findall(r"require\(['\"]([\w.-]+)['\"]\)", path.read_text(encoding="utf-8")):
                if name == "wezterm":
                    continue
                required = (ROOT / "wezterm/lib" / f"{name}.lua").resolve()
                self.assertTrue(required.is_file(), f"{path.name} requires missing module {name}")
                stack.append(required)
        self.assertEqual(seen - fingerprinted, set(), "export-path modules missing from SOURCES fingerprints")
        self.assertIn((ROOT / "herdr/bindings.json").resolve(), fingerprinted)

    def test_wezterm_emit_matches_the_committed_live_record(self):
        # Native semantics freshness: the records-mode emit (which spawns WezTerm) must
        # reproduce the committed record; the fingerprint check alone cannot see this.
        mac = Path("/Applications/WezTerm.app/Contents/MacOS/wezterm")
        if not (os.environ.get("WEZTERM_TEST_BIN") or shutil.which("wezterm") or mac.is_file()):
            self.skipTest("no WezTerm binary on this host")
        targets = matrix.assemble_targets(matrix.run_emits(ROOT))
        self.assertEqual(targets, matrix.assemble_targets(matrix.committed_records(ROOT)))

    def test_duplicate_ids_collisions_and_missing_targets_fail_closed(self):
        row = {"id": "pane.close", "status": "configured", "chord": "⌘W"}
        with self.assertRaisesRegex(ValueError, "duplicate.*id"):
            matrix.validate_records([row, dict(row)])
        with self.assertRaisesRegex(ValueError, "collision"):
            matrix.validate_records([row, dict(row, id="tab.close")])
        alias = dict(row, id="font.size", chord="Alt+= / Alt+C", bindings=[{"mods": "ALT", "key": "c"}])
        copy = dict(row, id="clipboard.copy_paste", chord="Alt+C / Alt+V", bindings=[{"mods": "ALT", "key": "c"}])
        with self.assertRaisesRegex(ValueError, "collision"):
            matrix.validate_records([alias, copy])
        with self.assertRaisesRegex(ValueError, "missing"):
            matrix.validate_targets({"iterm2-mac": [row]}, {})
        # Windows Terminal was retired as a target; neither records nor gaps may bring it back.
        targets = {target: [row] for target in matrix.TARGETS}
        gaps: dict[str, dict] = {target: {} for target in matrix.TARGETS}
        with self.assertRaisesRegex(ValueError, "unexpected terminal targets"):
            matrix.validate_targets({**targets, "windows-terminal": [row]}, gaps)
        with self.assertRaisesRegex(ValueError, "unexpected gap targets"):
            matrix.validate_targets(targets, {**gaps, "windows-terminal": {}})


def _row(behavior, chord):
    return {"id": behavior, "status": "configured", "chord": chord}


def _fake_script(pid, targets, mode="ok"):
    lines = [
        "import hashlib, json, pathlib, sys, time",
        "here = pathlib.Path(__file__).resolve().parent",
        f"with open(here.parent / 'order.log', 'a', encoding='utf-8') as log: log.write({pid!r} + '\\n')",
    ]
    early = {
        "fail": ["sys.exit(3)"],
        "hang": ["time.sleep(5)"],
        "badjson": ["print('not json')", "sys.exit(0)"],
        "spew": ["sys.stdout.write('x' * 100000)"],
        "hangtree": ["import subprocess",
                     "subprocess.Popen([sys.executable, '-c', \"import sys,time\\nwhile True:\\n open(sys.argv[1],'a').write('x')\\n time.sleep(0.05)\\n\","
                     " str(here.parent / 'heartbeat.log')])",
                     "time.sleep(10)"],
    }
    lines += early.get(mode, [])
    lines += [
        "fp = hashlib.sha256((here / 'source.txt').read_text(encoding='utf-8').encode('utf-8')).hexdigest()",
        f"env = {{'producer': {pid!r}, 'schema': 1, 'source_fingerprint': {{'source.txt': fp}}}}",
    ]
    mutations = {
        "wrongid": "env['producer'] = 'someone-else'",
        "badschema": "env['schema'] = 2",
        "bogusfp": "env['source_fingerprint'] = {'source.txt': 'bogus-not-a-hash'}",
        "extrakey": "env['extra'] = 1",
    }
    if mode in mutations:
        lines.append(mutations[mode])
    if mode != "notargets":
        lines.append(f"if '--fingerprint' not in sys.argv: env['targets'] = {targets!r}")
    lines.append("print(json.dumps(env))")
    return "\n".join(lines) + "\n"


class ProducerTests(unittest.TestCase):
    """Fake producers in a temp root: discovery order, all-or-nothing writes, stale records."""

    def make_root(self, producers):
        """producers: (folder, pid, targets, mode, timeout-or-None) tuples in a temp repo root."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for folder, pid, targets, mode, timeout in producers:
            folder_path = root / folder
            folder_path.mkdir(parents=True)
            (folder_path / "source.txt").write_text(f"source of {pid}\n", encoding="utf-8")
            (folder_path / "emit.py").write_text(_fake_script(pid, targets, mode), encoding="utf-8")
            entry = {"id": pid, "emit": ["python3", "-B", f"{folder}/emit.py"]}
            if timeout is not None:
                entry["apply_timeout"] = timeout
            (folder_path / "component.json").write_text(json.dumps({"components": [entry]}), encoding="utf-8")
        gaps = matrix.gaps_path(root)
        gaps.parent.mkdir(parents=True)
        gaps.write_text(json.dumps({target: {} for target in matrix.TARGETS}), encoding="utf-8")
        generated = matrix.reference_path(root)
        generated.parent.mkdir(parents=True, exist_ok=True)
        generated.write_text("sentinel-reference\n", encoding="utf-8")
        records = matrix.records_dir(root)
        records.mkdir(parents=True)
        (records / "producer-a.json").write_text("sentinel-record\n", encoding="utf-8")
        return root

    @staticmethod
    def standard_producers(mode_a="ok", mode_b="ok", timeout_b=None, targets_b=None):
        # Folder order (alpha, zeta) is the reverse of producer-id order (producer-a, producer-b).
        return [
            ("zeta", "producer-a", {"iterm2-mac": [_row("pane.close", "⌘W")]}, mode_a, None),
            ("alpha", "producer-b", targets_b or {"wezterm-mac": [_row("pane.close", "⌘W")],
                                                  "wezterm-windows": [_row("pane.close", "Alt+W")]}, mode_b, timeout_b),
        ]

    def sentinels(self, root):
        return (matrix.reference_path(root).read_bytes(),
                (matrix.records_dir(root) / "producer-a.json").read_bytes())

    def assert_sentinels_unchanged(self, root, before):
        self.assertEqual(self.sentinels(root), before)

    def test_producers_run_sorted_by_id_before_assembly(self):
        root = self.make_root(self.standard_producers())
        envelopes = matrix.run_emits(root)
        self.assertEqual((root / "order.log").read_text(encoding="utf-8").splitlines(),
                         ["producer-a", "producer-b"])
        targets = matrix.assemble_targets(envelopes)
        data = matrix.build_matrix(targets, {target: {} for target in matrix.TARGETS})
        [behavior] = data["behaviors"]
        self.assertEqual(behavior["targets"]["wezterm-windows"]["chord"], "Alt+W")
        # Fingerprint mode omits targets and hashes the producer's own source file.
        fps = matrix.run_emits(root, fingerprint_only=True)
        for pid, folder in (("producer-a", "zeta"), ("producer-b", "alpha")):
            self.assertNotIn("targets", fps[pid])
            expect = hashlib.sha256((root / folder / "source.txt").read_text(encoding="utf-8").encode("utf-8")).hexdigest()
            self.assertEqual(fps[pid]["source_fingerprint"], {"source.txt": expect})

    def test_failed_timed_out_and_malformed_producers_abort_before_any_write(self):
        cases = [
            ("producer exit", self.standard_producers(mode_b="fail"), None),
            ("producer timeout", self.standard_producers(mode_b="hang", timeout_b=1), None),
            ("bad json", self.standard_producers(mode_b="badjson"), None),
            ("wrong producer id", self.standard_producers(mode_b="wrongid"), None),
            ("unknown schema", self.standard_producers(mode_b="badschema"), None),
            ("missing targets", self.standard_producers(mode_b="notargets"), None),
            ("bogus fingerprint", self.standard_producers(mode_b="bogusfp"), "fingerprint"),
            ("extra envelope key", self.standard_producers(mode_b="extrakey"), "envelope keys"),
            ("duplicate target", self.standard_producers(
                targets_b={"iterm2-mac": [_row("pane.close", "⌘W")]}), "duplicate target"),
        ]
        for label, producers, needle in cases:
            with self.subTest(label=label):
                root = self.make_root(producers)
                before = self.sentinels(root)
                with self.assertRaisesRegex(ValueError, needle or "producer-b"):
                    matrix.apply_generator(root)
                self.assert_sentinels_unchanged(root, before)
                self.assertEqual(sorted(p.name for p in matrix.records_dir(root).iterdir()),
                                 ["producer-a.json"])

    def test_apply_writes_records_then_check_catches_tampering(self):
        root = self.make_root(self.standard_producers())
        matrix.apply_generator(root)
        record = matrix.records_dir(root) / "producer-a.json"
        committed = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(committed["producer"], "producer-a")
        self.assertEqual(committed["targets"]["iterm2-mac"][0]["chord"], "⌘W")
        self.assertTrue(matrix.checked_reference(root))
        script = matrix.reference_path(root)
        self.assertIn("⌘W", script.read_text(encoding="utf-8"))
        # A tampered committed fingerprint fails the check gate.
        committed["source_fingerprint"]["source.txt"] = "0" * 64
        record.write_text(json.dumps(committed), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Stale terminal binding"):
            matrix.checked_reference(root)
        # And so does a changed producer source after the record is restored.
        record.write_text(json.dumps({**committed, "source_fingerprint": {"source.txt": hashlib.sha256(
            (root / "zeta/source.txt").read_text(encoding="utf-8").encode("utf-8")).hexdigest()}}), encoding="utf-8")
        (root / "zeta/source.txt").write_text("changed\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Stale terminal binding"):
            matrix.checked_reference(root)

    def test_apply_never_reads_committed_records(self):
        root = self.make_root(self.standard_producers())
        (matrix.records_dir(root) / "producer-a.json").write_text("not even json\n", encoding="utf-8")
        matrix.apply_generator(root)
        reference = matrix.reference_path(root).read_text(encoding="utf-8")
        self.assertIn("⌘W", reference)

    def test_apply_removes_orphaned_records_after_a_producer_rename(self):
        root = self.make_root(self.standard_producers())
        matrix.apply_generator(root)
        # An orphan record for a producer that no longer exists fails the check gate.
        orphan = matrix.records_dir(root) / "producer-gone.json"
        orphan.write_text((matrix.records_dir(root) / "producer-a.json").read_text(encoding="utf-8"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "orphan"):
            matrix.checked_reference(root)
        # Rename producer-b to producer-c in its fragment and script; apply removes the old records.
        targets_b = {"wezterm-mac": [_row("pane.close", "⌘W")], "wezterm-windows": [_row("pane.close", "Alt+W")]}
        (root / "alpha/emit.py").write_text(_fake_script("producer-c", targets_b), encoding="utf-8")
        entry = {"id": "producer-c", "emit": ["python3", "-B", "alpha/emit.py"]}
        (root / "alpha/component.json").write_text(json.dumps({"components": [entry]}), encoding="utf-8")
        matrix.apply_generator(root)
        self.assertFalse(orphan.exists())
        self.assertFalse((matrix.records_dir(root) / "producer-b.json").exists())
        self.assertTrue((matrix.records_dir(root) / "producer-c.json").is_file())
        self.assertTrue(matrix.checked_reference(root))

    def test_huge_producer_output_is_rejected_at_the_cap(self):
        root = self.make_root(self.standard_producers(mode_b="spew"))
        before = self.sentinels(root)
        with mock.patch.object(matrix, "EMIT_OUTPUT_LIMIT", 1024):
            with self.assertRaisesRegex(ValueError, "output exceeds"):
                matrix.apply_generator(root)
        self.assert_sentinels_unchanged(root, before)

    def test_discovery_clamps_unbounded_timeouts(self):
        # A huge finite timeout clamps to the limit; a non-finite one is not a number to clamp,
        # so discovery falls back to the default (dt_core rejects all three outright).
        for label, timeout, expect in (("huge", 10**9, 600), ("infinite", float("inf"), 60), ("nan", float("nan"), 60)):
            with self.subTest(label=label):
                root = self.make_root(self.standard_producers(timeout_b=timeout))
                by_id = {p["id"]: p for p in matrix.discover_producers(root)}
                self.assertEqual(by_id["producer-b"]["timeout"], expect)

    def test_timeout_kills_the_whole_process_tree(self):
        import time

        root = self.make_root(self.standard_producers(mode_b="hangtree", timeout_b=1))
        with self.assertRaisesRegex(ValueError, "timed out"):
            matrix.run_emits(root)
        heartbeat = root / "heartbeat.log"
        for _ in range(100):
            if heartbeat.is_file() and heartbeat.stat().st_size:
                break
            time.sleep(0.05)
        self.assertTrue(heartbeat.is_file(), "the grandchild never ran")
        size = heartbeat.stat().st_size
        time.sleep(0.6)
        self.assertEqual(heartbeat.stat().st_size, size, "the grandchild survived the timeout kill")


class ArtifactTests(unittest.TestCase):
    def test_generated_pages_match_the_reference_and_stale_output_is_rejected(self):
        data = matrix.checked_reference()
        outputs = {matrix.PAGES / name: text for name, text in matrix.render_markdown(data).items()}
        self.assertTrue(matrix.artifacts_current(outputs))
        with tempfile.TemporaryDirectory() as directory:
            pages = Path(directory) / "pages"
            pages.mkdir()
            artifact = pages / "index.md"
            artifact.write_text("old", encoding="utf-8")
            self.assertFalse(matrix.artifacts_current({artifact: "new"}, pages))
            self.assertTrue(matrix.artifacts_current({artifact: "old"}, pages))
            # A page the generator stopped writing is stale output.
            (pages / "gone.md").write_text("x", encoding="utf-8")
            self.assertFalse(matrix.artifacts_current({artifact: "old"}, pages))


    def test_every_relative_link_in_generated_pages_resolves(self):
        # Relative links are computed from the pages' location; a moved output tree strands any
        # link still spelled for the old depth, so resolve every one against the real filesystem.
        for name, text in matrix.render_markdown(matrix.checked_reference()).items():
            for target in re.findall(r"\]\(([^)]+)\)", text):
                target = target.split("#", 1)[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                self.assertTrue((matrix.PAGES / target).resolve().is_file(),
                                f"{name}: broken relative link {target}")


if __name__ == "__main__":
    unittest.main()
