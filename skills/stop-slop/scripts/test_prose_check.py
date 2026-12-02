import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import prose_check  # noqa: E402

pytestmark = pytest.mark.pure

LONG = "The export job reads every invoice from the ledger table and then writes one row for each invoice into the nightly file."


def codes(text: str, mode: str = "default") -> list[str]:
    return [finding.code for finding in prose_check.check(text, mode)]


def test_default_mode_flags_strong_tells_and_ignores_sentence_length():
    text = f"Here's the thing: we leverage a queue \N{EM DASH} and it really works.\n\n{LONG}\n"
    assert codes(text) == ["em-dash", "stock-phrase", "watch-word", "filler"]




























def words(count: int) -> str:
    return "Alpha " + " ".join(["beta"] * (count - 1)) + "."




















