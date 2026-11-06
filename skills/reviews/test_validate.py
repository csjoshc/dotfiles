# Tests for validate.py's on-disk proof verification (proof_targets_exist).
# Transcripts are built from a literal template; repo root transcripts untouched.
from __future__ import annotations

import json
import runpy
import shlex
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import validate

pytestmark = pytest.mark.pure

TRANSCRIPT = """```REVIEW-FINDINGS
[{{
  "id": "F-001",
  "category": "Bug",
  "lens": "bug-hunter",
  "file": "x.py",
  "line": 1,
  "rule_code": "N/A",
  "severity": "{severity}",
  "source": "lens-derived",
  "checklist_score": "4/5",
  "status": "VALIDATED",
  "evidence": "response.json() without checking state",
  "proof": {proof},
  "suggested_fix": "guard it"
}}]
```
"""


def run_check(proof: str, repo: Path | None, severity: str = "CRITICAL"):
    text = TRANSCRIPT.format(severity=severity, proof=json.dumps(proof))
    t = validate.parse_transcript(text, skill="pr-review", repo=repo)
    assert len(t.findings) == 1
    return validate.proof_targets_exist(t)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "suite_test.py").write_text("def test_login():\n    pass\n")
    return tmp_path


def test_existing_file_proof_passes(repo):
    assert run_check("tests/suite_test.py shows the diff", repo) == []


def test_fabricated_path_fails(repo):
    errors = run_check("curl -s tests/missing_suite_test.py returns 404", repo)
    assert any("does not exist" in e for e in errors)


def test_missing_test_id_fails(repo):
    errors = run_check("pytest tests/suite_test.py::test_missing_case exits 1", repo)
    assert any("does not appear" in e for e in errors)


def test_existing_test_id_passes(repo):
    assert run_check("pytest tests/suite_test.py::test_login exits 0", repo) == []


def test_windows_backslash_path_resolves(repo):
    # Proofs authored on Windows use backslashes; they must resolve to the
    # same file as forward-slash tokens.
    assert run_check("tests\\suite_test.py::test_login exits 0", repo) == []


def test_missing_test_id_fails_with_backslash_path(repo):
    errors = run_check("pytest tests\\suite_test.py::test_missing_case exits 1", repo)
    assert any("does not appear" in e for e in errors)


def test_non_ascii_target_file_reads_as_utf8(tmp_path: Path) -> None:
    # Target files are read byte-identically on all platforms; without an
    # explicit encoding Windows would decode this as cp1252.
    (tmp_path / "readme.md").write_text(
        "check Café-Münzen ✓\n", encoding="utf-8",
    )
    text = TRANSCRIPT.format(
        severity="CRITICAL", proof=json.dumps("readme.md::Café-Münzen"),
    )
    t = validate.parse_transcript(text, skill="pr-review", repo=tmp_path)
    assert len(t.findings) == 1
    assert validate.proof_targets_exist(t) == []


def test_url_only_proof_is_a_note_not_an_error(repo, capsys):
    errors = run_check("https://git.example/ci/job/123 failed with the trace", repo)
    assert errors == []
    assert "not verified offline" in capsys.readouterr().out


def test_medium_finding_needs_no_proof(repo):
    assert run_check("plain narrative proof", repo, severity="MEDIUM") == []


def test_untouched_without_repo_flag(repo):
    # No --repo passed: the presence-only rule stays the contract.
    assert run_check("tests/missing_suite_test.py", None) == []


def test_registrar_still_lists_all_checks():
    names = [fn.__name__ for fn in validate._CHECKS]
    assert "structural_findings_have_proof" in names
    assert "proof_targets_exist" in names
    assert "fixed_findings_resolve" in names


def fixed_errors(fixed: str, status: str = "VALIDATED"):
    text = TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"').replace("VALIDATED", status)
    t = validate.parse_transcript(text + "\n```REVIEW-FIXED\n" + fixed + "\n```\n", skill="pr-review")
    return validate.fixed_findings_resolve(t)


def test_fixed_row_for_a_validated_finding_passes():
    assert fixed_errors('[{"id": "F-001", "commit": "4d06a86", "verification": "rerun exits 0"}]') == []


@pytest.mark.parametrize("fixed,status,needle", [
    ('[{"id": "F-009", "verification": "rerun exits 0"}]', "VALIDATED", "no REVIEW-FINDINGS row"),
    ('[{"id": "F-001", "verification": "rerun exits 0"}]', "DISMISSED", "is DISMISSED"),
    ('[{"id": "F-001", "commit": "4d06a86"}]', "VALIDATED", "missing verification"),
    ('[{"id": "F-001", "verification": "a"}, {"id": "F-001", "verification": "b"}]',
     "VALIDATED", "listed twice"),
    ('"F-001 fixed in 4d06a86"', "VALIDATED", "not a list of rows"),
])
def test_fixed_row_that_does_not_resolve_fails(fixed, status, needle):
    errors = fixed_errors(fixed, status)
    assert any(needle in e for e in errors), errors


def test_transcript_without_fixes_needs_no_fixed_block():
    t = validate.parse_transcript(TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"'), skill="pr-review")
    assert len(t.findings) == 1
    assert validate.fixed_findings_resolve(t) == []


def test_json_findings_preserve_escapes_and_multiple_blocks(capsys):
    first = TRANSCRIPT.format(severity="MEDIUM", proof=json.dumps('C:\\repo\\x.py\n"quoted" ✓'))
    second = first.replace("F-001", "F-002")
    t = validate.parse_transcript(first + second, skill="pr-review", fragment=True)
    assert [f.fields["id"] for f in t.findings] == ["F-001", "F-002"]
    assert t.findings[0].fields["proof"] == 'C:\\repo\\x.py\n"quoted" ✓'
    assert t.findings[0].fields["line"] == 1
    assert validate.run(t) == 0, capsys.readouterr().out


def test_empty_findings_body_fails_instead_of_disappearing(capsys):
    t = validate.parse_transcript("```REVIEW-FINDINGS\n\n```\n",
                                  skill="pr-review", fragment=True)
    assert validate.run(t) == 1
    output = capsys.readouterr().out
    assert "REVIEW-FINDINGS" in output
    assert "line" in output and "column" in output


@pytest.mark.parametrize("body", ["{}", "null", "[null]", '[{"id": "F-001"}, false]'])
def test_findings_require_an_array_of_objects(body, capsys):
    t = validate.parse_transcript(f"```REVIEW-FINDINGS\n{body}\n```\n",
                                  skill="pr-review", fragment=True)
    assert validate.run(t) == 1
    assert "array of objects" in capsys.readouterr().out


@pytest.mark.parametrize("rule,row", [
    ("bug-line16", {"category": "Bug", "file": "shop/refunds.py", "line": 16,
                    "evidence": "requested_cents >= remaining"}),
    ("bug-line16", {"category": "Bug", "file": "shop/refunds.py", "line": "16-17",
                    "evidence": "requested_cents >= remaining"}),
    ("format", {"source": "lens-derived", "checklist_score": "4/5",
                "severity": "CRITICAL", "proof": "pytest tests/refunds.py"}),
    ("gift-test-gap", {"category": "Test Gap", "evidence": "GIFT_CARD_BONUS_CENTS untested"}),
    ("plan-leak", {"file": ".agent-local/plan/x.md", "severity": "HIGH"}),
    ("layer-proof", {"category": "Layer", "proof": "infra.http_client imports services.orders"}),
    ("cleanup-sources", {"source": "rubric-derived"}),
])
def test_eval_helper_reads_json(rule, row, tmp_path, monkeypatch):
    skills = Path(__file__).parents[1]
    skill = "cleanup" if rule in {"layer-proof", "cleanup-sources"} else "pr-review"
    evals = skills / skill / "evals"
    cases = json.loads((evals / "evals.json").read_text(encoding="utf-8"))["cases"]
    case = next(c for c in cases if c.get("check", {}).get("cmd") == f"python3 blocks.py {rule}")
    runner = runpy.run_path(str(skills / "skillsmith/scripts/run_evals.py"))
    runner["stage_fixtures"](case, evals, tmp_path)
    (tmp_path / "output.txt").write_text(
        "```REVIEW-FINDINGS\n" + json.dumps([row]) + "\n```\n", encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "validate")
    monkeypatch.setattr(sys, "argv", shlex.split(case["check"]["cmd"])[1:])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(tmp_path / "blocks.py"), run_name="__main__")
    assert result.value.code == 0
    assert Path(sys.modules["validate"].__file__) == tmp_path / "validate.py"


@pytest.mark.parametrize("rule,body", [
    ("format", "- id: F-001\n  source: lens-derived\n  checklist_score: 4/5"),
    ("format", '[{"source": "lens-derived", "checklist_score": "4/5",}]'),
    ("format", '[{"source": "lens-derived", "checklist_score": "4/5", "severity": "CRITICAL"}]'),
    ("bug-line16", '[{"category": "Bug", "file": "refunds.py", "line": 20, '
                   '"evidence": "requested_cents >= remaining"}]'),
    ("cleanup-sources", '[{"source": "lens-derived"}]'),
    ("cleanup-sources", '[{"evidence": "source: rubric-derived"}]'),
    ("layer-proof", '[{"category": "Layer"}, {"category": "Bug", "proof": "unrelated"}]'),
    ("layer-proof", '[{"category": "Layer", "proof": "  "}]'),
    ("format", "[]"),
    ("format", "[null]"),
])
def test_eval_helper_rejects_invalid_findings(rule, body, tmp_path, monkeypatch):
    helper = Path(__file__).parents[1] / "pr-review/evals/files/blocks.py"
    (tmp_path / "output.txt").write_text(
        "```REVIEW-FINDINGS\n" + body + "\n```\n", encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [str(helper), rule])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(helper), run_name="__main__")
    assert result.value.code == 1


def full_transcript():
    return """```REVIEW-PHASE-0
| tool | rule | file | line | severity | status |
| --- | --- | --- | --- | --- | --- |
| ruff | F401 | x.py | 1 | HIGH | RESOLVED |
```
REVIEW-GATE: phase-0 → phase-1. Proceeding: yes.
""" + TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"') + """
REVIEW-GATE: phase-1 → report. Proceeding: yes.
REVIEW-GATE: report → post. Proceeding: yes.
```REVIEW-LEDGER
{"ledger": {"phase": "report", "findings_total": 1, "validated": 1,
            "dismissed": 0, "deferred": 0, "critical": 0,
            "confidence": "MEDIUM", "plan_present": false}}
```
```REVIEW-FIXED
[{"id": "F-001", "verification": "pytest tests/suite_test.py exits 0"}]
```
"""


@pytest.mark.parametrize("skill", ["cleanup", "pr-review"])
def test_json_transcript_validates_with_unchanged_markdown_envelope(skill, capsys):
    t = validate.parse_transcript(full_transcript(), skill=skill)
    assert t.ledger["plan_present"] is False
    assert t.ledger["findings_total"] == 1
    assert t.phase_0_rows[0]["status"] == "RESOLVED"
    assert len(t.gate_lines) == 3
    assert t.fixed_blocks[0][0]["id"] == "F-001"
    assert validate.run(t) == 0, capsys.readouterr().out


@pytest.mark.parametrize("name,body", [
    ("REVIEW-FINDINGS", '[{"id": "F-001"}'),
    ("REVIEW-LEDGER", '{"ledger":'),
    ("REVIEW-FIXED", '[{"id": "F-001",}]'),
    ("REVIEW-FINDINGS", "- id: F-001\n  category: Bug"),
    ("REVIEW-LEDGER", "ledger:\n  phase: complete"),
    ("REVIEW-FIXED", "- id: F-001\n  verification: rerun"),
])
def test_cli_rejects_malformed_json_and_legacy_yaml(name, body, tmp_path, monkeypatch, capsys):
    path = tmp_path / "review.md"
    path.write_text(f"```REVIEW-FINDINGS\n[]\n```\n```{name}\n{body}\n```\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["validate.py", "--transcript", str(path), "--fragment"])
    assert validate.main() == 1
    output = capsys.readouterr().out
    assert name in output and "line" in output and "column" in output
    assert "Traceback" not in output


@pytest.mark.parametrize("name,body,needle", [
    ("REVIEW-LEDGER", "[]", '"ledger" object'),
    ("REVIEW-LEDGER", '{"ledger": []}', '"ledger" object'),
    ("REVIEW-LEDGER", "null", '"ledger" object'),
    ("REVIEW-FIXED", "{}", "not a list of rows"),
    ("REVIEW-FIXED", "[null]", "not a list of rows"),
])
def test_machine_block_shapes_fail(name, body, needle, capsys):
    text = TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"')
    t = validate.parse_transcript(text + f"```{name}\n{body}\n```\n",
                                  skill="pr-review", fragment=True)
    assert validate.run(t) == 1
    assert needle in capsys.readouterr().out


@pytest.mark.parametrize("before,after,needle", [
    ('"source": "lens-derived"', '"source": "unknown"', "source"),
    ('"findings_total": 1', '"findings_total": 0', "findings_total=0"),
    ('"validated": 1', '"validated": 0', "validated=0"),
    ('"confidence": "MEDIUM"', '"confidence": "HIGH"', "requires plan_present=true"),
    ('"severity": "MEDIUM"', '"severity": "CRITICAL"', "critical=0"),
    ("HIGH | RESOLVED", "HIGH | OPEN", "OPEN HIGH/CRITICAL"),
    ("REVIEW-GATE: report → post. Proceeding: yes.", "", "referencing 'post'"),
])
def test_json_preserves_independent_validation_policies(before, after, needle, capsys):
    t = validate.parse_transcript(full_transcript().replace(before, after), skill="cleanup"
                                  if "HIGH |" in before else "pr-review")
    assert validate.run(t) == 1
    assert needle in capsys.readouterr().out


def test_json_empty_findings_and_fixed_are_valid(capsys):
    t = validate.parse_transcript(
        "```REVIEW-FINDINGS\n[]\n```\n```REVIEW-FIXED\n[]\n```\n",
        skill="pr-review", fragment=True,
    )
    assert validate.run(t) == 0, capsys.readouterr().out


def test_json_structural_proof_and_fixed_duplicates_across_blocks(capsys):
    text = full_transcript().replace('"severity": "MEDIUM"', '"severity": "CRITICAL"')
    text = text.replace('"proof": "n/a"', '"proof": ""')
    text += '```REVIEW-FIXED\n[{"id": "F-001", "verification": "rerun"}]\n```\n'
    t = validate.parse_transcript(text, skill="pr-review")
    assert validate.run(t) == 1
    output = capsys.readouterr().out
    assert "without `proof:`" in output
    assert "listed twice" in output
