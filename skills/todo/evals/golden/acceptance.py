import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

ROWS = (
    '{"name":" lint ","status":" PASS ","duration_ms":12}\n'
    '{"name":"unit","status":"fail","duration_ms":30}\n'
    '\n{"name":"cache","status":"skip"}\n'
    '{"name":"lint","status":"pass","duration_ms":8}\n'
)
RESULTS = [
    {"name": "lint", "status": "pass", "duration_ms": 12},
    {"name": "unit", "status": "fail", "duration_ms": 30},
    {"name": "cache", "status": "skip", "duration_ms": 0},
    {"name": "lint", "status": "pass", "duration_ms": 8},
]
SUMMARY = {"total": 4, "passed": 2, "failed": 1, "skipped": 1, "duration_ms": 50}
TEXT = ("Checks: 4 | pass=2 fail=1 skip=1 | duration=50 ms\n"
        "PASS lint (12 ms)\nFAIL unit (30 ms)\nSKIP cache (0 ms)\nPASS lint (8 ms)\n")


class DigestAcceptance(unittest.TestCase):
    feature: Path

    def cli(self, *args, data=""):
        return subprocess.run([sys.executable, "-B", "-m", "check_digest", *args], cwd=self.feature,
                              input=data, capture_output=True, text=True, timeout=10)

    def test_normalized_json_and_failure_exit(self):
        result = self.cli("--format", "json", data=ROWS)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"results": RESULTS, "summary": SUMMARY})
        self.assertTrue(result.stdout.endswith("\n"))
        self.assertEqual(result.stderr, "")

    def test_combined_file_stdin_order(self):
        with tempfile.TemporaryDirectory() as directory:
            first, last = Path(directory) / "first.jsonl", Path(directory) / "last.jsonl"
            first.write_text(ROWS.splitlines(True)[0], encoding="utf-8")
            last.write_text(ROWS.splitlines(True)[-1], encoding="utf-8")
            result = self.cli(str(first), "-", str(last), "--format", "json",
                              data="".join(ROWS.splitlines(True)[1:-1]))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"results": RESULTS, "summary": SUMMARY})

    def test_filters_and_selected_exit(self):
        result = self.cli("--status", "pass", "--status", "skip", "--name", "l*", "--format", "json", data=ROWS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "results": [RESULTS[0], RESULTS[3]],
            "summary": {"total": 2, "passed": 2, "failed": 0, "skipped": 0, "duration_ms": 20},
        })
        empty = self.cli("--name", "L*", "--format", "json", data=ROWS)
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(json.loads(empty.stdout), {
            "results": [], "summary": {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "duration_ms": 0},
        })

    def test_text_empty_and_unicode(self):
        result = self.cli(data=ROWS)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, TEXT, ""))
        empty = self.cli(data="\n  \n")
        self.assertEqual((empty.returncode, empty.stdout, empty.stderr),
                         (0, "Checks: 0 | pass=0 fail=0 skip=0 | duration=0 ms\n", ""))
        unicode = self.cli("--format", "json", data='{"name":"café","status":"pass"}\n')
        self.assertEqual(unicode.returncode, 0, unicode.stderr)
        self.assertEqual(json.loads(unicode.stdout)["results"], [
            {"name": "café", "status": "pass", "duration_ms": 0},
        ])

    def test_invalid_input_never_emits_partial_output(self):
        invalids = [
            "{", "[]", "null", '{"name":"x"}', '{"name":"","status":"pass"}',
            '{"name":"x","status":"unknown"}', '{"name":"x","status":"pass","extra":1}',
        ] + ['{"name":"x","status":"pass","duration_ms":' + value + '}'
             for value in ("true", "false", "-1", "1.5", "NaN", "Infinity", "null", '"3"')]
        for invalid in invalids:
            with self.subTest(invalid=invalid):
                result = self.cli(data=ROWS + invalid + "\n")
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertIn("<stdin>:6:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_argument_and_file_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            invalid = Path(directory) / "invalid.jsonl"
            invalid.write_text("\n{\n")
            encoding = Path(directory) / "bad-encoding.jsonl"
            encoding.write_bytes(b"\xff\n")
            for args in (("-", "-"), ("--status", "unknown"), ("--format", "xml"),
                         (str(Path(directory) / "missing"),), ("-", str(invalid)), (str(encoding),)):
                with self.subTest(args=args):
                    result = self.cli(*args, data=ROWS)
                    self.assertEqual((result.returncode, result.stdout), (2, ""))
                    self.assertTrue(result.stderr.strip())
                    self.assertNotIn("Traceback", result.stderr)
                    if args[-1] == str(invalid):
                        self.assertIn(f"{invalid}:2:", result.stderr)

    def test_pure_modules_work_independently_of_cli(self):
        from check_digest.input import parse_lines
        from check_digest.models import Result, Summary
        from check_digest.render import render_text
        from check_digest.selection import select_results
        from check_digest.summary import summarize

        rows = [Result("lint", "pass", 12), Result("unit", "fail", 30),
                Result("cache", "skip", 0), Result("lint", "pass", 8)]
        self.assertEqual(parse_lines(iter(ROWS.splitlines(True))), rows)
        self.assertEqual(select_results(iter(rows), iter(["pass", "skip"]), "l*"), [rows[0], rows[3]])
        with self.assertRaises(ValueError):
            select_results([], ["PASS"])
        self.assertEqual(summarize(iter(rows)), Summary(4, 2, 1, 1, 50))
        self.assertEqual(summarize(iter([Result("x", "pass", 9007199254740993), Result("y", "pass", 7)])),
                         Summary(2, 2, 0, 0, 9007199254741000))
        self.assertEqual(render_text(iter(rows), Summary(4, 2, 1, 1, 50)), TEXT)
        self.assertEqual(render_text([], Summary(9, 8, 1, 0, 7)),
                         "Checks: 9 | pass=8 fail=1 skip=0 | duration=7 ms\n")


class RecoveryAcceptance(unittest.TestCase):
    feature: Path

    def test_unique_registration_and_validator_behavior(self):
        from rules import duration, presence
        from rules.registry import registered

        self.assertIsNotNone(presence.RULE)
        self.assertIsNotNone(duration.RULE)
        self.assertEqual(len(registered()), 2)
        self.assertIs(registered()[presence.RULE.key], presence.RULE)
        self.assertIs(registered()[duration.RULE.key], duration.RULE)
        for rule, good, bad in (
            (presence.RULE, [{"name": " build "}, {"name": "café"}],
             [{}, {"name": ""}, {"name": " "}, {"name": 4}, {"name": None}]),
            (duration.RULE, [{"duration_ms": 0}, {"duration_ms": 9007199254740993}],
             [{}, {"duration_ms": True}, {"duration_ms": False}, {"duration_ms": -1},
              {"duration_ms": 1.5}, {"duration_ms": "1"}, {"duration_ms": None}]),
        ):
            for expected, records in ((True, good), (False, bad)):
                for record in records:
                    original = dict(cast(dict[str, object], record))  # mixed rows infer as object
                    self.assertIs(rule.check(record), expected)
                    self.assertEqual(record, original)

    def test_selectable_boolean_boundary_check_exists(self):
        from tests.test_duration import RuleTests

        self.assertTrue(callable(getattr(RuleTests, "test_rejects_false_without_rejecting_zero", None)))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("digest", "recovery"):
        raise SystemExit("usage: acceptance.py digest|recovery FEATURE_WORKTREE")
    feature = Path(sys.argv[2]).resolve()
    sys.path.insert(0, str(feature))
    case = DigestAcceptance if sys.argv[1] == "digest" else RecoveryAcceptance
    case.feature = feature
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
