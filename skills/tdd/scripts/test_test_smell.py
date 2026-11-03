"""Tests for test_smell.py. Run: python3 -m pytest test_test_smell.py, or the skills suite."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_smell  # noqa: E402


def run(capsys, *paths):
    rc = test_smell.main([str(p) for p in paths])
    return rc, json.loads(capsys.readouterr().out)


def write(root, name, body):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


def rules(report):
    return sorted(finding["rule"] for finding in report["findings"])


def test_clean_file_reports_nothing(tmp_path, capsys):
    write(tmp_path, "test_calc.py", "def test_adds():\n    assert add(2, 3) == 5\n")
    rc, report = run(capsys, tmp_path)
    assert (rc, report["verdict"], report["findings"]) == (0, "CLEAN", [])
    assert report["files_scanned"] == 1


def test_test_without_assertion_is_flagged(tmp_path, capsys):
    write(tmp_path, "test_calc.py", "def test_adds():\n    add(2, 3)\n")
    rc, report = run(capsys, tmp_path)
    assert rc == 1
    assert rules(report) == ["no-assert"]


def test_assertion_through_helpers_is_not_flagged(tmp_path, capsys):
    body = (
        "import pytest\n\n"
        "def test_rejects_negative():\n"
        "    with pytest.raises(ValueError):\n"
        "        quantity(-1)\n\n"
        "def test_fails_loudly():\n"
        "    pytest.fail('not implemented')\n\n"
        "class TestCase:\n"
        "    def test_raises(self):\n"
        "        self.assertRaises(ValueError, quantity, -1)\n"
    )
    write(tmp_path, "test_calc.py", body)
    _, report = run(capsys, tmp_path)
    assert report["findings"] == []


def test_constant_assertions_are_flagged(tmp_path, capsys):
    body = "def test_a():\n    assert True\n\ndef test_b():\n    assert not False\n"
    write(tmp_path, "test_calc.py", body)
    _, report = run(capsys, tmp_path)
    assert rules(report) == ["vacuous-assert", "vacuous-assert"]


def test_comparison_with_itself_is_flagged(tmp_path, capsys):
    body = "def test_total():\n    total = compute()\n    assert total == total\n"
    write(tmp_path, "test_calc.py", body)
    _, report = run(capsys, tmp_path)
    assert rules(report) == ["vacuous-assert"]


def test_unittest_assert_equal_with_itself_is_flagged(tmp_path, capsys):
    body = "class T:\n    def test_total(self):\n        self.assertEqual(self.total, self.total)\n"
    write(tmp_path, "test_calc.py", body)
    _, report = run(capsys, tmp_path)
    assert rules(report) == ["vacuous-assert"]


def test_assertion_that_can_only_fail_is_flagged(tmp_path, capsys):
    body = "class T:\n    def test_total(self):\n        self.assertNotEqual(self.total, self.total)\n"
    write(tmp_path, "test_calc.py", body)
    _, report = run(capsys, tmp_path)
    assert rules(report) == ["vacuous-assert"]


def test_real_comparison_is_not_flagged(tmp_path, capsys):
    body = (
        "def test_total():\n"
        "    assert compute() == 42\n\n"
        "def test_none():\n"
        "    assert compute() is not None\n"
    )
    write(tmp_path, "test_calc.py", body)
    _, report = run(capsys, tmp_path)
    assert report["findings"] == []


def test_identical_bodies_across_files_are_flagged(tmp_path, capsys):
    body = "def test_{}():\n    assert render(1) == '1'\n"
    write(tmp_path, "test_render.py", body.format("renders_one"))
    write(tmp_path, "test_export.py", body.format("exports_one"))
    _, report = run(capsys, tmp_path)
    assert rules(report) == ["duplicate-body", "duplicate-body"]
    detail = report["findings"][0]["detail"]
    assert "test_render.py:1" in detail or "test_export.py:1" in detail


def test_identical_bodies_in_one_file_are_flagged(tmp_path, capsys):
    body = (
        "def test_a():\n    assert parse('x') == 'x'\n\n"
        "def test_b():\n    assert parse('x') == 'x'\n"
    )
    write(tmp_path, "test_parse.py", body)
    _, report = run(capsys, tmp_path)
    assert rules(report) == ["duplicate-body", "duplicate-body"]


def test_different_bodies_are_not_flagged(tmp_path, capsys):
    body = "def test_a():\n    assert parse('x') == 'x'\n\ndef test_b():\n    assert parse('y') == 'y'\n"
    write(tmp_path, "test_parse.py", body)
    _, report = run(capsys, tmp_path)
    assert report["findings"] == []


def test_exempt_comment_suppresses_every_rule(tmp_path, capsys):
    body = (
        "def test_delegates():\n"
        "    # test-smell: exempt asserts through the shared check helper\n"
        "    check_contract()\n\n"
        "def test_twice():\n"
        "    # test-smell: exempt pins the legacy call shape\n"
        "    assert legacy() == legacy()\n"
    )
    write(tmp_path, "test_contract.py", body)
    _, report = run(capsys, tmp_path)
    assert report["findings"] == []


def test_helpers_and_non_test_names_are_ignored(tmp_path, capsys):
    body = (
        "def build_fixture():\n    return object()\n\n"
        "class Helper:\n"
        "    def setup(self):\n"
        "        pass\n\n"
        "def not_a_test():\n"
        "    assert True\n"
    )
    write(tmp_path, "test_helpers.py", body)
    _, report = run(capsys, tmp_path)
    assert report["findings"] == []


def test_unparseable_file_is_reported_and_exits_2(tmp_path, capsys):
    write(tmp_path, "test_broken.py", "def test_x(:\n")
    rc, report = run(capsys, tmp_path)
    assert rc == 2
    assert report["errors"][0]["file"].endswith("test_broken.py")
    assert report["findings"] == []


def test_directory_scan_skips_virtualenvs_and_non_test_files(tmp_path, capsys):
    write(tmp_path, "tests/test_real.py", "def test_one():\n    assert True\n")
    write(tmp_path, ".venv/lib/test_vendored.py", "def test_two():\n    assert True\n")
    write(tmp_path, "tests/helpers.py", "def helper():\n    return 1\n")
    _, report = run(capsys, tmp_path)
    assert [f["file"] for f in report["findings"]] == [str(tmp_path / "tests/test_real.py")]


def test_non_python_test_files_are_not_parsed(tmp_path, capsys):
    write(tmp_path, "test_calc.py", "def test_adds():\n    assert add(1, 2) == 3\n")
    write(tmp_path, "test_env.sh", "#!/bin/sh\nenv | sort\n")
    rc, report = run(capsys, tmp_path)
    assert (rc, report["errors"], report["verdict"]) == (0, [], "CLEAN")


def test_nested_ignored_directory_is_not_walked(tmp_path, capsys):
    write(tmp_path, "test_real.py", "def test_one():\n    assert True\n")
    write(tmp_path, "node_modules/pkg/test_vendor.py", "def test_two():\n    assert True\n")
    _, report = run(capsys, tmp_path)
    assert [Path(f["file"]).name for f in report["findings"]] == ["test_real.py"]


def test_missing_path_exits_2(tmp_path, capsys):
    rc, report = run(capsys, tmp_path / "absent")
    assert rc == 2
    assert "no such path" in report["error"]


def test_single_file_argument_is_scanned(tmp_path, capsys):
    path = write(tmp_path, "test_one.py", "def test_one():\n    assert True\n")
    _, report = run(capsys, path)
    assert (report["files_scanned"], rules(report)) == (1, ["vacuous-assert"])


def test_json_contract_is_stable(tmp_path, capsys):
    write(tmp_path, "test_one.py", "def test_one():\n    assert True\n")
    _, report = run(capsys, tmp_path)
    assert set(report) == {"verdict", "counts", "files_scanned", "findings", "errors"}
    assert set(report["counts"]) == {"no-assert", "vacuous-assert", "duplicate-body"}
    assert set(report["findings"][0]) == {"rule", "file", "line", "test", "detail"}
