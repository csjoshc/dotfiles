"""edit.read on real files under tmp_path: what it answers for each kind of file and path. Pure."""

import errno
import os

import pytest
from avlib import edit
from edit_support import (
    BOM,
    CHANGED,
    GONE,
    LINK,
    OLD,
    READ_ONLY,
    Turning,
    as_it_is,
    count_of_lines,
    doc,
    gone,
    in_a_directory_that_cannot_be_searched,
    in_a_directory_without_write_permission,
    not_written,
    now_a_directory,
    now_a_link_to_a_file_of_other_text,
    ok,
    reads,
    rev,
    the_file_again,
    under_a_directory_now_a_link_to_another,
    under_a_directory_now_a_link_to_one_whose_file_cannot_be_read,
    under_what_is_now_a_file,
    without_read_permission,
    without_write_permission,
)
from edit_support import (
    a_run_of_its_own as a_run_of_its_own,
)
from edit_support import (
    folder as folder,
)

pytestmark = pytest.mark.pure


# What read answers.


def test_the_revision_is_the_sha_256_of_the_bytes_and_one_changed_byte_gives_another(folder):
    path = doc(folder, b"abc")
    assert edit.read(path)["rev"] == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    path.write_bytes(b"abd")
    assert edit.read(path)["rev"] == "a52d159f262b2c6ddb724a61840befc36eb30c88877a4030b65cbe86298449c9"


def test_a_save_returns_the_revision_the_next_edit_can_use(folder):
    path = doc(folder, BOM + b"one\r\ntwo\r\n")
    drawn = edit.read(path)
    saved = edit.put_block(path, "1", "one", "first", drawn["rev"])
    assert saved["ok"]
    assert edit.read(path) == {
        "text": "first\ntwo\n", "rev": saved["rev"], "editable": True, "why": "",
    }

    assert edit.put_block(path, "2", "two", "", drawn["rev"]) == CHANGED
    removed = edit.put_block(path, "2", "two", "", saved["rev"])
    assert removed["ok"]
    assert edit.read(path)["rev"] == removed["rev"]
    assert path.read_bytes() == BOM + b"first\r\n"


@pytest.mark.parametrize(
    ("data", "text", "count"),
    [
        pytest.param(b"", "", 0, id="no bytes"),
        pytest.param(b"one", "one", 1, id="one line"),
        pytest.param(b"one\n", "one\n", 1, id="one line and a final newline"),
    ],
)
def test_an_empty_file_and_a_file_of_one_line_read_with_their_text_and_count_of_lines(folder, data, text, count):
    answer = edit.read(doc(folder, data))
    assert answer == {"text": text, "rev": rev(data), "editable": True, "why": ""}
    assert count_of_lines(answer["text"]) == count


ACCENTS = "h\u00e9llo, \u4e16\u754c\n"
INSIDE = "a\u2028b\x0cc\n"  # U+2028 and a form feed end no line
NOT_THERE = {"text": None, "rev": "", "editable": False, "why": "gone from disk"}


@pytest.mark.parametrize(
    ("data", "become", "answer"),
    [
        pytest.param(ACCENTS.encode(), as_it_is, reads(ACCENTS.encode(), ACCENTS), id="valid UTF-8"),
        pytest.param(b"a\xffb\n", as_it_is, reads(b"a\xffb\n", None, "not UTF-8"), id="a lone 0xFF byte"),
        pytest.param(b"caf\xc3", as_it_is, reads(b"caf\xc3", None, "not UTF-8"), id="a character cut short at the end"),
        pytest.param(
            b"a\n",
            without_write_permission,
            reads(b"a\n", "a\n", "read-only on disk"),
            id="a file without write permission",
        ),
        pytest.param(
            b"a\n",
            in_a_directory_without_write_permission,
            reads(b"a\n", "a\n", "read-only on disk"),
            id="a directory without write permission",
        ),
        pytest.param(b"a\nb\n", as_it_is, reads(b"a\nb\n", "a\nb\n"), id="LF"),
        pytest.param(b"a\r\nb\r\n", as_it_is, reads(b"a\r\nb\r\n", "a\nb\n"), id="CRLF"),
        pytest.param(b"a\nb\r\nc", as_it_is, reads(b"a\nb\r\nc", "a\nb\nc"), id="LF and CRLF mixed"),
        pytest.param(b"a\rb\n", as_it_is, reads(b"a\rb\n", "a\nb\n"), id="a lone CR"),
        pytest.param(BOM + b"a\n", as_it_is, reads(BOM + b"a\n", "a\n"), id="a byte-order mark"),
        pytest.param(b" \n\t\n", as_it_is, reads(b" \n\t\n", " \n\t\n"), id="white space alone"),
        pytest.param(INSIDE.encode(), as_it_is, reads(INSIDE.encode(), INSIDE), id="U+2028 and a form feed"),
        pytest.param(
            b"\xff\n",
            without_write_permission,
            reads(b"\xff\n", None, "not UTF-8"),
            id="not UTF-8 wins over a file without write permission",
        ),
        pytest.param(
            b"\xff\n",
            in_a_directory_without_write_permission,
            reads(b"\xff\n", None, "not UTF-8"),
            id="not UTF-8 wins over a directory without write permission",
        ),
        pytest.param(b"a\n", gone, NOT_THERE, id="a path that is gone"),
        pytest.param(b"a\n", under_what_is_now_a_file, NOT_THERE, id="a path whose directory is now a file"),
        pytest.param(
            b"a\n",
            under_a_directory_now_a_link_to_one_whose_file_cannot_be_read,
            {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"},
            id="the check of the path comes before the file is opened",
        ),
    ],
)
def test_a_file_is_classed_as_its_row_of_the_table_says(folder, data, become, answer):
    path = doc(folder, data)
    become(path)
    assert edit.read(path) == answer


NOT_A_FILE = {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"}
UNREAD = {"text": None, "rev": "", "editable": False, "why": "read-only on disk"}


@pytest.mark.parametrize(
    ("become", "then"),
    [
        pytest.param(gone, NOT_THERE, id="gone"),
        pytest.param(now_a_directory, NOT_A_FILE, id="a directory"),
    ],
)
def test_a_path_that_changes_at_any_moment_of_a_read_is_answered_and_not_raised_for(folder, become, then):
    whole = Turning(doc(folder, b"one\n"))
    assert edit.read(whole) == reads(b"one\n", "one\n")
    answers = []
    for moment in range(1, whole.uses + 1):
        (folder / f"moment-{moment}").mkdir()
        answers.append(edit.read(Turning(doc(folder / f"moment-{moment}", b"one\n"), moment, become)))
    # What the path became, or the bytes when they were read whole before it changed.
    assert [answer for answer in answers if answer not in (then, reads(b"one\n", "one\n"))] == []
    assert then in answers


@pytest.mark.parametrize(
    ("become", "then"),
    [
        pytest.param(now_a_link_to_a_file_of_other_text, None, id="a link to another file"),
        pytest.param(
            under_a_directory_now_a_link_to_another, None, id="under a directory that is now a link to another"
        ),
        pytest.param(
            now_a_link_to_a_file_of_other_text, the_file_again, id="a link to another file for one moment alone"
        ),
    ],
)
def test_a_link_put_at_the_path_during_a_read_is_not_read_through(folder, become, then):
    whole = Turning(doc(folder, b"one\n"))
    assert edit.read(whole) == reads(b"one\n", "one\n")
    reads_end = whole.uses
    assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
    read, saved = [], []
    for moment in range(1, reads_end + 1):
        (folder / f"read-{moment}").mkdir()
        read.append(edit.read(Turning(doc(folder / f"read-{moment}", b"one\n"), moment, become, then)))
    for moment in range(1, whole.uses - reads_end + 1):
        (folder / f"save-{moment}").mkdir()
        turning = Turning(doc(folder / f"save-{moment}", b"one\n"), moment, become, then)
        saved.append(edit.put_block(turning, "1", "one", "1", rev(b"one\n")))
    # Never the text of the other file, and never a save judged against it. The last moments of a save are
    # after its check: there the rename replaces the link, or finds its temporary file in no such directory.
    assert [answer for answer in read if answer not in (NOT_A_FILE, reads(b"one\n", "one\n"))] == []
    late = (ok("1", b"1\n"), not_written("plan.md", errno.ENOENT))
    assert [answer for answer in saved if answer != LINK and answer not in late] == []
    assert LINK in saved and NOT_A_FILE in read
    others = [*folder.glob("*/other.md"), *folder.glob("*-other/plan.md")]
    assert {(other.read_bytes(), other.stat().st_mtime) for other in others} == {(b"another file\n", OLD)}


@pytest.mark.parametrize(
    "become",
    [
        pytest.param(without_read_permission, id="a file without read permission"),
        pytest.param(in_a_directory_that_cannot_be_searched, id="a directory that cannot be searched"),
    ],
)
def test_a_file_that_cannot_be_read_is_answered_and_not_raised_for(folder, become):
    path = doc(folder, b"one\n")
    become(path)
    assert edit.read(path) == UNREAD
    assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == READ_ONLY
    folder.chmod(0o755)
    path.chmod(0o644)
    assert (path.read_bytes(), path.stat().st_mtime, os.listdir(folder)) == (b"one\n", OLD, ["plan.md"])


def test_a_file_that_goes_after_it_was_read_is_told_as_gone(folder):
    whole = Turning(doc(folder, b"one\n"))
    assert edit.read(whole) == reads(b"one\n", "one\n")
    reads_end = whole.uses
    assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
    read, saved = [], []
    for moment in range(1, reads_end + 1):
        (folder / f"read-{moment}").mkdir()
        read.append(edit.read(Turning(doc(folder / f"read-{moment}", b"one\n"), moment, gone)))
    for moment in range(1, whole.uses - reads_end + 1):
        (folder / f"save-{moment}").mkdir()
        turning = Turning(doc(folder / f"save-{moment}", b"one\n"), moment, gone)
        saved.append(edit.put_block(turning, "1", "one", "1", rev(b"one\n")))
    # Gone at every moment of a read. A save says so too, until its check has passed: then its rename makes
    # the file again.
    assert read == [NOT_THERE] * reads_end
    assert [answer for answer in saved if answer not in (GONE, ok("1", b"1\n"))] == []
    assert GONE in saved
