# Tests for validate.py's on-disk proof verification (proof_targets_exist).
# Transcripts are built from a literal template; repo root transcripts untouched.
from __future__ import annotations

import json
import re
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
  "blocking": "no",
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


@pytest.mark.parametrize("category,severity,proof,needle", [
    ("Layer", "HIGH", "", "Layer+HIGH+VALIDATED"),
    ("Bug", "CRITICAL", "missing/file.py", "missing/file.py"),
])
def test_run_applies_the_proof_rules(category, severity, proof, needle, tmp_path, capsys):
    text = (full_transcript().replace('"category": "Bug"', f'"category": "{category}"')
            .replace('"severity": "MEDIUM"', f'"severity": "{severity}"')
            .replace('"proof": "n/a"', f'"proof": "{proof}"'))
    assert validate.run(validate.parse_transcript(text, skill="pr-review", repo=tmp_path)) == 1
    assert needle in capsys.readouterr().out


def test_layer_medium_needs_no_proof(capsys):
    text = full_transcript().replace('"category": "Bug"', '"category": "Layer"').replace('"proof": "n/a"', '"proof": ""')
    assert validate.run(validate.parse_transcript(text, skill="pr-review")) == 0, capsys.readouterr().out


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
            "confidence": "MEDIUM", "plan_present": false,
            "round": 1, "reviewed_sha": "4d06a86"}}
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


def test_a_phase_0_row_with_a_cell_missing_fails_instead_of_disappearing(capsys):
    text = full_transcript().replace("| ruff | F401 | x.py | 1 | HIGH | RESOLVED |", "| ruff | F401 | x.py | 1 | HIGH OPEN |")
    assert validate.run(validate.parse_transcript(text, skill="cleanup")) == 1
    assert "REVIEW-PHASE-0 block 1: row has 5 cells" in capsys.readouterr().out


@pytest.mark.parametrize("name,body", [
    ("REVIEW-FINDINGS", '[{"id": "F-001"}'),
    ("REVIEW-LEDGER", '{"ledger":'),
    ("REVIEW-FIXED", '[{"id": "F-001",}]'),
])
def test_cli_rejects_malformed_json(name, body, tmp_path, monkeypatch, capsys):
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


@pytest.mark.parametrize("before,after,needle", [
    ('"round": 1', '"round": 4', "REVIEW-LEDGER.round=4"),
    ('"round": 1', '"round": 0', "REVIEW-LEDGER.round=0"),
    ('"round": 1', '"round": true', "REVIEW-LEDGER.round=True"),
    ('"round": 1, ', "", "REVIEW-LEDGER.round=None"),
    ('"reviewed_sha": "4d06a86"', '"reviewed_sha": "HEAD"', "reviewed_sha='HEAD'"),
    (', "reviewed_sha": "4d06a86"', "", "reviewed_sha=None"),
])
def test_pr_review_ledger_caps_rounds_and_records_the_reviewed_head(before, after, needle, capsys):
    t = validate.parse_transcript(full_transcript().replace(before, after), skill="pr-review")
    assert validate.run(t) == 1
    assert needle in capsys.readouterr().out


def test_round_three_is_the_last_allowed_round(capsys):
    t = validate.parse_transcript(full_transcript().replace('"round": 1', '"round": 3'), skill="pr-review")
    assert validate.run(t) == 0, capsys.readouterr().out


def test_cleanup_ledger_needs_no_round(capsys):
    text = full_transcript().replace('"round": 1, "reviewed_sha": "4d06a86"', '"x": 0')
    assert validate.run(validate.parse_transcript(text, skill="cleanup")) == 0, capsys.readouterr().out


@pytest.mark.parametrize("instances,ok", [
    ('["x.py:1", "y.py:9-12"]', True),
    ("[]", False),
    ('"x.py:1"', False),
    ('["x.py:1", 3]', False),
    ('["x.py"]', False),
])
def test_instances_list_every_place_the_class_occurs(instances, ok):
    text = TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"').replace(
        '"suggested_fix"', f'"instances": {instances},\n  "suggested_fix"')
    errors = validate.findings_shape(validate.parse_transcript(text, skill="pr-review"))
    assert (errors == []) is ok, errors


@pytest.mark.parametrize("skill,status,blocking,ok", [
    ("pr-review", "VALIDATED", '"blocking": "no",', True),
    ("pr-review", "VALIDATED", "", False),
    ("pr-review", "VALIDATED", '"blocking": true,', False),
    ("pr-review", "DISMISSED", "", True),
    ("cleanup", "VALIDATED", "", True),
])
def test_validated_pr_review_findings_say_whether_they_block(skill, status, blocking, ok):
    text = TRANSCRIPT.format(severity="HIGH", proof='"n/a"').replace(
        '"blocking": "no",', blocking).replace('"status": "VALIDATED"', f'"status": "{status}"')
    errors = validate.validated_findings_set_blocking(validate.parse_transcript(text, skill=skill))
    assert (errors == []) is ok, errors


def test_disposition_is_fix_escalate_or_defer():
    text = TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"').replace(
        '"suggested_fix"', '"disposition": "COMMENT",\n  "suggested_fix"')
    errors = validate.findings_shape(validate.parse_transcript(text, skill="pr-review"))
    assert any("disposition 'COMMENT'" in e for e in errors), errors


@pytest.mark.parametrize("prior_ledger,round_,sha,needle", [
    ('"round": 1, "reviewed_sha": "1111111"', 2, "2222222", None),
    ('"round": 1, "reviewed_sha": "1111111"', 3, "2222222", "previous round was 1"),
    ('"round": 2, "reviewed_sha": "1111111"', 2, "2222222", "previous round was 2"),
    ('"round": 1, "reviewed_sha": "1111111"', 2, "1111111abc", "already reviewed"),
])
def test_prior_round_must_be_the_one_before(prior_ledger, round_, sha, needle, tmp_path, monkeypatch, capsys):
    prior = tmp_path / "r1.md"
    prior.write_text(full_transcript().replace('"round": 1, "reviewed_sha": "4d06a86"', prior_ledger))
    current = tmp_path / "r2.md"
    current.write_text(full_transcript().replace('"round": 1, "reviewed_sha": "4d06a86"',
                                                 f'"round": {round_}, "reviewed_sha": "{sha}"'))
    monkeypatch.setattr(sys, "argv", ["validate.py", "--transcript", str(current),
                                      "--skill", "pr-review", "--prior", str(prior)])
    assert validate.main() == (0 if needle is None else 1)
    if needle:
        assert needle in capsys.readouterr().out


def test_prior_without_a_ledger_fails(tmp_path, monkeypatch, capsys):
    prior = tmp_path / "r1.md"
    prior.write_text("```REVIEW-FINDINGS\n[]\n```\n")
    current = tmp_path / "r2.md"
    current.write_text(full_transcript().replace('"round": 1', '"round": 2'))
    monkeypatch.setattr(sys, "argv", ["validate.py", "--transcript", str(current),
                                      "--skill", "pr-review", "--prior", str(prior)])
    assert validate.main() == 1
    assert "no REVIEW-LEDGER" in capsys.readouterr().out


@pytest.mark.parametrize("disposition", ["FIX", "ESCALATE", "DEFER"])
def test_each_documented_disposition_passes(disposition):
    text = TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"').replace(
        '"suggested_fix"', f'"disposition": "{disposition}",\n  "suggested_fix"')
    assert validate.findings_shape(validate.parse_transcript(text, skill="pr-review")) == []


@pytest.mark.parametrize("prior_ledger", ['"x": 0', '"round": "1", "reviewed_sha": "1111111"',
                                          '"round": 1, "reviewed_sha": "HEAD"'])
def test_prior_ledger_without_a_valid_round_fails(prior_ledger, tmp_path, monkeypatch, capsys):
    prior = tmp_path / "r1.md"
    prior.write_text(full_transcript().replace('"round": 1, "reviewed_sha": "4d06a86"', prior_ledger))
    current = tmp_path / "r2.md"
    current.write_text(full_transcript().replace('"round": 1', '"round": 2'))
    monkeypatch.setattr(sys, "argv", ["validate.py", "--transcript", str(current),
                                      "--skill", "pr-review", "--prior", str(prior)])
    assert validate.main() == 1
    assert "no valid round/reviewed_sha" in capsys.readouterr().out


def test_unreadable_prior_is_a_clean_error(tmp_path, monkeypatch, capsys):
    current = tmp_path / "r2.md"
    current.write_text(full_transcript().replace('"round": 1', '"round": 2'))
    monkeypatch.setattr(sys, "argv", ["validate.py", "--transcript", str(current),
                                      "--skill", "pr-review", "--prior", str(tmp_path / "missing.md")])
    assert validate.main() == 1
    output = capsys.readouterr().out
    assert "cannot read" in output and "Traceback" not in output


REVIEW = """# Evidence Review - A

## Audit checklist

### 2. Per-AC verification
| AC | Verdict | Evidence (quote from disk) |
|---|---|---|
| AC-1 | PASS | log opens state=abc123, .exit 0 |
| AC-2 | PASS-via-skip | no docker; skip protocol quoted |

---

# VERDICT A: VERIFIED
"""


def review_problems(text: str) -> list[str]:
    return validate.evidence_review_problems(text)


def test_complete_evidence_review_passes_and_names_its_verdicts():
    assert review_problems(REVIEW) == []
    assert validate.evidence_verdicts(REVIEW) == {"A": "VERIFIED"}


@pytest.mark.parametrize(("old", "new", "expect"), [
    ("# VERDICT A: VERIFIED\n", "", "no `# VERDICT"),
    ("# Evidence Review - A", "# Evidence Review - B", "no `# Evidence Review"),
    ("log opens state=abc123, .exit 0", "  ", "empty Evidence"),
    ("log opens state=abc123, .exit 0", "it passed", "quote a `state=` or exit"),
    ("| PASS |", "| MAYBE |", "AC verdict"),
    ("| AC-1 | PASS | log opens state=abc123, .exit 0 |\n| AC-2 | PASS-via-skip | no docker; skip protocol quoted |\n", "", "no per-AC rows"),
    ("| PASS-via-skip |", "| FAIL |", "VERIFIED with"),
])
def test_malformed_evidence_review_is_refused(old, new, expect):
    problems = review_problems(REVIEW.replace(old, new))
    assert any(expect in problem for problem in problems), problems


@pytest.mark.parametrize("quote", ["exit status 0", "exit code 0", "exited with status 0", "exit 0", "`.exit` 0"])
def test_a_pass_row_may_quote_an_exit_status_in_the_words_the_brief_uses(quote):
    # The review brief asks for "the log's `state=` line or an exit status"; a reviewer wrote those words.
    review = REVIEW.replace("log opens state=abc123, .exit 0", f"my re-run of the check gave {quote} and printed nothing")
    assert review_problems(review) == []


def test_a_pass_row_that_names_no_exit_status_is_still_refused():
    review = REVIEW.replace("log opens state=abc123, .exit 0", "the command returned 0 lines and the exit door was open")
    assert any("quote a `state=` or exit" in problem for problem in review_problems(review))


def test_a_heading_with_a_colon_names_its_ticket():
    # A reviewer told never to write an em dash put a colon where the contract's example had one.
    assert review_problems(REVIEW.replace("# Evidence Review - A", "# Evidence Review: A")) == []


RED_TABLE = """
#### Red evidence, per AC

| AC | Red shown | Enough to believe the test can fail? |
|---|---|---|
| AC-1 | `red-1.log:18`: the app's bytes where av's were expected | Yes |
| AC-2 | exited 1 on Base's file, exited 0 at the commit | Yes, seen both ways |
"""


def test_only_the_per_ac_table_holds_verdicts():
    # A second table keyed by AC, about something else, was read as verdict rows and refused.
    review = REVIEW.replace("\n---\n", RED_TABLE + "\n---\n")
    assert RED_TABLE in review
    assert review_problems(review) == []


def test_a_review_whose_only_table_names_its_column_another_way_is_still_read():
    # Reading only "Verdict" tables must not turn a differently headed review into "no per-AC rows",
    # nor let a failed row hide behind the header.
    renamed = REVIEW.replace("| AC | Verdict | Evidence (quote from disk) |", "| AC | Status | Evidence |")
    assert renamed != REVIEW and review_problems(renamed) == []
    assert any("VERIFIED with" in problem for problem in review_problems(renamed.replace("| PASS-via-skip |", "| FAIL |")))


def test_a_failed_row_in_the_per_ac_table_still_refuses_a_verified_review_with_a_second_table():
    review = REVIEW.replace("\n---\n", RED_TABLE + "\n---\n").replace("| PASS-via-skip |", "| FAIL |")
    assert any("VERIFIED with" in problem for problem in review_problems(review))


def test_review_written_from_the_contract_example_passes_and_needs_its_quote():
    # The reviewer's contract and the recorder must agree: a review that follows the Output contract's
    # own example is accepted, and the contract states the quote rule that record enforces.
    contract = (Path(__file__).resolve().parents[1] / "shared/EVIDENCE_REVIEWER.md").read_text()
    section = contract.split("## Output contract\n", 1)[1].split("\n## When to invoke", 1)[0]
    example = re.search(r"```markdown\n(.*?)\n```", section, re.S)
    assert example
    review = example[1].replace("<ticket-id>", "A").replace(
        "# VERDICT <id>: VERIFIED | DRIFT-DETECTED | EVIDENCE-INSUFFICIENT", "# VERDICT A: VERIFIED")
    assert review_problems(review) == []
    assert "`state=` line" in section and "exit status" in section and "refuses" in section
    assert "\N{EM DASH}" not in example[1], "the global rules ban the em dash, so a reviewer cannot copy this example"
    row = next(line for line in review.splitlines() if line.startswith("| AC-1 | PASS |"))
    unquoted = review.replace(row, "| AC-1 | PASS | the suite ran and every test passed |")
    assert any("quote a `state=` or exit" in problem for problem in review_problems(unquoted))


def test_evidence_review_skill_is_selectable(tmp_path, monkeypatch, capsys):
    path = tmp_path / "review.md"
    path.write_text(REVIEW)
    monkeypatch.setattr(sys, "argv", ["validate.py", "--transcript", str(path), "--skill", "evidence-review"])
    assert validate.main() == 0
    path.write_text(REVIEW.replace("# VERDICT A: VERIFIED\n", ""))
    assert validate.main() == 1
    assert "no `# VERDICT" in capsys.readouterr().out
