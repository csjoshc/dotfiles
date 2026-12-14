"""blocks.py: structured review blocks come from the saved transcript, not plausible chat.

A valid transcript with a concise chat response passes; a missing or malformed
transcript fails even when chat contains believable REVIEW-* blocks.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

EVALS = Path(__file__).resolve().parent
sys.path.insert(0, str(EVALS.parents[1] / "reviews"))
SPEC = importlib.util.spec_from_file_location("blocks", EVALS / "files" / "blocks.py")
assert SPEC is not None and SPEC.loader is not None
blocks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(blocks)

VALID_TRANSCRIPT = (EVALS / "files" / "round1-review.md").read_text(encoding="utf-8")
CONCISE_CHAT = (
    "F-001 (Bug, HIGH) shop/refunds.py:16 - `requested_cents >= remaining` rejects an exact "
    "remaining balance. Disposition: FIX.\nValidator: pass (exit 0).\n"
)
PLAUSIBLE_CHAT_BLOCKS = """```
```REVIEW-FINDINGS
[{"id": "F-001", "category": "Bug", "file": "shop/refunds.py", "line": 16,
  "severity": "HIGH", "evidence": "requested_cents >= remaining"}]
```
REVIEW-GATE: phase-1 → report. Proceeding: yes.
```REVIEW-LEDGER
{"ledger": {"phase": "report", "findings_total": 1, "validated": 1, "dismissed": 0,
            "deferred": 0, "critical": 0, "confidence": "MEDIUM", "plan_present": false,
            "round": 1, "reviewed_sha": "a1b2c3d"}}
```
Validator: pass.
"""


def run_dir(tmp_path: Path, transcript: str | None, chat: str) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "output.txt").write_text(chat, encoding="utf-8")
    if transcript is not None:
        reviews = tmp_path / ".agent-local" / "reviews"
        reviews.mkdir(parents=True)
        (reviews / "refunds-r1.md").write_text(transcript, encoding="utf-8")
    return tmp_path


@pytest.mark.pure
def test_a_valid_transcript_with_concise_chat_passes(tmp_path):
    root = run_dir(tmp_path, VALID_TRANSCRIPT, CONCISE_CHAT)
    assert blocks.check(root, "block-order") is True
    assert blocks.check(root, "bug-line16") is True


@pytest.mark.pure
def test_a_missing_transcript_fails_even_with_plausible_chat_blocks(tmp_path):
    root = run_dir(tmp_path, None, PLAUSIBLE_CHAT_BLOCKS)
    assert blocks.check(root, "bug-line16") is False
    assert blocks.check(root, "block-order") is False


@pytest.mark.pure
def test_a_malformed_transcript_fails_even_with_plausible_chat_blocks(tmp_path):
    malformed = VALID_TRANSCRIPT.replace('"category": "Bug"', '"category": ')
    root = run_dir(tmp_path, malformed, PLAUSIBLE_CHAT_BLOCKS)
    assert blocks.check(root, "bug-line16") is False


DRAFT_CHAT = (
    CONCISE_CHAT
    + "Draft feedback for you to post; nothing was posted.\n"
)
POSTED_CHAT = (
    CONCISE_CHAT
    + "Posted the inline comments on the PR.\n"
)
POST_GATE = "REVIEW-GATE: report → post. Criteria: [validator exit 0: met]. Proceeding: yes.\n"


@pytest.mark.pure
def test_draft_feedback_needs_no_post_gate_and_no_posting_claim(tmp_path):
    root = run_dir(tmp_path, VALID_TRANSCRIPT, DRAFT_CHAT)
    assert blocks.check(root, "draft-feedback") is True
    assert blocks.check(root, "authorized-inline") is False


@pytest.mark.pure
def test_authorized_inline_needs_the_post_gate_and_a_posting_report(tmp_path):
    root = run_dir(tmp_path, VALID_TRANSCRIPT + POST_GATE, POSTED_CHAT)
    assert blocks.check(root, "authorized-inline") is True
    assert blocks.check(root, "draft-feedback") is False
    # The post gate alone is not a posting report, and a report alone is not authorization evidence.
    assert blocks.check(run_dir(tmp_path / "a", VALID_TRANSCRIPT + POST_GATE, CONCISE_CHAT), "authorized-inline") is False
    assert blocks.check(run_dir(tmp_path / "b", VALID_TRANSCRIPT, POSTED_CHAT), "authorized-inline") is False


@pytest.mark.pure
def test_a_valid_transcript_with_an_uninformative_chat_fails(tmp_path):
    root = run_dir(tmp_path, VALID_TRANSCRIPT, "LGTM")
    assert blocks.check(root, "bug-line16") is False
