"""tests/parked.py: which commented-out test bodies it can bring back, and which it leaves alone."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
import parked  # noqa: E402


def test_a_contiguous_comment_run_holding_a_test_def_is_unparked() -> None:
    text = "import os\n\n# def test_a():\n#     assert os.sep\n"
    body, why = parked.unparked_text(text)
    assert why == ""
    assert body is not None
    assert "def test_a():" in body and "# def" not in body
    assert parked.test_defs(body) == 1


def test_a_block_that_stops_parsing_is_left_parked_with_the_syntax_error() -> None:
    text = "# def test_a():\n#     x = 1__0\n"
    body, why = parked.unparked_text(text)
    assert body is None
    assert why.startswith("line ")
    assert "invalid decimal" in why


def test_comments_outside_a_parked_run_and_trailing_comments_survive() -> None:
    text = "X = 1  # keep\n\n# def test_a():\n#     assert True\n\n# prose remains\nY = 2\n"
    body, why = parked.unparked_text(text)
    assert why == ""
    assert body is not None
    assert "X = 1  # keep" in body
    assert "# prose remains" in body
