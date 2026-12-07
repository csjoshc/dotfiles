"""A save that refuses: the bytes and the directory stay as they were. Pure."""

import contextlib
import os
import shutil
import stat

import pytest
from avlib import edit
from edit_support import (
    CHANGED,
    DRAWN_BEFORE,
    EARLIER,
    GONE,
    LINK,
    NOT_UTF8,
    OLD,
    READ_ONLY,
    TWICE,
    as_it_is,
    copy_of,
    doc,
    gone,
    in_a_directory_without_write_permission,
    kept,
    now_a_directory,
    now_a_link_to_a_directory,
    now_a_link_to_another_file,
    now_a_link_to_itself,
    now_a_link_to_nothing,
    ok,
    rev,
    saved_while,
    snapshot,
    under_a_directory_that_is_now_a_link,
    under_a_directory_that_now_links_to_itself,
    under_what_is_now_a_file,
    without_write_permission,
)
from edit_support import (
    a_run_of_its_own as a_run_of_its_own,
)
from edit_support import (
    folder as folder,
)

pytestmark = pytest.mark.pure


# What a save refuses.


def refused(answer, become, lines, was, name, data=TWICE, text="new", drawn=DRAWN_BEFORE):
    return pytest.param(data, become, lines, was, text, drawn, contextlib.nullcontext(), answer, id=name)


def no_span(lines):
    raised = pytest.raises(ValueError)
    return pytest.param(TWICE, as_it_is, lines, "one", "new", rev(TWICE), raised, None, id=f"lines {lines!r}")


@pytest.mark.parametrize(
    ("data", "become", "lines", "was", "text", "drawn", "raised", "answer"),
    [
        refused(CHANGED, as_it_is, "1", "uno", "the old text changed"),
        refused(CHANGED, as_it_is, "3", "two", "the old text stands in two other places and not at its lines"),
        refused(CHANGED, as_it_is, "5", "five", "a line past the end of the file"),
        refused(CHANGED, as_it_is, "4-5", "two\nfive", "a span past the end of the file"),
        refused(CHANGED, as_it_is, "4-5", "two", "a span past the end whose one line holds old text that stands twice"),
        refused(CHANGED, as_it_is, "1" + "0" * 29, "ten", "a line number of 30 digits"),
        refused(CHANGED, as_it_is, "1-2", "", "no old text and a span of two lines"),
        refused(NOT_UTF8, as_it_is, "1", "one", "a file that is not UTF-8", data=b"one\n\xff\n"),
        refused(READ_ONLY, without_write_permission, "1", "one", "a file without write permission"),
        refused(READ_ONLY, in_a_directory_without_write_permission, "1", "one", "a directory without write permission"),
        refused(NOT_UTF8, without_write_permission, "1", "one", "not UTF-8 wins over read-only", data=b"one\n\xff\n"),
        refused(READ_ONLY, without_write_permission, "1", "uno", "a read-only file, though its old text changed"),
        refused(
            READ_ONLY, without_write_permission, "1", "one", "a read-only file, though the text is the old text",
            text="one", drawn=rev(TWICE),
        ),
        refused(
            READ_ONLY, without_write_permission, "1", "uno", "a read-only file, though its lines already hold the text",
            text="one",
        ),
        refused(
            READ_ONLY,
            in_a_directory_without_write_permission,
            "2",
            "",
            "a read-only directory, though no text is added",
            text="",
        ),
        refused(GONE, gone, "1", "one", "a path that is gone"),
        refused(GONE, under_what_is_now_a_file, "1", "one", "a path whose directory is now a file"),
        refused(LINK, now_a_directory, "1", "one", "a path that is now a directory"),
        *map(no_span, ["0", "5-3", "a-b", "-1", "1-", "", "1 ", " 1", "+1", "01", "1-2-3", "1\n", "\u0661", "1.0"]),
    ],
)
def test_a_refused_save_leaves_the_files_bytes_as_they_were(
    tmp_path, folder, data, become, lines, was, text, drawn, raised, answer
):
    path = doc(folder, data)
    become(path)
    before = snapshot(tmp_path)
    with raised:
        assert edit.put_block(path, lines, was, text, drawn) == answer
    assert snapshot(tmp_path) == before


def test_a_file_without_write_permission_is_not_replaced_through_its_directory(folder):
    path = doc(folder, b"one\ntwo\n")
    path.chmod(0o444)
    inode = path.stat().st_ino
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == READ_ONLY
    assert path.read_bytes() == b"one\ntwo\n"
    found = path.stat()
    assert (found.st_ino, stat.S_IMODE(found.st_mode), found.st_mtime) == (inode, 0o444, OLD)
    assert os.listdir(folder) == ["plan.md"]


@pytest.mark.parametrize(
    "become",
    [
        pytest.param(now_a_link_to_another_file, id="a link to another file"),
        pytest.param(now_a_link_to_a_directory, id="a link to a directory"),
        pytest.param(now_a_link_to_nothing, id="a link to nothing"),
        pytest.param(now_a_link_to_itself, id="a link to itself"),
        pytest.param(now_a_directory, id="a directory"),
        pytest.param(under_a_directory_that_is_now_a_link, id="under a directory that is now a link"),
        pytest.param(under_a_directory_that_now_links_to_itself, id="under a directory that now links to itself"),
    ],
)
def test_a_path_that_is_now_a_link_or_a_directory_is_never_written(tmp_path, become):
    (tmp_path / "before" / "docs").mkdir(parents=True)
    path = doc(tmp_path / "before" / "docs", b"one\n")
    become(path)
    before = snapshot(tmp_path)
    assert edit.read(path) == {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"}
    assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == LINK
    assert edit.put_block(path, "1", "", "added", rev(b"one\n")) == LINK
    assert snapshot(tmp_path) == before

    (tmp_path / "during" / "docs").mkdir(parents=True)
    path = doc(tmp_path / "during" / "docs", b"one\n")
    answer, left = saved_while(tmp_path, path, become)
    assert answer == LINK
    assert kept(tmp_path / "during") == left
    assert copy_of(tmp_path, path).read_bytes() == EARLIER

    # The refused save was not this run's first write of the file: the next save keeps its copy.
    shutil.rmtree(tmp_path / "during")
    (tmp_path / "during" / "docs").mkdir(parents=True)
    assert edit.put_block(doc(path.parent, b"one\n"), "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
    assert copy_of(tmp_path, path).read_bytes() == b"one\n"
