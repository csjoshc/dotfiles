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
        'Cut "let that sink in" and the word "really" when they add nothing.', "Run `we really leverage this` here."])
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
    "When the job ran it wrote a row.",  # the head follows a subordinator
    "Now the worker drops it again.",  # a second head word in -s is a verb
    "The first time you run it, it asks for a key.",  # a time noun is no antecedent
    "Give the user the file path today.",  # no verb follows the second noun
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
    assert codes("The job has stopped.", "ste") == ["tense?"]
    assert codes("The job is running.", "ste") == ["tense?"]
    assert codes("The cause is nothing new, and you have read access.", "ste") == []
    assert codes("The key is read once.", "ste") == ["passive?"]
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


def words(count: int) -> str:
    return "Alpha " + " ".join(["beta"] * (count - 1)) + "."


def test_the_caps_are_exactly_20_and_25_words():
    assert codes(words(20), "easy") == [] and codes(words(21), "easy") == ["long-sentence"]
    assert codes(f"1. {words(20)}", "ste") == [] and codes(f"1. {words(21)}", "ste") == ["long-sentence"]
    assert codes(words(25), "ste") == [] and codes(words(26), "ste") == ["long-sentence"]


def test_a_longer_fence_is_not_closed_by_a_shorter_one_inside_it():
    text = "\n".join(["````markdown", "```python", "we really leverage this", "```", "we truly do", "````", "We really tried."])
    assert [(f.line, f.code) for f in prose_check.check(text)] == [(7, "filler")]


def test_quoted_text_is_skipped_for_em_dashes_and_across_a_line_break():
    assert codes('He said "wait \N{EM DASH} what" and left.') == []
    assert codes('The log says "it really\nworks" each time.') == []


def test_a_phrase_matches_with_a_typographic_apostrophe_or_a_line_break_inside_it():
    assert codes("Here\N{RIGHT SINGLE QUOTATION MARK}s the thing about queues.") == ["stock-phrase"]
    assert codes("Now let that\nsink in for a moment.") == ["stock-phrase"]
    assert codes("Don\N{RIGHT SINGLE QUOTATION MARK}t stop the job.", "ste") == ["contraction"]


def test_a_url_etc_or_a_closing_quote_does_not_hide_the_end_of_a_sentence():
    tail = "Then restart the worker and wait until the rollout status command is complete for every pod."
    for head in ("Read the release notes at https://example.com/notes.", "Stop the workers, the queue, the cache etc.",
                 "The page says \N{LEFT DOUBLE QUOTATION MARK}stop the workers first.\N{RIGHT DOUBLE QUOTATION MARK}"):
        assert codes(f"{head} {tail}", "easy") == [], head


def test_a_sentence_level_finding_reports_the_line_of_its_match():
    findings = prose_check.check("The export reads each row and\nthen opens the file you edited.\n", "easy")
    assert [(f.line, f.code) for f in findings] == [(2, "no-relativizer?")]


def test_cli_names_an_unreadable_path_on_stderr_exits_2_and_still_checks_the_rest(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    draft = tmp_path / "draft.md"
    draft.write_text("We really tried.\n")
    assert prose_check.main([str(tmp_path / "missing.md"), str(draft)]) == 2
    captured = capsys.readouterr()
    assert "cannot read" in captured.err and "missing.md" in captured.err
    assert f"{draft}:1: filler" in captured.out
    assert prose_check.main([str(tmp_path / "missing.md")]) == 2
    assert "clean" not in capsys.readouterr().out
    utf16 = tmp_path / "utf16.md"
    utf16.write_bytes("We really tried.\n".encode("utf-16"))
    assert prose_check.main([str(utf16)]) == 2
    assert "not UTF-8 text" in capsys.readouterr().err


def test_a_byte_order_mark_does_not_hide_the_frontmatter(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    draft = tmp_path / "draft.md"
    draft.write_bytes(b"\xef\xbb\xbf---\ndescription: really robust\n---\nPlain text here.\n")
    assert prose_check.main([str(draft)]) == 0
    assert capsys.readouterr().out == "prose-check: clean (default)\n"


def test_only_a_newline_starts_a_new_line_number():
    findings = prose_check.check("First part.\x0cWe really tried.\nWe truly did.\n")
    assert [(f.line, f.code) for f in findings] == [(1, "filler"), (2, "filler")]


def test_a_tilde_fence_is_not_closed_by_a_backtick_line():
    text = "\n".join(["~~~", "```", "we really leverage this", "~~~", "We really tried."])
    assert [(f.line, f.code) for f in prose_check.check(text)] == [(5, "filler")]
