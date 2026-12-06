"""A save sent again, or against a file changed elsewhere: it lands once and keeps the file's shape. Pure."""

import os
import random
import stat

import pytest
from avlib import edit
from edit_support import (
    BOM,
    CHANGED,
    DRAWN_BEFORE,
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
    doc,
    lf,
    ok,
    rev,
    snapshot,
)
from edit_support import (
    a_run_of_its_own as a_run_of_its_own,
)
from edit_support import (
    folder as folder,
)

pytestmark = pytest.mark.pure


PLAN = b"# Plan\n\n- one\n- two\n\nEnd.\n"
ADDED_TO = b"# Plan\n\n- one\n- two\n- three\n\nEnd.\n"
CUT_SHORT = b"# Plan\n\n- one\n\nEnd.\n"


@pytest.mark.parametrize(
    ("data", "lines", "was", "text", "now", "after"),
    [
        pytest.param(
            PLAN, "3-4", "- one\n- two", "- one\n- two\n- three", "3-5", ADDED_TO, id="lines added at its end"
        ),
        pytest.param(
            b"alpha\n\nomega\n", "1", "alpha", "alpha\nbeta", "1-2", b"alpha\nbeta\n\nomega\n", id="a line added"
        ),
        pytest.param(PLAN, "3-4", "- one\n- two", "- one", "3", CUT_SHORT, id="the first lines of its old text"),
        pytest.param(
            b"a\nb\nb\nend\n",
            "1",
            "a",
            "a\nb",
            "1-2",
            b"a\nb\nb\nb\nend\n",
            id="lines added that equal the lines below",
        ),
    ],
)
def test_a_save_sent_again_writes_nothing_whatever_its_text_begins_with(folder, data, lines, was, text, now, after):
    path = doc(folder, data)
    assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
    assert path.read_bytes() == after
    os.utime(path, (OLD, OLD))
    for _ in range(2):
        assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
    assert (path.read_bytes(), path.stat().st_mtime) == (after, OLD)


@pytest.mark.parametrize(
    ("data", "lines", "was", "text", "now", "after"),
    [
        pytest.param(b"x\n---", "2", "---", "---\n", "2-3", b"x\n---\n", id="a block that gains a blank line"),
        pytest.param(
            b"---\nx\n---", "3", "---", "new\n", "3-4", b"---\nx\nnew\n", id="a block, with an identical one above"
        ),
        pytest.param(b"---", "2", "", "---\n", "2-3", b"---\n---\n", id="text added after the last line"),
    ],
)
def test_a_save_that_ends_the_file_with_a_blank_line_writes_nothing_when_sent_again(
    tmp_path, folder, data, lines, was, text, now, after
):
    """A file with no final newline gets none, so the blank last line of the text is written as the ending of
    the line above it. Sent again, the save finds that ending where its blank line would stand."""
    path = doc(folder, data)
    assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
    assert path.read_bytes() == after
    landed = snapshot(tmp_path)
    for _ in range(2):
        answer = edit.put_block(path, lines, was, text, rev(data))
        assert (path.read_bytes(), answer) == (after, ok(now, after))
    assert snapshot(tmp_path) == landed


@pytest.mark.parametrize(
    ("drawn", "start", "lines", "was", "text", "now", "after"),
    [
        pytest.param(
            PLAN,
            b"Draft.\n" + PLAN,
            "3-4",
            "- one\n- two",
            "- one\n- two\n- three",
            "4-6",
            b"Draft.\n" + ADDED_TO,
            id="a line added at the block's end",
        ),
        pytest.param(
            b"x\n---",
            b"Draft.\nx\n---",
            "2",
            "---",
            "---\n",
            "3-4",
            b"Draft.\nx\n---\n",
            id="a blank line added at the end of a file with no final newline",
        ),
        pytest.param(
            b"a\n", b"Draft.\na\n", "1", "a", "new\na", "2-3", b"Draft.\nnew\na\n", id="a line added above the block"
        ),
        pytest.param(
            b"a\n",
            b"Draft.\na\n",
            "1",
            "a",
            "new\na\nmore",
            "2-4",
            b"Draft.\nnew\na\nmore\n",
            id="a line added above the block and one below it",
        ),
        pytest.param(
            b"x\na\n",
            b"a\n",
            "2",
            "a",
            "new\na",
            "1-2",
            b"new\na\n",
            id="a line added above a block that moved up, which puts its old text at the save's own lines",
        ),
    ],
)
def test_a_save_that_landed_where_its_block_moved_writes_nothing_when_sent_again(
    tmp_path, folder, drawn, start, lines, was, text, now, after
):
    """Another writer added or removed a line above after the page drew the file, so the block stands a line
    away and the save lands there. Its old text still stands there once, inside the text just written."""
    path = doc(folder, start)
    assert edit.put_block(path, lines, was, text, rev(drawn)) == ok(now, after)
    assert path.read_bytes() == after
    landed = snapshot(tmp_path)
    for _ in range(3):
        answer = edit.put_block(path, lines, was, text, rev(drawn))
        assert (path.read_bytes(), answer) == (after, ok(now, after))
    assert snapshot(tmp_path) == landed


WORDS = ["a", "b", "---", ""]  # few, so that lines repeat; the empty one is a blank line
SAVES = 20_000
ON_A_FILE = 200  # one save in so many also goes through put_block on a real file


def some_words(rng, most):
    return [rng.choice(WORDS) for _ in range(rng.randint(0, most))]


def a_small_file(rng):
    """Up to five lines with mixed endings, with or without a final newline."""
    rows = some_words(rng, 5)
    return b"".join(
        row.encode() + (rng.choice((b"\n", b"\r", b"\r\n")) if i + 1 < len(rows) or rng.random() < 0.5 else b"")
        for i, row in enumerate(rows)
    )


def a_save_of(rng, drawn):
    """A save that a page which drew these bytes may send: one in four the insert form, the others mostly of
    lines that are there, with text that begins with the old text, ends with it, holds it, or does not."""
    rows = drawn.decode().splitlines()
    if rng.random() < 0.25:
        return str(rng.randint(1, len(rows) + 2)), "", "\n".join(some_words(rng, 3))
    first = rng.randint(1, len(rows) + 1)
    last = min(max(first, len(rows)), first + rng.randint(0, 2))
    was = rows[first - 1 : last] if rng.random() < 0.85 else some_words(rng, 3)
    text = rng.choice(
        [
            some_words(rng, 3),
            was + some_words(rng, 2),
            some_words(rng, 2) + was,
            was[:-1],
            was + [""],
            [],
            some_words(rng, 1) + was + some_words(rng, 1),
        ]
    )
    return (str(first) if first == last else f"{first}-{last}"), "\n".join(was), "\n".join(text)


def as_sent(data, lines, was, text, drawn):
    """The bytes a save leaves, by the module's own placing with no file: a save of a real file takes about
    a millisecond, too long for tens of thousands. The test sends some of them through put_block as well."""
    first, last = edit._span(lines)
    file = edit._File(*edit._parts(data))
    new = edit._lines(text)
    place = edit._place(file, edit._Edit(first, last, edit._lines(was), new), fresh=rev(data) == drawn)
    return data if place is None else edit._spliced(file.bare, file.ends, place[0], place[1], new)


@pytest.mark.slow
def test_a_save_sent_again_writes_nothing_when_no_one_else_writes(folder):
    """Random small files and saves with no other writer, each save sent three times with the revision the
    page drew: no send after the first writes."""
    rng = random.Random(20261120)
    path = folder / "plan.md"
    wrote = []
    for number in range(SAVES):
        drawn = a_small_file(rng)
        lines, was, text = a_save_of(rng, drawn)
        after = [drawn]
        for _ in range(3):
            after.append(as_sent(after[-1], lines, was, text, rev(drawn)))
        case = f"drew {drawn!r}, lines {lines!r}, was {was!r}, text {text!r}"
        if number % ON_A_FILE == 0:
            path.write_bytes(drawn)
            for left in after[1:]:
                edit.put_block(path, lines, was, text, rev(drawn))
                assert path.read_bytes() == left, case
        if len(set(after[1:])) > 1:
            wrote.append((len(case), f"{case}, after each send {after[1:]!r}"))
    assert not wrote, f"{len(wrote)} saves were written again; the least: {min(wrote)[1]}"


RULED = b"---\n\ntext\n\n---\n"


def test_a_removal_sent_again_removes_no_other_block(folder):
    path = doc(folder, RULED)
    after = b"\ntext\n\n---\n"
    assert edit.put_block(path, "1", "---", "", rev(RULED)) == ok("", after)
    assert path.read_bytes() == after
    os.utime(path, (OLD, OLD))
    for _ in range(2):
        assert edit.put_block(path, "1", "---", "", rev(RULED)) == ok("", after)
    assert (path.read_bytes(), path.stat().st_mtime) == (after, OLD)


@pytest.mark.parametrize(
    ("data", "lines", "was", "after", "below"),
    [
        pytest.param(b"---\n---\nx\n", "1", "---", b"---\nx\n", "2", id="a block of one line"),
        pytest.param(b"a\nb\na\nb\nz\n", "1-2", "a\nb", b"a\nb\nz\n", "3-4", id="a block of two lines"),
    ],
)
def test_a_removal_is_written_only_on_the_file_the_page_showed(tmp_path, folder, data, lines, was, after, below):
    """Two identical blocks, one right below the other. Once the upper one is removed the lower one stands at
    its lines, so the text there cannot tell a removal sent again from a new one: the revision does."""
    path = doc(folder, data)
    assert edit.put_block(path, lines, was, "", rev(data)) == ok("", after)
    assert path.read_bytes() == after
    landed = snapshot(tmp_path)
    # Sent again, then sent by a page that drew the file before another writer changed it: the lower block stays.
    for drawn in [rev(data), DRAWN_BEFORE]:
        assert edit.put_block(path, lines, was, "", drawn) == CHANGED
    # The lower block, at the lines the page still shows it on: its text is no longer there, so it counts as removed.
    assert edit.put_block(path, below, was, "", rev(data)) == ok("", after)
    assert snapshot(tmp_path) == landed


@pytest.mark.parametrize(
    ("lines", "was", "text"),
    [
        pytest.param("3", "two", "new", id="old text that stands at one other place"),
        pytest.param("2", "old", "two", id="text that already stands at its lines"),
        pytest.param("1", "gone", "", id="a removal of old text that is not there"),
        pytest.param("1", "three", "", id="a removal of old text that stands at one other place"),
    ],
)
def test_a_fresh_save_whose_old_text_is_not_at_its_lines_is_refused(tmp_path, folder, lines, was, text):
    path = doc(folder, THREE)
    before = snapshot(tmp_path)
    assert edit.put_block(path, lines, was, text, rev(THREE)) == CHANGED
    assert edit.put_block(path, lines, was, text, rev(THREE).upper()) == CHANGED
    drawn = rev(THREE)
    for no_revision in ["", "0", drawn[:63], drawn + "0", drawn[:63] + "g", " " + drawn[:63], drawn + "\n"]:
        with pytest.raises(ValueError):
            edit.put_block(path, "1", "one", "new", no_revision)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize(
    ("data", "lines", "was", "text", "now", "after"),
    [
        pytest.param(
            THREE, "2", "two", "2\n2b", "2-3", b"one\n2\n2b\nthree\n", id="old text that still stands at its lines"
        ),
        pytest.param(
            b"x\n---",
            "2",
            "---",
            "---\n",
            "2-3",
            b"x\n---\n",
            id="a blank line added at the end of a file with no final newline: it is not there yet",
        ),
        pytest.param(
            THREE, "1", "three", "3", "3", b"one\ntwo\n3\n", id="lines that moved down, old text at one other place"
        ),
        pytest.param(
            THREE,
            "9",
            "one",
            "1\n1b",
            "1-2",
            b"1\n1b\ntwo\nthree\n",
            id="lines past the end, old text at one other place",
        ),
        pytest.param(
            b"twin\nmiddle\ntwin\n", "3", "twin", "second", "3", b"twin\nmiddle\nsecond\n",
            id="old text at its lines and at one other place",
        ),
        pytest.param(
            lf(PAGE),
            "2-3",
            "\n".join([SEPARATOR, FEED]),
            NEW,
            "3",
            lf([MANY, TABS, NEW, LONG, LAST]),
            id="old text that now stands one line down, among lines of every kind",
        ),
        pytest.param(
            lf(PAGE),
            "4",
            TABS,
            NEW + "\n",
            "2-3",
            lf([MANY, NEW, "", SEPARATOR, FEED, LONG, LAST]),
            id="old text that now stands two lines up, among lines of every kind",
        ),
    ],
)
def test_a_save_against_a_file_changed_elsewhere_still_lands_on_its_block(folder, data, lines, was, text, now, after):
    path = doc(folder, data)
    assert edit.put_block(path, lines, was, text, DRAWN_BEFORE) == ok(now, after)
    assert path.read_bytes() == after


# What a save keeps.


def test_old_text_with_lf_ends_matches_lines_that_end_in_crlf(folder):
    before, after = b"one\r\ntwo\r\nthree\r\n", b"one\r\n2\r\n3\r\n4\r\n"
    path = doc(folder, before)
    assert edit.put_block(path, "2-3", "two\nthree", "2\n3\n4", rev(before)) == ok("2-4", after)
    assert path.read_bytes() == after


MIXED = b"a\r\nb\nc\rd\r\n"


@pytest.mark.parametrize(
    ("data", "lines", "was", "text", "now", "after"),
    [
        pytest.param(MIXED, "3", "", "x", "3", b"a\r\nb\nx\nc\rd\r\n", id="a new line under one that ends in LF"),
        pytest.param(MIXED, "2", "", "x", "2", b"a\r\nx\r\nb\nc\rd\r\n", id="a new line under one that ends in CRLF"),
        pytest.param(
            MIXED, "4", "", "x", "4", b"a\r\nb\nc\rx\rd\r\n", id="a new line under one that ends in a lone CR"
        ),
        pytest.param(MIXED, "5", "", "x", "5", b"a\r\nb\nc\rd\r\nx\r\n", id="a new last line"),
        pytest.param(MIXED, "1", "", "x", "1", b"x\r\na\r\nb\nc\rd\r\n", id="a new first line, as the line below"),
        pytest.param(
            MIXED, "2", "b", "b\nb2\nb3", "2-4", b"a\r\nb\nb2\nb3\nc\rd\r\n", id="a block saved as more lines"
        ),
        pytest.param(
            MIXED, "1", "a", "x\ny", "1-2", b"x\r\ny\r\nb\nc\rd\r\n", id="the first block saved as more lines"
        ),
        pytest.param(b"a\r\nb", "3", "", "c", "3", b"a\r\nb\r\nc", id="a new line after a last line with no ending"),
        pytest.param(b"only", "1", "", "x", "1", b"x\nonly", id="a new first line in a file with no line ending"),
        pytest.param(b"only", "2", "", "x", "2", b"only\nx", id="a new last line in a file with no line ending"),
        pytest.param(
            b"only", "1", "only", "x\ny", "1-2", b"x\ny", id="a block saved as more lines in a file with no line ending"
        ),
    ],
)
def test_in_a_file_of_mixed_endings_a_new_line_ends_as_the_line_above_it(folder, data, lines, was, text, now, after):
    path = doc(folder, data)
    assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
    assert path.read_bytes() == after


@pytest.mark.parametrize(
    ("data", "mode", "lines", "was", "text", "now", "after"),
    [
        pytest.param(BOM + b"one\ntwo\n", 0o644, "1", "one", "1", "1", BOM + b"1\ntwo\n", id="a byte-order mark"),
        pytest.param(
            BOM + b"one\ntwo\n", 0o644, "1-2", "one\ntwo", "", "", BOM, id="a byte-order mark when every line goes"
        ),
        pytest.param(b"one\ntwo\n", 0o644, "2", "two", "2", "2", b"one\n2\n", id="a final newline"),
        pytest.param(b"one\ntwo", 0o644, "2", "two", "2", "2", b"one\n2", id="no final newline"),
        pytest.param(
            b"one\ntwo",
            0o644,
            "2",
            "two",
            "2\n3",
            "2-3",
            b"one\n2\n3",
            id="no final newline, the last line saved as two",
        ),
        pytest.param(b"one\ntwo", 0o644, "2", "two", "", "", b"one", id="no final newline, the last line removed"),
        pytest.param(b"one\r\ntwo\r\n", 0o644, "1", "one", "1\nuno", "1-2", b"1\r\nuno\r\ntwo\r\n", id="CRLF"),
        pytest.param(b"one\r\ntwo", 0o644, "2", "two", "2", "2", b"one\r\n2", id="CRLF and no final newline"),
        pytest.param(b"one\ntwo\n", 0o755, "1", "one", "1", "1", b"1\ntwo\n", id="mode 0755"),
        pytest.param(b"one\ntwo\n", 0o600, "1", "one", "1", "1", b"1\ntwo\n", id="mode 0600"),
        pytest.param(
            BOM + b"one\r\ntwo",
            0o600,
            "1",
            "one",
            "1\nuno",
            "1-2",
            BOM + b"1\r\nuno\r\ntwo",
            id="a mark, CRLF, no final newline and mode 0600 at once",
        ),
    ],
)
def test_a_save_keeps_the_byte_order_mark_the_final_newline_the_endings_and_the_mode(
    folder, data, mode, lines, was, text, now, after
):
    path = doc(folder, data)
    path.chmod(mode)
    assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
    assert path.read_bytes() == after
    assert stat.S_IMODE(path.stat().st_mode) == mode
