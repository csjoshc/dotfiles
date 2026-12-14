"""edit.put_block on real files under tmp_path: where a save puts its text and how it writes. Pure."""

import errno
import functools
import gc
import os
import stat
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from avlib import edit
from edit_support import (
    CHANGED,
    FEED,
    LAST,
    LONG,
    MANY,
    NEW,
    OLD,
    PAGE,
    SEPARATOR,
    TABS,
    THREE,
    as_it_is,
    at_once,
    copy_of,
    doc,
    kept,
    lf,
    not_written,
    ok,
    rev,
    snapshot,
    where_no_copy_can_be_kept,
)
from edit_support import (
    a_run_of_its_own as a_run_of_its_own,
)
from edit_support import (
    folder as folder,
)

pytestmark = pytest.mark.pure


def test_a_paths_lock_leaves_the_map_when_no_save_holds_it(tmp_path: Path):
    """A long run saves many paths: keeping a lock for each for good is a map that only grows."""
    held = edit._lock(tmp_path / "a.md")
    assert edit._lock(tmp_path / "a.md") is held
    with held:  # the save's own holder keeps the entry while it holds the lock
        assert edit._lock(tmp_path / "a.md") is held
    del held
    gc.collect()
    assert len(edit._LOCKS) == 0

# Where a save puts its text.

ADDED = ["\ta tab", "spaces   ", "\u2028 and \x0c"]
WIDE = "y" * 1_048_576


@pytest.mark.parametrize(
    ("lines", "was", "text", "after", "now"),
    [
        pytest.param(
            "1", [MANY], [NEW], [NEW, TABS, SEPARATOR, FEED, LONG, LAST], "1", id="as many lines at the start"
        ),
        pytest.param(
            "1",
            [MANY],
            [MANY, "", NEW],
            [MANY, "", NEW, TABS, SEPARATOR, FEED, LONG, LAST],
            "1-3",
            id="more lines at the start",
        ),
        pytest.param(
            "1-2", [MANY, TABS], [NEW], [NEW, SEPARATOR, FEED, LONG, LAST], "1", id="fewer lines at the start"
        ),
        pytest.param("1-2", [MANY, TABS], [], [SEPARATOR, FEED, LONG, LAST], "", id="empty text at the start"),
        pytest.param(
            "3-4",
            [SEPARATOR, FEED],
            [FEED, SEPARATOR],
            [MANY, TABS, FEED, SEPARATOR, LONG, LAST],
            "3-4",
            id="as many lines in the middle",
        ),
        pytest.param(
            "4", [FEED], ADDED, [MANY, TABS, SEPARATOR, *ADDED, LONG, LAST], "4-6", id="more lines in the middle"
        ),
        pytest.param(
            "2-4", [TABS, SEPARATOR, FEED], [NEW], [MANY, NEW, LONG, LAST], "2", id="fewer lines in the middle"
        ),
        pytest.param("5", [LONG], [], [MANY, TABS, SEPARATOR, FEED, LAST], "", id="empty text in the middle"),
        pytest.param(
            "2", [TABS], [WIDE], [MANY, WIDE, SEPARATOR, FEED, LONG, LAST], "2", id="a line of 1 MB in the middle"
        ),
        pytest.param("6", [LAST], [NEW], [MANY, TABS, SEPARATOR, FEED, LONG, NEW], "6", id="as many lines at the end"),
        pytest.param(
            "6",
            [LAST],
            [LAST, "", NEW],
            [MANY, TABS, SEPARATOR, FEED, LONG, LAST, "", NEW],
            "6-8",
            id="more lines at the end",
        ),
        pytest.param("5-6", [LONG, LAST], [NEW], [MANY, TABS, SEPARATOR, FEED, NEW], "5", id="fewer lines at the end"),
        pytest.param("6", [LAST], [], [MANY, TABS, SEPARATOR, FEED, LONG], "", id="empty text at the end"),
        pytest.param("1-6", PAGE, [], [], "", id="every line as empty text"),
    ],
)
def test_a_block_save_changes_only_its_lines_byte_for_byte(folder, lines, was, text, after, now):
    path = doc(folder, lf(PAGE))
    assert edit.put_block(path, lines, "\n".join(was), "\n".join(text), rev(lf(PAGE))) == ok(now, lf(after))
    assert path.read_bytes() == lf(after)


TWINS = b"intro\ntwin\nmiddle\ntwin\nend\n"


@pytest.mark.parametrize(
    ("lines", "after"),
    [
        pytest.param("2", b"intro\nsecond\nmiddle\ntwin\nend\n", id="the first of the two"),
        pytest.param("4", b"intro\ntwin\nmiddle\nsecond\nend\n", id="the second of the two"),
    ],
)
def test_of_two_identical_blocks_the_one_at_the_named_lines_is_written(folder, lines, after):
    path = doc(folder, TWINS)
    assert edit.put_block(path, lines, "twin", "second", rev(TWINS)) == ok(lines, after)
    assert path.read_bytes() == after


NINE = b"one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\n"
NINE_AFTER_1 = b"1\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\n"
NINE_AFTER_9 = b"one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n9\n"


@pytest.mark.parametrize(
    ("lines", "was", "text", "answer", "after"),
    [
        pytest.param("1", "one", "1", ok("1", NINE_AFTER_1), NINE_AFTER_1, id="1"),
        pytest.param("9", "nine", "9", ok("9", NINE_AFTER_9), NINE_AFTER_9, id="9"),
        pytest.param(
            "1-9",
            "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine",
            "all\nnine",
            ok("1-2", b"all\nnine\n"),
            b"all\nnine\n",
            id="1-9",
        ),
        pytest.param("10", "ten", "10", CHANGED, NINE, id="10"),
        pytest.param("9-10", "nine\nten", "9\n10", CHANGED, NINE, id="9-10"),
    ],
)
def test_a_span_inside_the_file_is_taken_and_one_past_its_end_is_refused_as_changed(
    folder, lines, was, text, answer, after
):
    path = doc(folder, NINE)
    assert edit.put_block(path, lines, was, text, rev(NINE)) == answer
    assert path.read_bytes() == after
    assert (path.stat().st_mtime == OLD) is (answer == CHANGED)


@pytest.mark.parametrize(
    ("text", "now", "after"),
    [
        pytest.param("changed", "2", b"intro\nchanged\nmiddle\ntwin\nend\n", id="one line"),
        pytest.param("changed\nmore", "2-3", b"intro\nchanged\nmore\nmiddle\ntwin\nend\n", id="two lines"),
    ],
)
def test_a_save_whose_lines_already_hold_its_text_writes_nothing(folder, text, now, after):
    path = doc(folder, TWINS)
    assert edit.put_block(path, "2", "twin", text, rev(TWINS)) == ok(now, after)
    os.utime(path, (OLD, OLD))
    assert edit.put_block(path, "2", "twin", text, rev(TWINS)) == ok(now, after)
    assert path.read_bytes() == after
    assert path.stat().st_mtime == OLD


@pytest.mark.parametrize(
    ("data", "lines", "text", "answer", "after"),
    [
        pytest.param(THREE, "1", "zero", ok("1", b"zero\none\ntwo\nthree\n"), b"zero\none\ntwo\nthree\n", id="line 1"),
        pytest.param(
            THREE, "2", "x\ny", ok("2-3", b"one\nx\ny\ntwo\nthree\n"), b"one\nx\ny\ntwo\nthree\n", id="a middle line"
        ),
        pytest.param(
            THREE,
            "4",
            "four",
            ok("4", b"one\ntwo\nthree\nfour\n"),
            b"one\ntwo\nthree\nfour\n",
            id="one past the last line",
        ),
        pytest.param(THREE, "5", "five", CHANGED, THREE, id="two past the last line"),
        pytest.param(
            THREE,
            "2-2",
            "x",
            ok("2", b"one\nx\ntwo\nthree\n"),
            b"one\nx\ntwo\nthree\n",
            id="a line named as a span of one line",
        ),
        pytest.param(
            THREE,
            "1",
            "one",
            ok("1", b"one\none\ntwo\nthree\n"),
            b"one\none\ntwo\nthree\n",
            id="text that equals the line it is added before",
        ),
        pytest.param(b"", "1", "first", ok("1", b"first\n"), b"first\n", id="line 1 of a file of no bytes"),
        pytest.param(b"", "2", "second", CHANGED, b"", id="line 2 of a file of no bytes"),
        pytest.param(THREE, "2", "", ok("", THREE), THREE, id="empty text"),
        pytest.param(THREE, "9", "", ok("", THREE), THREE, id="empty text at a line past the end"),
    ],
)
def test_text_with_no_old_text_is_added_at_its_line(folder, data, lines, text, answer, after):
    path = doc(folder, data)
    assert edit.put_block(path, lines, "", text, rev(data)) == answer
    assert path.read_bytes() == after
    assert (path.stat().st_mtime == OLD) is (after == data)
    os.utime(path, (OLD, OLD))
    assert edit.put_block(path, lines, "", text, rev(data)) == answer  # sent again after a lost answer: not added twice
    assert path.read_bytes() == after
    assert path.stat().st_mtime == OLD


@pytest.mark.parametrize("text", ["\ufeffhidden", "left\rright"])
def test_edit_text_rejects_characters_that_read_cannot_round_trip(tmp_path, folder, text):
    path = doc(folder, b"one\ntwo\n")
    before = snapshot(tmp_path)
    with pytest.raises(ValueError, match="block text"):
        edit.put_block(path, "1", "", text, rev(path.read_bytes()))
    assert path.read_bytes() == b"one\ntwo\n"
    assert snapshot(tmp_path) == before


def test_a_writer_during_staging_is_not_overwritten(folder, monkeypatch):
    path = doc(folder, b"one\ntwo\n")
    original = edit.atomic.staged

    def stage_then_edit(target, data, mode):
        staged = original(target, data, mode)
        path.write_bytes(b"one\ntwo changed\n")
        return staged

    monkeypatch.setattr(edit.atomic, "staged", stage_then_edit)
    result = edit.put_block(path, "1", "one", "updated", rev(b"one\ntwo\n"))
    assert result == {"ok": False, "changed": True, "said": "the file changed while saving"}
    assert path.read_bytes() == b"one\ntwo changed\n"


def test_a_directory_moved_during_a_save_keeps_no_temporary_file(folder, monkeypatch):
    path = doc(folder, b"one\n")
    moved = folder.with_name(folder.name + "-moved")
    original = edit.atomic.staged

    def stage_then_move(target, data, mode=0o600):
        staged = original(target, data, mode)
        if target == path:  # the save's own, not a copy's
            folder.rename(moved)
        return staged

    monkeypatch.setattr(edit.atomic, "staged", stage_then_move)
    result = edit.put_block(path, "1", "one", "two", rev(b"one\n"))
    assert result == {"ok": False, "changed": False, "said": "plan.md is gone from disk"}
    # The temporary file is removed where it stands now, in the moved directory, not by its old path.
    assert sorted(entry.name for entry in moved.iterdir()) == ["plan.md"]
    assert (moved / "plan.md").read_bytes() == b"one\n"
    moved.rename(folder)  # for the fixture, which gives the directory back its permissions


def test_staged_save_chowns_to_source_owner(folder, monkeypatch):
    path = doc(folder, b"one\ntwo\n")
    path.chmod(0o640)
    owner = (path.stat().st_uid, path.stat().st_gid)
    asked = []

    def chown(target, uid, gid):
        asked.append((uid, gid))
        os.chmod(target, 0o600)  # what a real chown may do to the set-user-id bits

    monkeypatch.setattr(edit, "_chown", chown)
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
    assert asked == [owner]
    # The mode is set after the chown, so it survives what the chown did to it.
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_a_save_whose_owner_cannot_be_given_is_refused_and_leaves_nothing(folder, tmp_path, monkeypatch):
    path = doc(folder, b"one\ntwo\n")
    real = edit._chown
    monkeypatch.setattr(edit, "_chown", lambda target, uid, gid: real(target, uid + 1, gid))

    def refuse(*args, **kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(edit.os, "chown", refuse)
    before = kept(tmp_path)
    answer = edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n"))
    assert answer["ok"] is False
    assert "owner" in answer["said"]
    assert path.read_bytes() == b"one\ntwo\n"
    assert kept(tmp_path) == before


def test_hardlink_save_warned_or_refused(folder, tmp_path):
    path = doc(folder, b"one\ntwo\n")
    twin = folder / "twin.md"
    os.link(path, twin)
    before = snapshot(tmp_path)
    answer = edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n"))
    assert answer["ok"] is False
    assert "hard link" in answer["said"]
    assert (path.read_bytes(), twin.read_bytes()) == (b"one\ntwo\n", b"one\ntwo\n")
    assert snapshot(tmp_path) == before


def test_backup_restore_roundtrip(folder):
    path = doc(folder, b"one\ntwo\n")
    assert edit.history(path) == []  # nothing saved, no restore point
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
    points = edit.history(path)
    assert len(points) == 1 and points[0]["at"]
    assert edit.restore(path, points[0]["name"]) == {"ok": True, "lines": "", "rev": rev(b"one\ntwo\n")}
    assert path.read_bytes() == b"one\ntwo\n"
    # A point is one file's only.
    other = doc(folder, b"other\n", "other.md")
    assert edit.restore(other, points[0]["name"])["ok"] is False


def test_a_save_after_a_restore_keeps_a_fresh_point(folder, tmp_path):
    path = doc(folder, b"one\ntwo\n")
    assert edit.put_block(path, "1", "one", "ONE", edit.read(path)["rev"])["ok"]
    [point] = edit.history(path)
    assert edit.restore(path, point["name"], edit.read(path)["rev"])["ok"]
    # Two saves can share a filesystem clock tick. Compare against the aged point.
    os.utime(copy_of(tmp_path, path), (OLD, OLD))
    [aged] = edit.history(path)
    assert edit.put_block(path, "1", "one", "ONE", edit.read(path)["rev"])["ok"]
    [again] = edit.history(path)
    assert again["name"] == point["name"]
    assert again["at"] != aged["at"]
    assert copy_of(tmp_path, path).stat().st_mtime != OLD


@pytest.mark.parametrize(
    "kept_bytes",
    [b"one\r\ntwo\r\n", b"\xef\xbb\xbfone\ntwo\n", b"\xef\xbb\xbfone\r\ntwo\r\n"],
    ids=["crlf", "bom", "bom and crlf"],
)
def test_restore_writes_the_pointed_bytes_exactly(folder, kept_bytes):
    path = doc(folder, kept_bytes)
    assert edit.put_block(path, "1", "one", "ONE", edit.read(path)["rev"])["ok"]
    path.write_bytes(b"ONE\ntwo\n")  # the file moved on, with LF and no byte-order mark
    [point] = edit.history(path)
    assert edit.restore(path, point["name"])["ok"] is True
    assert path.read_bytes() == kept_bytes


def test_restore_over_a_blank_file_replaces_it(folder):
    path = doc(folder, b"one\n")
    assert edit.put_block(path, "1", "one", "kept", rev(b"one\n"))["ok"]
    path.write_bytes(b"\n")  # all blank: a text-level restore took this as no line to replace
    [point] = edit.history(path)
    assert edit.restore(path, point["name"])["ok"] is True
    assert path.read_bytes() == b"one\n"


def test_a_save_preserves_extended_attributes(folder):
    setxattr: Any = getattr(os, "setxattr", None)
    getxattr: Any = getattr(os, "getxattr", None)
    if setxattr is None or getxattr is None or not hasattr(os, "listxattr"):
        pytest.skip("extended attributes are unavailable")
    path = doc(folder, b"one\ntwo\n")
    attribute = "com.example.av-test" if sys.platform == "darwin" else "user.av-test"
    try:
        setxattr(path, attribute, b"kept", follow_symlinks=False)
    except OSError as error:
        pytest.skip(f"extended attributes are unavailable: {error}")
    assert edit.put_block(path, "1", "one", "updated", rev(b"one\ntwo\n"))["ok"]
    assert getxattr(path, attribute, follow_symlinks=False) == b"kept"


def test_text_is_compared_and_written_code_point_for_code_point(folder):
    composed, decomposed = "caf\u00e9", "cafe\u0301"
    before = "caf\u00e9\nplain\n".encode()
    path = doc(folder, before)
    assert edit.put_block(path, "1", decomposed, "tea", rev(before)) == CHANGED
    assert path.read_bytes() == before
    after = "cafe\u0301 au lait\nplain\n".encode()
    assert edit.put_block(path, "1", composed, decomposed + " au lait", rev(before)) == ok("1", after)
    assert path.read_bytes() == after
    assert edit.put_block(path, "1", composed + " au lait", "tea", rev(after)) == CHANGED
    assert path.read_bytes() == after

# How a save writes.


def test_removing_a_line_keeps_the_blank_line_below_it_with_mixed_endings(folder):
    path = doc(folder, b"a\rb\n\nc\n")
    assert edit.put_block(path, "2", "b", "", edit.read(path)["rev"])["ok"]
    assert edit.read(path)["text"] == "a\n\nc\n"


def test_a_reader_during_a_save_sees_the_old_bytes_whole_or_the_new_bytes_whole(folder):
    old, new = lf(["old", LONG]), lf(["new", LONG])
    path = doc(folder, old)
    seen, done = set(), threading.Event()

    def read_until_done():
        while not done.is_set():
            seen.add(path.read_bytes())

    with open(path, "rb") as opened_before:
        assert edit.put_block(path, "1", "old", "new", rev(old)) == ok("1", new)
        assert opened_before.read() == old
    reader = threading.Thread(target=read_until_done)
    reader.start()
    try:
        for _ in range(5):
            assert edit.put_block(path, "1", "new", "old", rev(new)) == ok("1", old)
            assert edit.put_block(path, "1", "old", "new", rev(old)) == ok("1", new)
    finally:
        done.set()
        reader.join()
    assert seen <= {old, new}


# With the prefix and the suffix of the temporary file, past the 255 bytes a file name may have.
LONG_NAME = "n" * 240 + ".md"


@pytest.mark.parametrize(
    ("name", "become", "was", "answer", "after"),
    [
        pytest.param("plan.md", as_it_is, "one", ok("1", b"1\ntwo\n"), b"1\ntwo\n", id="a save that is written"),
        pytest.param("plan.md", as_it_is, "uno", CHANGED, b"one\ntwo\n", id="a save refused as changed"),
        pytest.param(
            LONG_NAME,
            as_it_is,
            "one",
            not_written(LONG_NAME, errno.ENAMETOOLONG),
            b"one\ntwo\n",
            id="a save whose temporary file the system refused",
        ),
        pytest.param(
            "plan.md",
            where_no_copy_can_be_kept,
            "one",
            not_written("plan.md", errno.EEXIST),
            b"one\ntwo\n",
            id="a save refused after its temporary file was made: its copy cannot be kept",
        ),
    ],
)
def test_a_save_written_or_refused_leaves_no_temporary_file_beside_the_doc(folder, name, become, was, answer, after):
    path = doc(folder, b"one\ntwo\n", name)
    become(path)
    assert edit.put_block(path, "1", was, "1", rev(b"one\ntwo\n")) == answer
    assert path.read_bytes() == after
    assert (path.stat().st_mtime == OLD) is (not answer["ok"])
    assert os.listdir(folder) == [name]


def test_two_saves_at_once_are_written_one_after_the_other(folder):
    drawn, left, right = lf(["head", LONG, "tail"]), lf(["left", LONG, "tail"]), lf(["right", LONG, "tail"])
    for _ in range(10):
        path = doc(folder, drawn)
        answers = at_once(
            functools.partial(edit.put_block, path, "1", "head", "left", rev(drawn)),
            functools.partial(edit.put_block, path, "1", "head", "right", rev(drawn)),
        )
        assert (*answers, path.read_bytes()) in [
            (ok("1", left), CHANGED, left),
            (CHANGED, ok("1", right), right),
        ]
