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


def test_a_negative_run_up_is_a_formula():
    assert codes("The answer isn't more tests. It's better tests.") == ["formula"]
    assert codes("This is not just a tool, but a habit.") == ["formula"]


def test_code_tables_headings_frontmatter_and_quoted_text_are_skipped():
    text = "\n".join([
        "---", "description: really robust", "---", "# A really robust heading", "",
        "```", "leverage = really", "```", "", "| really | robust |", "|---|---|", "",
        'Cut "let that sink in" and the word "really" when they add nothing.', "Call `leverage_really()` here."])
    assert codes(text, "easy") == []


def test_easy_caps_a_sentence_at_20_words_and_reports_the_line_it_starts_on():
    findings = prose_check.check(f"Short first line.\n{LONG}\nShort last line.\n", "easy")
    assert [(f.line, f.code) for f in findings] == [(2, "long-sentence")]
    assert "22 words (cap 20)" in findings[0].message


def test_quoted_words_count_toward_sentence_length_but_are_not_checked_as_prose():
    quoted = 'The log line says "the cache swallows the error the retry wrapper never sees" each time the nightly export job starts again.'
    assert codes(quoted, "easy") == ["long-sentence"]


@pytest.mark.parametrize("sentence", [
    "Open the file you edited.",
    "The bug the test caught was real.",
    "The parser fails on the header the upload path adds.",
    "That would reopen the window the cache exists to close.",
])
def test_easy_flags_a_clause_that_drops_its_relativizer(sentence: str):
    assert codes(sentence, "easy") == ["no-relativizer?"]


@pytest.mark.parametrize("sentence", [
    "Open the file that you edited.",
    "When the job ran it wrote a row.",
    "The worker treats it as a duplicate.",
    "Every night we run the export.",
    "This is a private network that you control.",
    "Nothing in the network is public unless you expose it.",
])
def test_easy_leaves_a_plain_clause_alone(sentence: str):
    assert codes(sentence, "easy") == []


def test_easy_flags_a_mental_verb_on_a_subject_that_cannot_think():
    assert codes("The function assumes that the list is sorted.", "easy") == ["mental-verb?"]
    assert codes("`is_file()` silently swallows the error.", "easy") == ["mental-verb?"]
    assert codes("The reviewer assumes that the list is sorted.", "easy") == []


def test_ste_caps_a_numbered_step_at_20_words_and_other_sentences_at_25():
    words_22 = LONG
    assert codes(f"1. {words_22}", "ste") == ["long-sentence"]
    assert codes(words_22, "ste") == []
    assert codes(words_22[:-1] + " before the finance team starts work.", "ste") == ["long-sentence"]


def test_ste_flags_the_verb_forms_the_standard_excludes():
    assert codes("Don't stop the job.", "ste") == ["contraction"]
    assert codes("The key is shown once.", "ste") == ["passive?"]
    assert codes("The job has stopped.", "ste") == ["tense"]
    assert codes("The job is running.", "ste") == ["tense"]
    assert codes("Restart the worker after changing the key.", "ste") == ["ing-form?"]
    assert codes("Read the warning in staging.", "ste") == []


def test_ste_caps_a_paragraph_at_six_sentences():
    seven = " ".join(f"Do step {n} now." for n in range(7))
    assert codes(seven, "ste") == ["long-paragraph"]
    assert codes(" ".join(f"Do step {n} now." for n in range(6)), "ste") == []


def test_an_abbreviation_does_not_end_a_sentence():
    assert [s for _, s in prose_check.sentences("Use a store, e.g. Redis. Then restart.")] == [
        "Use a store, e.g. Redis.", "Then restart."]


def test_cli_lists_findings_asks_for_one_rerun_and_then_says_stop(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    draft = tmp_path / "draft.md"
    draft.write_text("Open the file you edited.\n")
    assert prose_check.main(["--mode", "easy", str(draft)]) == 1
    first = capsys.readouterr().out
    assert f"{draft}:1: no-relativizer?" in first and "rerun once with --final" in first
    assert prose_check.main(["--mode", "easy", "--final", str(draft)]) == 1
    assert "stop editing and report these" in capsys.readouterr().out
    draft.write_text("Open the file that you edited.\n")
    assert prose_check.main(["--mode", "easy", str(draft)]) == 0
    assert capsys.readouterr().out == "prose-check: clean (easy)\n"


def test_cli_lists_at_most_20_findings_per_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    draft = tmp_path / "draft.md"
    draft.write_text("We really tried.\n\n" * 25)
    assert prose_check.main([str(draft)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == prose_check.MAX_FINDINGS + 2 and out[-2].endswith("+5 more") and "25 to inspect" in out[-1]
