# Tests for validate.py's on-disk proof verification (proof_targets_exist).
# Transcripts are built from a literal template; repo root transcripts untouched.
from __future__ import annotations

import json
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




















def fixed_errors(fixed: str, status: str = "VALIDATED"):
    text = TRANSCRIPT.format(severity="MEDIUM", proof='"n/a"').replace("VALIDATED", status)
    t = validate.parse_transcript(text + "\n```REVIEW-FIXED\n" + fixed + "\n```\n", skill="pr-review")
    return validate.fixed_findings_resolve(t)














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












RED_TABLE = """
#### Red evidence, per AC

| AC | Red shown | Enough to believe the test can fail? |
|---|---|---|
| AC-1 | `red-1.log:18`: the app's bytes where av's were expected | Yes |
| AC-2 | exited 1 on Base's file, exited 0 at the commit | Yes, seen both ways |
"""










