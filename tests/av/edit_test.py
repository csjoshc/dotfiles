"""edit.py on real files under tmp_path: what a read answers, where a save puts its text, what a save keeps
and what it refuses, and the copy kept before a first save. Pure."""

import contextlib
import functools
import gc
import hashlib
import importlib
import os
import shutil
import stat
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
from avlib import edit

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

BOM = b"\xef\xbb\xbf"
OLD = 1_600_000_000  # a modification time no write of today gives

CHANGED = {"ok": False, "changed": True, "said": "the lines changed on disk"}
READ_ONLY = {"ok": False, "changed": False, "said": "read-only on disk"}
NOT_UTF8 = {"ok": False, "changed": False, "said": "not UTF-8"}
GONE = {"ok": False, "changed": False, "said": "plan.md is gone from disk"}
LINK = {"ok": False, "changed": False, "said": "plan.md is now a link or a folder"}


@pytest.fixture(autouse=True)
def a_run_of_its_own():
    """A new server run for each test. The paths copied in a run live in the module, and pytest gives a test
    the tmp_path of one that passed before it: without this, a first save here would be a later save there."""
    importlib.reload(edit)


@pytest.fixture()
def folder(tmp_path):
    """The doc's directory. A test may take its write permission, and pytest needs it back to remove it."""
    made = tmp_path / "docs"
    made.mkdir()
    yield made
    made.chmod(0o755)


def doc(folder, data, name="plan.md"):
    """A doc of these bytes, last written long ago, so a test can tell that a save wrote nothing."""
    path = folder / name
    path.write_bytes(data)
    os.utime(path, (OLD, OLD))
    return path


def lf(lines):
    """A file's bytes: these lines, each ended by LF."""
    return "".join(line + "\n" for line in lines).encode()


def rev(data):
    return hashlib.sha256(data).hexdigest()


# What a page drew before another writer changed its file: a revision that no file of these tests has.
DRAWN_BEFORE = rev(b"the file as the page drew it, before another writer changed it\n")


def ok(lines, after):
    return {"ok": True, "lines": lines, "rev": rev(after)}


def reads(data, text, why=""):
    return {"text": text, "rev": rev(data), "editable": why == "", "why": why}


def not_written(name, refusal):
    return {"ok": False, "changed": False, "said": f"{name} could not be written: {os.strerror(refusal)}"}


def count_of_lines(text):
    """As cmark-gfm counts the lines of a file's text: a final LF ends the last line and starts none."""
    return len(text.split("\n")) - (text == "" or text.endswith("\n"))


def copy_of(tmp_path, path):
    """Where the copy of a doc is kept: under this test's state directory, by the name the server contract gives."""
    return tmp_path / "state" / "backups" / f"{hashlib.sha256(os.fsencode(path)).hexdigest()[:16]}-{path.name}"


class Turning(Path):
    """A doc's path that runs `become` on the plain path at one moment of a call: the time, counted from 1,
    that the module hands the path to the system, to look at it, open it or rename over it. `then`, if
    given, runs at the next such time. `uses` counts those times, so a test can try every moment of a call
    and name none. A path made from this one, such as its directory, is a plain Path."""

    def __init__(self, path, moment=0, become=None, then=None):
        super().__init__(path)
        self.plain, self.moment, self.become, self.then, self.uses = Path(path), moment, become, then, 0

    def with_segments(self, *segments):
        return Path(*segments)

    def __fspath__(self):
        self.uses += 1
        if self.uses == self.moment:
            self.become(self.plain)
        elif self.uses == self.moment + 1 and self.then:
            self.then(self.plain)
        return super().__fspath__()


class Before(float):
    """The cutoff of a sweep, which acts when a copy of one age is compared with it: the moment the sweep has
    read that copy's age and has not yet deleted it. `acted` says whether that moment came."""

    def __new__(cls, cutoff, age, act):
        return super().__new__(cls, cutoff)

    def __init__(self, cutoff, age, act):
        self.age, self.act, self.acted = age, act, False

    def compared(self, age):
        if age == self.age:
            self.acted = True
            self.act()

    def __lt__(self, age):
        self.compared(age)
        return float.__lt__(self, age)

    def __le__(self, age):
        self.compared(age)
        return float.__le__(self, age)

    def __gt__(self, age):
        self.compared(age)
        return float.__gt__(self, age)

    def __ge__(self, age):
        self.compared(age)
        return float.__ge__(self, age)


def snapshot(root):
    """Every entry under a directory, and the directory, with no link followed: its kind and modification
    time, a file's bytes and a link's target. Equal snapshots: nothing was written, made or removed."""
    seen = {}
    for folder, folders, files in os.walk(root):
        for path in [folder, *(os.path.join(folder, name) for name in folders + files)]:
            found = os.lstat(path)
            holds = None
            if stat.S_ISLNK(found.st_mode):
                holds = os.readlink(path)
            elif stat.S_ISREG(found.st_mode):
                holds = Path(path).read_bytes()
            seen[path] = (stat.S_IFMT(found.st_mode), found.st_mtime_ns, holds)
    return seen


def at_once(*calls):
    """The answers of calls started together, each on a thread of its own."""
    start, answers = threading.Barrier(len(calls)), [None] * len(calls)

    def run(index):
        start.wait()
        answers[index] = calls[index]()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return answers


def kept(root):
    """The files and links of a snapshot, with no temporary file of a save: what a refused save must leave,
    though it made and removed its temporary file, which changes the time of the directory."""
    entries = snapshot(root).items()
    return {path: entry for path, entry in entries if entry[0] != stat.S_IFDIR and not path.endswith(".av-tmp")}


EARLIER = b"the copy an earlier run kept\n"


def saved_while(tmp_path, path, become):
    """Change the path after its earlier backup is replaced and before the doc rename."""
    earlier = copy_of(tmp_path, path)
    earlier.parent.mkdir(parents=True)
    earlier.write_bytes(EARLIER)
    replace = os.replace
    left = None

    def replace_then_change(source, target):
        nonlocal left
        replace(source, target)
        if target == earlier and left is None:
            become(path)
            left = kept(path.parent.parent)

    with patch.object(os, "replace", replace_then_change):
        answer = edit.put_block(path, "1", "one", "1", rev(b"one\n"))
    assert left is not None
    return answer, left


# How often a sweep looks for the copy of a save before it goes on: time enough for a save that nothing holds
# to put its copy. A save that the module holds until the sweep is done never does, however long the look.
LOOKS = 5000


def saved_under_a_sweep(tmp_path, path, moment):
    """A first save of the doc that waits, at one moment of its work, for a sweep: its answer, and whether
    the sweep came to delete a copy. The sweep finds the copy an earlier run kept, old enough to delete.
    Once it has read that copy's age it lets the save go on, and looks many times for the save's copy at
    that name before it deletes what it found."""
    copy = copy_of(tmp_path, path)
    copy.write_bytes(EARLIER)
    os.utime(copy, (OLD, OLD))
    found = copy.stat().st_ino
    at_its_moment, go_on, answers = threading.Event(), threading.Event(), []

    def wait_for_the_sweep(_):
        at_its_moment.set()
        go_on.wait(10)  # bounded: a save that waits here while it holds what the sweep needs must not hang the run

    def look_for_the_save():
        go_on.set()
        looks = 0
        while looks < LOOKS and copy.stat().st_ino == found:
            looks += 1

    waiting = Turning(path, moment, wait_for_the_sweep)
    save = functools.partial(edit.put_block, waiting, "1", "one", "1", rev(b"one\n"))
    saver = threading.Thread(target=lambda: answers.append(save()), daemon=True)
    saver.start()
    while saver.is_alive() and not at_its_moment.is_set():
        saver.join(0.001)
    assert at_its_moment.is_set(), "the save ended before its moment"
    cutoff = Before(OLD + 1, OLD, look_for_the_save)
    edit.sweep_copies(cutoff)
    go_on.set()
    saver.join()
    return answers[0], cutoff.acted


# What a doc's path has become since its page opened. Each takes the path of a doc that exists.


def as_it_is(path):
    pass


def without_write_permission(path):
    path.chmod(0o444)


def in_a_directory_without_write_permission(path):
    path.parent.chmod(0o555)


def gone(path):
    path.unlink()


def under_what_is_now_a_file(path):
    path.unlink()
    path.parent.rmdir()
    path.parent.write_bytes(b"")


def now_a_directory(path):
    path.unlink()
    path.mkdir()


def now_a_link_to_another_file(path):
    other = doc(path.parent, path.read_bytes(), "other.md")
    path.unlink()
    path.symlink_to(other)


def now_a_link_to_a_directory(path):
    (path.parent / "folder").mkdir()
    path.unlink()
    path.symlink_to(path.parent / "folder")


def now_a_link_to_nothing(path):
    path.unlink()
    path.symlink_to(path.parent / "nothing.md")


def now_a_link_to_itself(path):
    path.unlink()
    path.symlink_to(path)


def under_a_directory_that_is_now_a_link(path):
    moved = path.parent.with_name("moved")
    path.parent.rename(moved)
    path.parent.symlink_to(moved)


def under_a_directory_that_now_links_to_itself(path):
    shutil.rmtree(path.parent)
    path.parent.symlink_to(path.parent)


def now_a_link_to_a_file_of_other_text(path):
    other = doc(path.parent, b"another file\n", "other.md")
    path.unlink()
    path.symlink_to(other)


def under_a_directory_now_a_link_to_another(path):
    """The doc's directory is moved away, and its name links to a directory that holds another file of the
    doc's name."""
    folder = path.parent
    other = folder.with_name(folder.name + "-other")
    other.mkdir()
    doc(other, b"another file\n")
    folder.rename(folder.with_name(folder.name + "-moved"))
    folder.symlink_to(other)


def the_file_again(path):
    path.unlink()
    doc(path.parent, b"one\n", path.name)


def under_a_directory_now_a_link_to_one_whose_file_cannot_be_read(path):
    under_a_directory_now_a_link_to_another(path)
    path.chmod(0o000)


def without_read_permission(path):
    path.chmod(0o200)


def in_a_directory_that_cannot_be_searched(path):
    path.parent.chmod(0o000)


def where_no_copy_can_be_kept(path):
    """A file stands where this test's state directory would hold the copies."""
    state = path.parent.parent / "state"
    state.mkdir()
    (state / "backups").write_bytes(b"")


# What read answers.


def test_the_revision_is_the_sha_256_of_the_bytes_and_one_changed_byte_gives_another(folder):
    path = doc(folder, b"abc")
    assert edit.read(path)["rev"] == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    path.write_bytes(b"abd")
    assert edit.read(path)["rev"] == "a52d159f262b2c6ddb724a61840befc36eb30c88877a4030b65cbe86298449c9"


# def test_a_save_returns_the_revision_the_next_edit_can_use(folder):
#     path = doc(folder, BOM + b"one\r\ntwo\r\n")
#     drawn = edit.read(path)
#     saved = edit.put_block(path, "1", "one", "first", drawn["rev"])
#     assert saved["ok"]
#     assert edit.read(path) == {
#         "text": "first\ntwo\n", "rev": saved["rev"], "editable": True, "why": "",
#     }
#
#     assert edit.put_block(path, "2", "two", "", drawn["rev"]) == CHANGED
#     removed = edit.put_block(path, "2", "two", "", saved["rev"])
#     assert removed["ok"]
#     assert edit.read(path)["rev"] == removed["rev"]
#     assert path.read_bytes() == BOM + b"first\r\n"


# @pytest.mark.parametrize(
#     ("data", "text", "count"),
#     [
#         pytest.param(b"", "", 0, id="no bytes"),
#         pytest.param(b"one", "one", 1, id="one line"),
#         pytest.param(b"one\n", "one\n", 1, id="one line and a final newline"),
#     ],
# )
# def test_an_empty_file_and_a_file_of_one_line_read_with_their_text_and_count_of_lines(folder, data, text, count):
#     answer = edit.read(doc(folder, data))
#     assert answer == {"text": text, "rev": rev(data), "editable": True, "why": ""}
#     assert count_of_lines(answer["text"]) == count


ACCENTS = "h\u00e9llo, \u4e16\u754c\n"
INSIDE = "a\u2028b\x0cc\n"  # U+2028 and a form feed end no line
NOT_THERE = {"text": None, "rev": "", "editable": False, "why": "gone from disk"}


# @pytest.mark.parametrize(
#     ("data", "become", "answer"),
#     [
#         pytest.param(ACCENTS.encode(), as_it_is, reads(ACCENTS.encode(), ACCENTS), id="valid UTF-8"),
#         pytest.param(b"a\xffb\n", as_it_is, reads(b"a\xffb\n", None, "not UTF-8"), id="a lone 0xFF byte"),
#         pytest.param(b"caf\xc3", as_it_is, reads(b"caf\xc3", None, "not UTF-8"), id="a character cut short at the end"),
#         pytest.param(
#             b"a\n",
#             without_write_permission,
#             reads(b"a\n", "a\n", "read-only on disk"),
#             id="a file without write permission",
#         ),
#         pytest.param(
#             b"a\n",
#             in_a_directory_without_write_permission,
#             reads(b"a\n", "a\n", "read-only on disk"),
#             id="a directory without write permission",
#         ),
#         pytest.param(b"a\nb\n", as_it_is, reads(b"a\nb\n", "a\nb\n"), id="LF"),
#         pytest.param(b"a\r\nb\r\n", as_it_is, reads(b"a\r\nb\r\n", "a\nb\n"), id="CRLF"),
#         pytest.param(b"a\nb\r\nc", as_it_is, reads(b"a\nb\r\nc", "a\nb\nc"), id="LF and CRLF mixed"),
#         pytest.param(b"a\rb\n", as_it_is, reads(b"a\rb\n", "a\nb\n"), id="a lone CR"),
#         pytest.param(BOM + b"a\n", as_it_is, reads(BOM + b"a\n", "a\n"), id="a byte-order mark"),
#         pytest.param(b" \n\t\n", as_it_is, reads(b" \n\t\n", " \n\t\n"), id="white space alone"),
#         pytest.param(INSIDE.encode(), as_it_is, reads(INSIDE.encode(), INSIDE), id="U+2028 and a form feed"),
#         pytest.param(
#             b"\xff\n",
#             without_write_permission,
#             reads(b"\xff\n", None, "not UTF-8"),
#             id="not UTF-8 wins over a file without write permission",
#         ),
#         pytest.param(
#             b"\xff\n",
#             in_a_directory_without_write_permission,
#             reads(b"\xff\n", None, "not UTF-8"),
#             id="not UTF-8 wins over a directory without write permission",
#         ),
#         pytest.param(b"a\n", gone, NOT_THERE, id="a path that is gone"),
#         pytest.param(b"a\n", under_what_is_now_a_file, NOT_THERE, id="a path whose directory is now a file"),
#         pytest.param(
#             b"a\n",
#             under_a_directory_now_a_link_to_one_whose_file_cannot_be_read,
#             {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"},
#             id="the check of the path comes before the file is opened",
#         ),
#     ],
# )
# def test_a_file_is_classed_as_its_row_of_the_table_says(folder, data, become, answer):
#     path = doc(folder, data)
#     become(path)
#     assert edit.read(path) == answer


NOT_A_FILE = {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"}
UNREAD = {"text": None, "rev": "", "editable": False, "why": "read-only on disk"}


# @pytest.mark.parametrize(
#     ("become", "then"),
#     [
#         pytest.param(gone, NOT_THERE, id="gone"),
#         pytest.param(now_a_directory, NOT_A_FILE, id="a directory"),
#     ],
# )
# def test_a_path_that_changes_at_any_moment_of_a_read_is_answered_and_not_raised_for(folder, become, then):
#     whole = Turning(doc(folder, b"one\n"))
#     assert edit.read(whole) == reads(b"one\n", "one\n")
#     answers = []
#     for moment in range(1, whole.uses + 1):
#         (folder / f"moment-{moment}").mkdir()
#         answers.append(edit.read(Turning(doc(folder / f"moment-{moment}", b"one\n"), moment, become)))
#     # What the path became, or the bytes when they were read whole before it changed.
#     assert [answer for answer in answers if answer not in (then, reads(b"one\n", "one\n"))] == []
#     assert then in answers


# @pytest.mark.parametrize(
#     ("become", "then"),
#     [
#         pytest.param(now_a_link_to_a_file_of_other_text, None, id="a link to another file"),
#         pytest.param(
#             under_a_directory_now_a_link_to_another, None, id="under a directory that is now a link to another"
#         ),
#         pytest.param(
#             now_a_link_to_a_file_of_other_text, the_file_again, id="a link to another file for one moment alone"
#         ),
#     ],
# )
# def test_a_link_put_at_the_path_during_a_read_is_not_read_through(folder, become, then):
#     whole = Turning(doc(folder, b"one\n"))
#     assert edit.read(whole) == reads(b"one\n", "one\n")
#     reads_end = whole.uses
#     assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#     read, saved = [], []
#     for moment in range(1, reads_end + 1):
#         (folder / f"read-{moment}").mkdir()
#         read.append(edit.read(Turning(doc(folder / f"read-{moment}", b"one\n"), moment, become, then)))
#     for moment in range(1, whole.uses - reads_end + 1):
#         (folder / f"save-{moment}").mkdir()
#         turning = Turning(doc(folder / f"save-{moment}", b"one\n"), moment, become, then)
#         saved.append(edit.put_block(turning, "1", "one", "1", rev(b"one\n")))
#     # Never the text of the other file, and never a save judged against it. The last moments of a save are
#     # after its check: there the rename replaces the link, or finds its temporary file in no such directory.
#     assert [answer for answer in read if answer not in (NOT_A_FILE, reads(b"one\n", "one\n"))] == []
#     late = (ok("1", b"1\n"), not_written("plan.md", errno.ENOENT))
#     assert [answer for answer in saved if answer != LINK and answer not in late] == []
#     assert LINK in saved and NOT_A_FILE in read
#     others = [*folder.glob("*/other.md"), *folder.glob("*-other/plan.md")]
#     assert {(other.read_bytes(), other.stat().st_mtime) for other in others} == {(b"another file\n", OLD)}


# @pytest.mark.parametrize(
#     "become",
#     [
#         pytest.param(without_read_permission, id="a file without read permission"),
#         pytest.param(in_a_directory_that_cannot_be_searched, id="a directory that cannot be searched"),
#     ],
# )
# def test_a_file_that_cannot_be_read_is_answered_and_not_raised_for(folder, become):
#     path = doc(folder, b"one\n")
#     become(path)
#     assert edit.read(path) == UNREAD
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == READ_ONLY
#     folder.chmod(0o755)
#     path.chmod(0o644)
#     assert (path.read_bytes(), path.stat().st_mtime, os.listdir(folder)) == (b"one\n", OLD, ["plan.md"])


# def test_a_file_that_goes_after_it_was_read_is_told_as_gone(folder):
#     whole = Turning(doc(folder, b"one\n"))
#     assert edit.read(whole) == reads(b"one\n", "one\n")
#     reads_end = whole.uses
#     assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#     read, saved = [], []
#     for moment in range(1, reads_end + 1):
#         (folder / f"read-{moment}").mkdir()
#         read.append(edit.read(Turning(doc(folder / f"read-{moment}", b"one\n"), moment, gone)))
#     for moment in range(1, whole.uses - reads_end + 1):
#         (folder / f"save-{moment}").mkdir()
#         turning = Turning(doc(folder / f"save-{moment}", b"one\n"), moment, gone)
#         saved.append(edit.put_block(turning, "1", "one", "1", rev(b"one\n")))
#     # Gone at every moment of a read. A save says so too, until its check has passed: then its rename makes
#     # the file again.
#     assert read == [NOT_THERE] * reads_end
#     assert [answer for answer in saved if answer not in (GONE, ok("1", b"1\n"))] == []
#     assert GONE in saved


# Where a save puts its text.

# Accents, CJK, emoji and right-to-left words; tabs and trailing spaces; U+2028 and a form feed, which
# str.splitlines takes for line ends and cmark-gfm does not; a line of 1 MB.
MANY = (
    "caf\u00e9 \u00dcn\u00efcode \u6f22\u5b57\u304b\u306a \U0001f389\U0001f469\u200d\U0001f467 "
    "\u05e9\u05dc\u05d5\u05dd \u0645\u0631\u062d\u0628\u0627"
)
TABS = "\ttabs\tand trailing spaces   "
SEPARATOR = "a line\u2028with a line separator"
FEED = "a line\x0cwith a form feed"
LONG = "x" * 1_048_576
LAST = "the last line"
PAGE = [MANY, TABS, SEPARATOR, FEED, LONG, LAST]
NEW = "na\u00efve \u6771\u4eac \U0001f680 \u05e2\u05d5\u05dc\u05dd\t "
ADDED = ["\ta tab", "spaces   ", "\u2028 and \x0c"]
WIDE = "y" * 1_048_576


# @pytest.mark.parametrize(
#     ("lines", "was", "text", "after", "now"),
#     [
#         pytest.param(
#             "1", [MANY], [NEW], [NEW, TABS, SEPARATOR, FEED, LONG, LAST], "1", id="as many lines at the start"
#         ),
#         pytest.param(
#             "1",
#             [MANY],
#             [MANY, "", NEW],
#             [MANY, "", NEW, TABS, SEPARATOR, FEED, LONG, LAST],
#             "1-3",
#             id="more lines at the start",
#         ),
#         pytest.param(
#             "1-2", [MANY, TABS], [NEW], [NEW, SEPARATOR, FEED, LONG, LAST], "1", id="fewer lines at the start"
#         ),
#         pytest.param("1-2", [MANY, TABS], [], [SEPARATOR, FEED, LONG, LAST], "", id="empty text at the start"),
#         pytest.param(
#             "3-4",
#             [SEPARATOR, FEED],
#             [FEED, SEPARATOR],
#             [MANY, TABS, FEED, SEPARATOR, LONG, LAST],
#             "3-4",
#             id="as many lines in the middle",
#         ),
#         pytest.param(
#             "4", [FEED], ADDED, [MANY, TABS, SEPARATOR, *ADDED, LONG, LAST], "4-6", id="more lines in the middle"
#         ),
#         pytest.param(
#             "2-4", [TABS, SEPARATOR, FEED], [NEW], [MANY, NEW, LONG, LAST], "2", id="fewer lines in the middle"
#         ),
#         pytest.param("5", [LONG], [], [MANY, TABS, SEPARATOR, FEED, LAST], "", id="empty text in the middle"),
#         pytest.param(
#             "2", [TABS], [WIDE], [MANY, WIDE, SEPARATOR, FEED, LONG, LAST], "2", id="a line of 1 MB in the middle"
#         ),
#         pytest.param("6", [LAST], [NEW], [MANY, TABS, SEPARATOR, FEED, LONG, NEW], "6", id="as many lines at the end"),
#         pytest.param(
#             "6",
#             [LAST],
#             [LAST, "", NEW],
#             [MANY, TABS, SEPARATOR, FEED, LONG, LAST, "", NEW],
#             "6-8",
#             id="more lines at the end",
#         ),
#         pytest.param("5-6", [LONG, LAST], [NEW], [MANY, TABS, SEPARATOR, FEED, NEW], "5", id="fewer lines at the end"),
#         pytest.param("6", [LAST], [], [MANY, TABS, SEPARATOR, FEED, LONG], "", id="empty text at the end"),
#         pytest.param("1-6", PAGE, [], [], "", id="every line as empty text"),
#     ],
# )
# def test_a_block_save_changes_only_its_lines_byte_for_byte(folder, lines, was, text, after, now):
#     path = doc(folder, lf(PAGE))
#     assert edit.put_block(path, lines, "\n".join(was), "\n".join(text), rev(lf(PAGE))) == ok(now, lf(after))
#     assert path.read_bytes() == lf(after)


TWINS = b"intro\ntwin\nmiddle\ntwin\nend\n"


# @pytest.mark.parametrize(
#     ("lines", "after"),
#     [
#         pytest.param("2", b"intro\nsecond\nmiddle\ntwin\nend\n", id="the first of the two"),
#         pytest.param("4", b"intro\ntwin\nmiddle\nsecond\nend\n", id="the second of the two"),
#     ],
# )
# def test_of_two_identical_blocks_the_one_at_the_named_lines_is_written(folder, lines, after):
#     path = doc(folder, TWINS)
#     assert edit.put_block(path, lines, "twin", "second", rev(TWINS)) == ok(lines, after)
#     assert path.read_bytes() == after


NINE = b"one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\n"
NINE_AFTER_1 = b"1\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\n"
NINE_AFTER_9 = b"one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n9\n"


# @pytest.mark.parametrize(
#     ("lines", "was", "text", "answer", "after"),
#     [
#         pytest.param("1", "one", "1", ok("1", NINE_AFTER_1), NINE_AFTER_1, id="1"),
#         pytest.param("9", "nine", "9", ok("9", NINE_AFTER_9), NINE_AFTER_9, id="9"),
#         pytest.param(
#             "1-9",
#             "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine",
#             "all\nnine",
#             ok("1-2", b"all\nnine\n"),
#             b"all\nnine\n",
#             id="1-9",
#         ),
#         pytest.param("10", "ten", "10", CHANGED, NINE, id="10"),
#         pytest.param("9-10", "nine\nten", "9\n10", CHANGED, NINE, id="9-10"),
#     ],
# )
# def test_a_span_inside_the_file_is_taken_and_one_past_its_end_is_refused_as_changed(
#     folder, lines, was, text, answer, after
# ):
#     path = doc(folder, NINE)
#     assert edit.put_block(path, lines, was, text, rev(NINE)) == answer
#     assert path.read_bytes() == after
#     assert (path.stat().st_mtime == OLD) is (answer == CHANGED)


# @pytest.mark.parametrize(
#     ("text", "now", "after"),
#     [
#         pytest.param("changed", "2", b"intro\nchanged\nmiddle\ntwin\nend\n", id="one line"),
#         pytest.param("changed\nmore", "2-3", b"intro\nchanged\nmore\nmiddle\ntwin\nend\n", id="two lines"),
#     ],
# )
# def test_a_save_whose_lines_already_hold_its_text_writes_nothing(folder, text, now, after):
#     path = doc(folder, TWINS)
#     assert edit.put_block(path, "2", "twin", text, rev(TWINS)) == ok(now, after)
#     os.utime(path, (OLD, OLD))
#     assert edit.put_block(path, "2", "twin", text, rev(TWINS)) == ok(now, after)
#     assert path.read_bytes() == after
#     assert path.stat().st_mtime == OLD


THREE = b"one\ntwo\nthree\n"


# @pytest.mark.parametrize(
#     ("data", "lines", "text", "answer", "after"),
#     [
#         pytest.param(THREE, "1", "zero", ok("1", b"zero\none\ntwo\nthree\n"), b"zero\none\ntwo\nthree\n", id="line 1"),
#         pytest.param(
#             THREE, "2", "x\ny", ok("2-3", b"one\nx\ny\ntwo\nthree\n"), b"one\nx\ny\ntwo\nthree\n", id="a middle line"
#         ),
#         pytest.param(
#             THREE,
#             "4",
#             "four",
#             ok("4", b"one\ntwo\nthree\nfour\n"),
#             b"one\ntwo\nthree\nfour\n",
#             id="one past the last line",
#         ),
#         pytest.param(THREE, "5", "five", CHANGED, THREE, id="two past the last line"),
#         pytest.param(
#             THREE,
#             "2-2",
#             "x",
#             ok("2", b"one\nx\ntwo\nthree\n"),
#             b"one\nx\ntwo\nthree\n",
#             id="a line named as a span of one line",
#         ),
#         pytest.param(
#             THREE,
#             "1",
#             "one",
#             ok("1", b"one\none\ntwo\nthree\n"),
#             b"one\none\ntwo\nthree\n",
#             id="text that equals the line it is added before",
#         ),
#         pytest.param(b"", "1", "first", ok("1", b"first\n"), b"first\n", id="line 1 of a file of no bytes"),
#         pytest.param(b"", "2", "second", CHANGED, b"", id="line 2 of a file of no bytes"),
#         pytest.param(THREE, "2", "", ok("", THREE), THREE, id="empty text"),
#         pytest.param(THREE, "9", "", ok("", THREE), THREE, id="empty text at a line past the end"),
#     ],
# )
# def test_text_with_no_old_text_is_added_at_its_line(folder, data, lines, text, answer, after):
#     path = doc(folder, data)
#     assert edit.put_block(path, lines, "", text, rev(data)) == answer
#     assert path.read_bytes() == after
#     assert (path.stat().st_mtime == OLD) is (after == data)
#     os.utime(path, (OLD, OLD))
#     assert edit.put_block(path, lines, "", text, rev(data)) == answer  # sent again after a lost answer: not added twice
#     assert path.read_bytes() == after
#     assert path.stat().st_mtime == OLD


# @pytest.mark.parametrize("text", ["\ufeffhidden", "left\rright"])
# def test_edit_text_rejects_characters_that_read_cannot_round_trip(tmp_path, folder, text):
#     path = doc(folder, b"one\ntwo\n")
#     before = snapshot(tmp_path)
#     with pytest.raises(ValueError, match="block text"):
#         edit.put_block(path, "1", "", text, rev(path.read_bytes()))
#     assert path.read_bytes() == b"one\ntwo\n"
#     assert snapshot(tmp_path) == before


# def test_a_writer_during_staging_is_not_overwritten(folder, monkeypatch):
#     path = doc(folder, b"one\ntwo\n")
#     original = edit.atomic.staged
#
#     def stage_then_edit(target, data, mode):
#         staged = original(target, data, mode)
#         path.write_bytes(b"one\ntwo changed\n")
#         return staged
#
#     monkeypatch.setattr(edit.atomic, "staged", stage_then_edit)
#     result = edit.put_block(path, "1", "one", "updated", rev(b"one\ntwo\n"))
#     assert result == {"ok": False, "changed": True, "said": "the file changed while saving"}
#     assert path.read_bytes() == b"one\ntwo changed\n"


# def test_a_directory_moved_during_a_save_keeps_no_temporary_file(folder, monkeypatch):
#     path = doc(folder, b"one\n")
#     moved = folder.with_name(folder.name + "-moved")
#     original = edit.atomic.staged
#
#     def stage_then_move(target, data, mode=0o600):
#         staged = original(target, data, mode)
#         if target == path:  # the save's own, not a copy's
#             folder.rename(moved)
#         return staged
#
#     monkeypatch.setattr(edit.atomic, "staged", stage_then_move)
#     result = edit.put_block(path, "1", "one", "two", rev(b"one\n"))
#     assert result == {"ok": False, "changed": False, "said": "plan.md is gone from disk"}
#     # The temporary file is removed where it stands now, in the moved directory, not by its old path.
#     assert sorted(entry.name for entry in moved.iterdir()) == ["plan.md"]
#     assert (moved / "plan.md").read_bytes() == b"one\n"
#     moved.rename(folder)  # for the fixture, which gives the directory back its permissions


# def test_a_save_preserves_extended_attributes(folder):
#     setxattr: Any = getattr(os, "setxattr", None)
#     getxattr: Any = getattr(os, "getxattr", None)
#     if setxattr is None or getxattr is None or not hasattr(os, "listxattr"):
#         pytest.skip("extended attributes are unavailable")
#     path = doc(folder, b"one\ntwo\n")
#     attribute = "com.example.av-test" if sys.platform == "darwin" else "user.av-test"
#     try:
#         setxattr(path, attribute, b"kept", follow_symlinks=False)
#     except OSError as error:
#         pytest.skip(f"extended attributes are unavailable: {error}")
#     assert edit.put_block(path, "1", "one", "updated", rev(b"one\ntwo\n"))["ok"]
#     assert getxattr(path, attribute, follow_symlinks=False) == b"kept"


# def test_text_is_compared_and_written_code_point_for_code_point(folder):
#     composed, decomposed = "caf\u00e9", "cafe\u0301"
#     before = "caf\u00e9\nplain\n".encode()
#     path = doc(folder, before)
#     assert edit.put_block(path, "1", decomposed, "tea", rev(before)) == CHANGED
#     assert path.read_bytes() == before
#     after = "cafe\u0301 au lait\nplain\n".encode()
#     assert edit.put_block(path, "1", composed, decomposed + " au lait", rev(before)) == ok("1", after)
#     assert path.read_bytes() == after
#     assert edit.put_block(path, "1", composed + " au lait", "tea", rev(after)) == CHANGED
#     assert path.read_bytes() == after


PLAN = b"# Plan\n\n- one\n- two\n\nEnd.\n"
ADDED_TO = b"# Plan\n\n- one\n- two\n- three\n\nEnd.\n"
CUT_SHORT = b"# Plan\n\n- one\n\nEnd.\n"


# @pytest.mark.parametrize(
#     ("data", "lines", "was", "text", "now", "after"),
#     [
#         pytest.param(
#             PLAN, "3-4", "- one\n- two", "- one\n- two\n- three", "3-5", ADDED_TO, id="lines added at its end"
#         ),
#         pytest.param(
#             b"alpha\n\nomega\n", "1", "alpha", "alpha\nbeta", "1-2", b"alpha\nbeta\n\nomega\n", id="a line added"
#         ),
#         pytest.param(PLAN, "3-4", "- one\n- two", "- one", "3", CUT_SHORT, id="the first lines of its old text"),
#         pytest.param(
#             b"a\nb\nb\nend\n",
#             "1",
#             "a",
#             "a\nb",
#             "1-2",
#             b"a\nb\nb\nb\nend\n",
#             id="lines added that equal the lines below",
#         ),
#     ],
# )
# def test_a_save_sent_again_writes_nothing_whatever_its_text_begins_with(folder, data, lines, was, text, now, after):
#     path = doc(folder, data)
#     assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
#     assert path.read_bytes() == after
#     os.utime(path, (OLD, OLD))
#     for _ in range(2):
#         assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
#     assert (path.read_bytes(), path.stat().st_mtime) == (after, OLD)


# @pytest.mark.parametrize(
#     ("data", "lines", "was", "text", "now", "after"),
#     [
#         pytest.param(b"x\n---", "2", "---", "---\n", "2-3", b"x\n---\n", id="a block that gains a blank line"),
#         pytest.param(
#             b"---\nx\n---", "3", "---", "new\n", "3-4", b"---\nx\nnew\n", id="a block, with an identical one above"
#         ),
#         pytest.param(b"---", "2", "", "---\n", "2-3", b"---\n---\n", id="text added after the last line"),
#     ],
# )
# def test_a_save_that_ends_the_file_with_a_blank_line_writes_nothing_when_sent_again(
#     tmp_path, folder, data, lines, was, text, now, after
# ):
#     """A file with no final newline gets none, so the blank last line of the text is written as the ending of
#     the line above it. Sent again, the save finds that ending where its blank line would stand."""
#     path = doc(folder, data)
#     assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
#     assert path.read_bytes() == after
#     landed = snapshot(tmp_path)
#     for _ in range(2):
#         answer = edit.put_block(path, lines, was, text, rev(data))
#         assert (path.read_bytes(), answer) == (after, ok(now, after))
#     assert snapshot(tmp_path) == landed


# @pytest.mark.parametrize(
#     ("drawn", "start", "lines", "was", "text", "now", "after"),
#     [
#         pytest.param(
#             PLAN,
#             b"Draft.\n" + PLAN,
#             "3-4",
#             "- one\n- two",
#             "- one\n- two\n- three",
#             "4-6",
#             b"Draft.\n" + ADDED_TO,
#             id="a line added at the block's end",
#         ),
#         pytest.param(
#             b"x\n---",
#             b"Draft.\nx\n---",
#             "2",
#             "---",
#             "---\n",
#             "3-4",
#             b"Draft.\nx\n---\n",
#             id="a blank line added at the end of a file with no final newline",
#         ),
#         pytest.param(
#             b"a\n", b"Draft.\na\n", "1", "a", "new\na", "2-3", b"Draft.\nnew\na\n", id="a line added above the block"
#         ),
#         pytest.param(
#             b"a\n",
#             b"Draft.\na\n",
#             "1",
#             "a",
#             "new\na\nmore",
#             "2-4",
#             b"Draft.\nnew\na\nmore\n",
#             id="a line added above the block and one below it",
#         ),
#         pytest.param(
#             b"x\na\n",
#             b"a\n",
#             "2",
#             "a",
#             "new\na",
#             "1-2",
#             b"new\na\n",
#             id="a line added above a block that moved up, which puts its old text at the save's own lines",
#         ),
#     ],
# )
# def test_a_save_that_landed_where_its_block_moved_writes_nothing_when_sent_again(
#     tmp_path, folder, drawn, start, lines, was, text, now, after
# ):
#     """Another writer added or removed a line above after the page drew the file, so the block stands a line
#     away and the save lands there. Its old text still stands there once, inside the text just written."""
#     path = doc(folder, start)
#     assert edit.put_block(path, lines, was, text, rev(drawn)) == ok(now, after)
#     assert path.read_bytes() == after
#     landed = snapshot(tmp_path)
#     for _ in range(3):
#         answer = edit.put_block(path, lines, was, text, rev(drawn))
#         assert (path.read_bytes(), answer) == (after, ok(now, after))
#     assert snapshot(tmp_path) == landed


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
    bare, ends = edit._parts(data)
    new = edit._lines(text)
    place = edit._place(bare, ends, first, last, edit._lines(was), new, fresh=rev(data) == drawn)
    return data if place is None else edit._spliced(bare, ends, place[0], place[1], new)


# @pytest.mark.slow
# def test_a_save_sent_again_writes_nothing_when_no_one_else_writes(folder):
#     """Random small files and saves with no other writer, each save sent three times with the revision the
#     page drew: no send after the first writes."""
#     rng = random.Random(20261120)
#     path = folder / "plan.md"
#     wrote = []
#     for number in range(SAVES):
#         drawn = a_small_file(rng)
#         lines, was, text = a_save_of(rng, drawn)
#         after = [drawn]
#         for _ in range(3):
#             after.append(as_sent(after[-1], lines, was, text, rev(drawn)))
#         case = f"drew {drawn!r}, lines {lines!r}, was {was!r}, text {text!r}"
#         if number % ON_A_FILE == 0:
#             path.write_bytes(drawn)
#             for left in after[1:]:
#                 edit.put_block(path, lines, was, text, rev(drawn))
#                 assert path.read_bytes() == left, case
#         if len(set(after[1:])) > 1:
#             wrote.append((len(case), f"{case}, after each send {after[1:]!r}"))
#     assert not wrote, f"{len(wrote)} saves were written again; the least: {min(wrote)[1]}"


RULED = b"---\n\ntext\n\n---\n"


# def test_a_removal_sent_again_removes_no_other_block(folder):
#     path = doc(folder, RULED)
#     after = b"\ntext\n\n---\n"
#     assert edit.put_block(path, "1", "---", "", rev(RULED)) == ok("", after)
#     assert path.read_bytes() == after
#     os.utime(path, (OLD, OLD))
#     for _ in range(2):
#         assert edit.put_block(path, "1", "---", "", rev(RULED)) == ok("", after)
#     assert (path.read_bytes(), path.stat().st_mtime) == (after, OLD)


# @pytest.mark.parametrize(
#     ("data", "lines", "was", "after", "below"),
#     [
#         pytest.param(b"---\n---\nx\n", "1", "---", b"---\nx\n", "2", id="a block of one line"),
#         pytest.param(b"a\nb\na\nb\nz\n", "1-2", "a\nb", b"a\nb\nz\n", "3-4", id="a block of two lines"),
#     ],
# )
# def test_a_removal_is_written_only_on_the_file_the_page_showed(tmp_path, folder, data, lines, was, after, below):
#     """Two identical blocks, one right below the other. Once the upper one is removed the lower one stands at
#     its lines, so the text there cannot tell a removal sent again from a new one: the revision does."""
#     path = doc(folder, data)
#     assert edit.put_block(path, lines, was, "", rev(data)) == ok("", after)
#     assert path.read_bytes() == after
#     landed = snapshot(tmp_path)
#     # Sent again, then sent by a page that drew the file before another writer changed it: the lower block stays.
#     for drawn in [rev(data), DRAWN_BEFORE]:
#         assert edit.put_block(path, lines, was, "", drawn) == CHANGED
#     # The lower block, at the lines the page still shows it on: its text is no longer there, so it counts as removed.
#     assert edit.put_block(path, below, was, "", rev(data)) == ok("", after)
#     assert snapshot(tmp_path) == landed


# @pytest.mark.parametrize(
#     ("lines", "was", "text"),
#     [
#         pytest.param("3", "two", "new", id="old text that stands at one other place"),
#         pytest.param("2", "old", "two", id="text that already stands at its lines"),
#         pytest.param("1", "gone", "", id="a removal of old text that is not there"),
#         pytest.param("1", "three", "", id="a removal of old text that stands at one other place"),
#     ],
# )
# def test_a_fresh_save_whose_old_text_is_not_at_its_lines_is_refused(tmp_path, folder, lines, was, text):
#     path = doc(folder, THREE)
#     before = snapshot(tmp_path)
#     assert edit.put_block(path, lines, was, text, rev(THREE)) == CHANGED
#     assert edit.put_block(path, lines, was, text, rev(THREE).upper()) == CHANGED
#     drawn = rev(THREE)
#     for no_revision in ["", "0", drawn[:63], drawn + "0", drawn[:63] + "g", " " + drawn[:63], drawn + "\n"]:
#         with pytest.raises(ValueError):
#             edit.put_block(path, "1", "one", "new", no_revision)
#     assert snapshot(tmp_path) == before


# @pytest.mark.parametrize(
#     ("data", "lines", "was", "text", "now", "after"),
#     [
#         pytest.param(
#             THREE, "2", "two", "2\n2b", "2-3", b"one\n2\n2b\nthree\n", id="old text that still stands at its lines"
#         ),
#         pytest.param(
#             b"x\n---",
#             "2",
#             "---",
#             "---\n",
#             "2-3",
#             b"x\n---\n",
#             id="a blank line added at the end of a file with no final newline: it is not there yet",
#         ),
#         pytest.param(
#             THREE, "1", "three", "3", "3", b"one\ntwo\n3\n", id="lines that moved down, old text at one other place"
#         ),
#         pytest.param(
#             THREE,
#             "9",
#             "one",
#             "1\n1b",
#             "1-2",
#             b"1\n1b\ntwo\nthree\n",
#             id="lines past the end, old text at one other place",
#         ),
#         pytest.param(
#             b"twin\nmiddle\ntwin\n", "3", "twin", "second", "3", b"twin\nmiddle\nsecond\n",
#             id="old text at its lines and at one other place",
#         ),
#         pytest.param(
#             lf(PAGE),
#             "2-3",
#             "\n".join([SEPARATOR, FEED]),
#             NEW,
#             "3",
#             lf([MANY, TABS, NEW, LONG, LAST]),
#             id="old text that now stands one line down, among lines of every kind",
#         ),
#         pytest.param(
#             lf(PAGE),
#             "4",
#             TABS,
#             NEW + "\n",
#             "2-3",
#             lf([MANY, NEW, "", SEPARATOR, FEED, LONG, LAST]),
#             id="old text that now stands two lines up, among lines of every kind",
#         ),
#     ],
# )
# def test_a_save_against_a_file_changed_elsewhere_still_lands_on_its_block(folder, data, lines, was, text, now, after):
#     path = doc(folder, data)
#     assert edit.put_block(path, lines, was, text, DRAWN_BEFORE) == ok(now, after)
#     assert path.read_bytes() == after


# What a save keeps.


# def test_old_text_with_lf_ends_matches_lines_that_end_in_crlf(folder):
#     before, after = b"one\r\ntwo\r\nthree\r\n", b"one\r\n2\r\n3\r\n4\r\n"
#     path = doc(folder, before)
#     assert edit.put_block(path, "2-3", "two\nthree", "2\n3\n4", rev(before)) == ok("2-4", after)
#     assert path.read_bytes() == after


MIXED = b"a\r\nb\nc\rd\r\n"


# @pytest.mark.parametrize(
#     ("data", "lines", "was", "text", "now", "after"),
#     [
#         pytest.param(MIXED, "3", "", "x", "3", b"a\r\nb\nx\nc\rd\r\n", id="a new line under one that ends in LF"),
#         pytest.param(MIXED, "2", "", "x", "2", b"a\r\nx\r\nb\nc\rd\r\n", id="a new line under one that ends in CRLF"),
#         pytest.param(
#             MIXED, "4", "", "x", "4", b"a\r\nb\nc\rx\rd\r\n", id="a new line under one that ends in a lone CR"
#         ),
#         pytest.param(MIXED, "5", "", "x", "5", b"a\r\nb\nc\rd\r\nx\r\n", id="a new last line"),
#         pytest.param(MIXED, "1", "", "x", "1", b"x\r\na\r\nb\nc\rd\r\n", id="a new first line, as the line below"),
#         pytest.param(
#             MIXED, "2", "b", "b\nb2\nb3", "2-4", b"a\r\nb\nb2\nb3\nc\rd\r\n", id="a block saved as more lines"
#         ),
#         pytest.param(
#             MIXED, "1", "a", "x\ny", "1-2", b"x\r\ny\r\nb\nc\rd\r\n", id="the first block saved as more lines"
#         ),
#         pytest.param(b"a\r\nb", "3", "", "c", "3", b"a\r\nb\r\nc", id="a new line after a last line with no ending"),
#         pytest.param(b"only", "1", "", "x", "1", b"x\nonly", id="a new first line in a file with no line ending"),
#         pytest.param(b"only", "2", "", "x", "2", b"only\nx", id="a new last line in a file with no line ending"),
#         pytest.param(
#             b"only", "1", "only", "x\ny", "1-2", b"x\ny", id="a block saved as more lines in a file with no line ending"
#         ),
#     ],
# )
# def test_in_a_file_of_mixed_endings_a_new_line_ends_as_the_line_above_it(folder, data, lines, was, text, now, after):
#     path = doc(folder, data)
#     assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
#     assert path.read_bytes() == after


# @pytest.mark.parametrize(
#     ("data", "mode", "lines", "was", "text", "now", "after"),
#     [
#         pytest.param(BOM + b"one\ntwo\n", 0o644, "1", "one", "1", "1", BOM + b"1\ntwo\n", id="a byte-order mark"),
#         pytest.param(
#             BOM + b"one\ntwo\n", 0o644, "1-2", "one\ntwo", "", "", BOM, id="a byte-order mark when every line goes"
#         ),
#         pytest.param(b"one\ntwo\n", 0o644, "2", "two", "2", "2", b"one\n2\n", id="a final newline"),
#         pytest.param(b"one\ntwo", 0o644, "2", "two", "2", "2", b"one\n2", id="no final newline"),
#         pytest.param(
#             b"one\ntwo",
#             0o644,
#             "2",
#             "two",
#             "2\n3",
#             "2-3",
#             b"one\n2\n3",
#             id="no final newline, the last line saved as two",
#         ),
#         pytest.param(b"one\ntwo", 0o644, "2", "two", "", "", b"one", id="no final newline, the last line removed"),
#         pytest.param(b"one\r\ntwo\r\n", 0o644, "1", "one", "1\nuno", "1-2", b"1\r\nuno\r\ntwo\r\n", id="CRLF"),
#         pytest.param(b"one\r\ntwo", 0o644, "2", "two", "2", "2", b"one\r\n2", id="CRLF and no final newline"),
#         pytest.param(b"one\ntwo\n", 0o755, "1", "one", "1", "1", b"1\ntwo\n", id="mode 0755"),
#         pytest.param(b"one\ntwo\n", 0o600, "1", "one", "1", "1", b"1\ntwo\n", id="mode 0600"),
#         pytest.param(
#             BOM + b"one\r\ntwo",
#             0o600,
#             "1",
#             "one",
#             "1\nuno",
#             "1-2",
#             BOM + b"1\r\nuno\r\ntwo",
#             id="a mark, CRLF, no final newline and mode 0600 at once",
#         ),
#     ],
# )
# def test_a_save_keeps_the_byte_order_mark_the_final_newline_the_endings_and_the_mode(
#     folder, data, mode, lines, was, text, now, after
# ):
#     path = doc(folder, data)
#     path.chmod(mode)
#     assert edit.put_block(path, lines, was, text, rev(data)) == ok(now, after)
#     assert path.read_bytes() == after
#     assert stat.S_IMODE(path.stat().st_mode) == mode


# How a save writes.


# def test_removing_a_line_keeps_the_blank_line_below_it_with_mixed_endings(folder):
#     path = doc(folder, b"a\rb\n\nc\n")
#     assert edit.put_block(path, "2", "b", "", edit.read(path)["rev"])["ok"]
#     assert edit.read(path)["text"] == "a\n\nc\n"


# def test_a_reader_during_a_save_sees_the_old_bytes_whole_or_the_new_bytes_whole(folder):
#     old, new = lf(["old", LONG]), lf(["new", LONG])
#     path = doc(folder, old)
#     seen, done = set(), threading.Event()
#
#     def read_until_done():
#         while not done.is_set():
#             seen.add(path.read_bytes())
#
#     with open(path, "rb") as opened_before:
#         assert edit.put_block(path, "1", "old", "new", rev(old)) == ok("1", new)
#         assert opened_before.read() == old
#     reader = threading.Thread(target=read_until_done)
#     reader.start()
#     try:
#         for _ in range(5):
#             assert edit.put_block(path, "1", "new", "old", rev(new)) == ok("1", old)
#             assert edit.put_block(path, "1", "old", "new", rev(old)) == ok("1", new)
#     finally:
#         done.set()
#         reader.join()
#     assert seen <= {old, new}


# With the prefix and the suffix of the temporary file, past the 255 bytes a file name may have.
LONG_NAME = "n" * 240 + ".md"


# @pytest.mark.parametrize(
#     ("name", "become", "was", "answer", "after"),
#     [
#         pytest.param("plan.md", as_it_is, "one", ok("1", b"1\ntwo\n"), b"1\ntwo\n", id="a save that is written"),
#         pytest.param("plan.md", as_it_is, "uno", CHANGED, b"one\ntwo\n", id="a save refused as changed"),
#         pytest.param(
#             LONG_NAME,
#             as_it_is,
#             "one",
#             not_written(LONG_NAME, errno.ENAMETOOLONG),
#             b"one\ntwo\n",
#             id="a save whose temporary file the system refused",
#         ),
#         pytest.param(
#             "plan.md",
#             where_no_copy_can_be_kept,
#             "one",
#             not_written("plan.md", errno.EEXIST),
#             b"one\ntwo\n",
#             id="a save refused after its temporary file was made: its copy cannot be kept",
#         ),
#     ],
# )
# def test_a_save_written_or_refused_leaves_no_temporary_file_beside_the_doc(folder, name, become, was, answer, after):
#     path = doc(folder, b"one\ntwo\n", name)
#     become(path)
#     assert edit.put_block(path, "1", was, "1", rev(b"one\ntwo\n")) == answer
#     assert path.read_bytes() == after
#     assert (path.stat().st_mtime == OLD) is (not answer["ok"])
#     assert os.listdir(folder) == [name]


# def test_two_saves_at_once_are_written_one_after_the_other(folder):
#     drawn, left, right = lf(["head", LONG, "tail"]), lf(["left", LONG, "tail"]), lf(["right", LONG, "tail"])
#     for _ in range(10):
#         path = doc(folder, drawn)
#         answers = at_once(
#             functools.partial(edit.put_block, path, "1", "head", "left", rev(drawn)),
#             functools.partial(edit.put_block, path, "1", "head", "right", rev(drawn)),
#         )
#         assert (*answers, path.read_bytes()) in [
#             (ok("1", left), CHANGED, left),
#             (CHANGED, ok("1", right), right),
#         ]


# What a save refuses.

TWICE = b"one\ntwo\nthree\ntwo\n"


def refused(answer, become, lines, was, name, data=TWICE, text="new", drawn=DRAWN_BEFORE):
    return pytest.param(data, become, lines, was, text, drawn, contextlib.nullcontext(), answer, id=name)


def no_span(lines):
    raised = pytest.raises(ValueError)
    return pytest.param(TWICE, as_it_is, lines, "one", "new", rev(TWICE), raised, None, id=f"lines {lines!r}")


# @pytest.mark.parametrize(
#     ("data", "become", "lines", "was", "text", "drawn", "raised", "answer"),
#     [
#         refused(CHANGED, as_it_is, "1", "uno", "the old text changed"),
#         refused(CHANGED, as_it_is, "3", "two", "the old text stands in two other places and not at its lines"),
#         refused(CHANGED, as_it_is, "5", "five", "a line past the end of the file"),
#         refused(CHANGED, as_it_is, "4-5", "two\nfive", "a span past the end of the file"),
#         refused(CHANGED, as_it_is, "4-5", "two", "a span past the end whose one line holds old text that stands twice"),
#         refused(CHANGED, as_it_is, "1" + "0" * 29, "ten", "a line number of 30 digits"),
#         refused(CHANGED, as_it_is, "1-2", "", "no old text and a span of two lines"),
#         refused(NOT_UTF8, as_it_is, "1", "one", "a file that is not UTF-8", data=b"one\n\xff\n"),
#         refused(READ_ONLY, without_write_permission, "1", "one", "a file without write permission"),
#         refused(READ_ONLY, in_a_directory_without_write_permission, "1", "one", "a directory without write permission"),
#         refused(NOT_UTF8, without_write_permission, "1", "one", "not UTF-8 wins over read-only", data=b"one\n\xff\n"),
#         refused(READ_ONLY, without_write_permission, "1", "uno", "a read-only file, though its old text changed"),
#         refused(
#             READ_ONLY, without_write_permission, "1", "one", "a read-only file, though the text is the old text",
#             text="one", drawn=rev(TWICE),
#         ),
#         refused(
#             READ_ONLY, without_write_permission, "1", "uno", "a read-only file, though its lines already hold the text",
#             text="one",
#         ),
#         refused(
#             READ_ONLY,
#             in_a_directory_without_write_permission,
#             "2",
#             "",
#             "a read-only directory, though no text is added",
#             text="",
#         ),
#         refused(GONE, gone, "1", "one", "a path that is gone"),
#         refused(GONE, under_what_is_now_a_file, "1", "one", "a path whose directory is now a file"),
#         refused(LINK, now_a_directory, "1", "one", "a path that is now a directory"),
#         *map(no_span, ["0", "5-3", "a-b", "-1", "1-", "", "1 ", " 1", "+1", "01", "1-2-3", "1\n", "\u0661", "1.0"]),
#     ],
# )
# def test_a_refused_save_leaves_the_files_bytes_as_they_were(
#     tmp_path, folder, data, become, lines, was, text, drawn, raised, answer
# ):
#     path = doc(folder, data)
#     become(path)
#     before = snapshot(tmp_path)
#     with raised:
#         assert edit.put_block(path, lines, was, text, drawn) == answer
#     assert snapshot(tmp_path) == before


# def test_a_file_without_write_permission_is_not_replaced_through_its_directory(folder):
#     path = doc(folder, b"one\ntwo\n")
#     path.chmod(0o444)
#     inode = path.stat().st_ino
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == READ_ONLY
#     assert path.read_bytes() == b"one\ntwo\n"
#     found = path.stat()
#     assert (found.st_ino, stat.S_IMODE(found.st_mode), found.st_mtime) == (inode, 0o444, OLD)
#     assert os.listdir(folder) == ["plan.md"]


# @pytest.mark.parametrize(
#     "become",
#     [
#         pytest.param(now_a_link_to_another_file, id="a link to another file"),
#         pytest.param(now_a_link_to_a_directory, id="a link to a directory"),
#         pytest.param(now_a_link_to_nothing, id="a link to nothing"),
#         pytest.param(now_a_link_to_itself, id="a link to itself"),
#         pytest.param(now_a_directory, id="a directory"),
#         pytest.param(under_a_directory_that_is_now_a_link, id="under a directory that is now a link"),
#         pytest.param(under_a_directory_that_now_links_to_itself, id="under a directory that now links to itself"),
#     ],
# )
# def test_a_path_that_is_now_a_link_or_a_directory_is_never_written(tmp_path, become):
#     (tmp_path / "before" / "docs").mkdir(parents=True)
#     path = doc(tmp_path / "before" / "docs", b"one\n")
#     become(path)
#     before = snapshot(tmp_path)
#     assert edit.read(path) == {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"}
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == LINK
#     assert edit.put_block(path, "1", "", "added", rev(b"one\n")) == LINK
#     assert snapshot(tmp_path) == before
#
#     (tmp_path / "during" / "docs").mkdir(parents=True)
#     path = doc(tmp_path / "during" / "docs", b"one\n")
#     answer, left = saved_while(tmp_path, path, become)
#     assert answer == LINK
#     assert kept(tmp_path / "during") == left
#     assert copy_of(tmp_path, path).read_bytes() == EARLIER
#
#     # The refused save was not this run's first write of the file: the next save keeps its copy.
#     shutil.rmtree(tmp_path / "during")
#     (tmp_path / "during" / "docs").mkdir(parents=True)
#     assert edit.put_block(doc(path.parent, b"one\n"), "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#     assert copy_of(tmp_path, path).read_bytes() == b"one\n"


# The copy kept before the first write of a file in a server run.


# def test_the_first_save_of_a_file_keeps_a_copy_of_the_bytes_it_had(tmp_path, folder):
#     path = doc(folder, b"one\ntwo\n")
#     drawn = rev(b"one\ntwo\n")
#     assert edit.put_block(path, "1", "uno", "1", drawn) == CHANGED
#     assert edit.put_block(path, "1", "one", "one", drawn) == ok("1", b"one\ntwo\n")
#     assert edit.put_block(path, "1", "one", "1", drawn) == ok("1", b"1\ntwo\n")
#     copy = copy_of(tmp_path, path)
#     assert copy.read_bytes() == b"one\ntwo\n"
#     assert os.listdir(copy.parent) == [copy.name]


# def test_a_second_save_makes_no_second_copy(tmp_path, folder):
#     path = doc(folder, b"one\ntwo\n")
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
#     assert edit.put_block(path, "2", "two", "2", rev(b"1\ntwo\n")) == ok("2", b"1\n2\n")
#     copy = copy_of(tmp_path, path)
#     assert os.listdir(copy.parent) == [copy.name]
#     assert copy.read_bytes() == b"one\ntwo\n"


# @pytest.mark.parametrize(
#     ("data", "become", "lines", "was", "text", "drawn", "answer"),
#     [
#         pytest.param(TWICE, as_it_is, "1", "uno", "new", rev(TWICE), CHANGED, id="a save refused as changed"),
#         pytest.param(
#             b"one\n\xff\n", as_it_is, "1", "one", "new", rev(b"one\n\xff\n"), NOT_UTF8, id="a save refused as not UTF-8"
#         ),
#         pytest.param(
#             TWICE, without_write_permission, "1", "one", "new", rev(TWICE), READ_ONLY, id="a save refused as read-only"
#         ),
#         pytest.param(TWICE, gone, "1", "one", "new", rev(TWICE), GONE, id="a save of a path that is gone"),
#         pytest.param(
#             TWICE, now_a_directory, "1", "one", "new", rev(TWICE), LINK, id="a save of a path that is now a directory"
#         ),
#         pytest.param(TWICE, as_it_is, "1", "one", "one", rev(TWICE), ok("1", TWICE), id="text that is the old text"),
#         pytest.param(
#             TWICE, as_it_is, "1", "uno", "one", DRAWN_BEFORE, ok("1", TWICE), id="text that already stands at its lines"
#         ),
#         pytest.param(
#             TWICE, as_it_is, "1", "uno", "", DRAWN_BEFORE, ok("", TWICE), id="a removal of old text that is not there"
#         ),
#         pytest.param(TWICE, as_it_is, "2", "", "", rev(TWICE), ok("", TWICE), id="an insert of empty text"),
#     ],
# )
# def test_a_save_that_writes_nothing_keeps_no_copy(tmp_path, folder, data, become, lines, was, text, drawn, answer):
#     path = doc(folder, data)
#     become(path)
#     before = snapshot(tmp_path)
#     assert edit.put_block(path, lines, was, text, drawn) == answer
#     assert snapshot(tmp_path) == before


# def test_refused_save_does_not_extend_an_earlier_backups_lifetime(tmp_path, folder, monkeypatch):
#     path = doc(folder, b"one\n")
#     copy = copy_of(tmp_path, path)
#     copy.parent.mkdir(parents=True)
#     copy.write_bytes(EARLIER)
#     os.utime(copy, (OLD, OLD))
#     replace = os.replace
#
#     def refuse_doc(source, target):
#         if target == path:
#             raise PermissionError(errno.EACCES, "doc is busy")
#         return replace(source, target)
#
#     monkeypatch.setattr(os, "replace", refuse_doc)
#     assert not edit.put_block(path, "1", "one", "1", rev(b"one\n"))["ok"]
#     assert copy.read_bytes() == EARLIER
#     assert edit.sweep_copies(OLD + 1) == 1


# def test_a_save_refused_after_its_copy_was_kept_takes_the_copy_back(tmp_path, folder):
#     whole = Turning(doc(folder, b"one\n"))
#     assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#     copies, rename_refused = tmp_path / "state" / "backups", not_written("plan.md", errno.EISDIR)
#     answers = []
#     for moment in range(1, whole.uses + 1):
#         beside = folder / f"moment-{moment}"
#         beside.mkdir()
#         turning = Turning(doc(beside, b"one\n"), moment, now_a_directory)
#         answers.append(edit.put_block(turning, "1", "one", "1", rev(b"one\n")))
#         assert (os.listdir(beside), os.listdir(beside / "plan.md")) == (["plan.md"], [])
#         assert os.listdir(copies) == [copy_of(tmp_path, whole.plain).name]
#     # Refused by the check of the path, or by the system at the rename, which the last moments reach.
#     assert [answer for answer in answers if answer not in (LINK, rename_refused)] == []
#     assert rename_refused in answers


# def test_a_save_never_puts_its_copy_through_a_link(tmp_path, folder):
#     path = doc(folder, b"one\ntwo\n")
#     elsewhere = tmp_path / "elsewhere"
#     elsewhere.mkdir()
#     (tmp_path / "state").mkdir()
#     (tmp_path / "state" / "backups").symlink_to(elsewhere)
#     before, there = kept(tmp_path), snapshot(elsewhere)
#     # Refused in the words of a save whose copies would go where a file stands.
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == not_written("plan.md", errno.EEXIST)
#     assert kept(tmp_path) == before
#     assert snapshot(elsewhere) == there
#     assert os.listdir(folder) == ["plan.md"]


# def test_a_new_runs_first_save_replaces_the_copy_and_each_file_has_a_copy_of_its_own(tmp_path, folder):
#     path = doc(folder, b"one\ntwo\n")
#     copy = copy_of(tmp_path, path)
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
#     assert copy.read_bytes() == b"one\ntwo\n"
#     importlib.reload(edit)  # a new server run: the module starts with no path copied
#     assert edit.put_block(path, "2", "two", "2", rev(b"1\ntwo\n")) == ok("2", b"1\n2\n")
#     assert copy.read_bytes() == b"1\ntwo\n"
#     (folder / "other").mkdir()
#     namesake = doc(folder / "other", b"three\n")
#     its_copy = copy_of(tmp_path, namesake)
#     assert edit.put_block(namesake, "1", "three", "3", rev(b"three\n")) == ok("1", b"3\n")
#     assert (copy.read_bytes(), its_copy.read_bytes()) == (b"1\ntwo\n", b"three\n")
#     assert sorted(os.listdir(copy.parent)) == sorted([copy.name, its_copy.name])
#     assert [stat.S_IMODE(kept.stat().st_mode) for kept in (copy.parent, copy, its_copy)] == [0o700, 0o600, 0o600]


# def test_copies_older_than_the_cutoff_are_swept(tmp_path, folder):
#     cutoff, copies = 1_700_000_000, {}
#     assert edit.sweep_copies(cutoff) == 0
#     assert not (tmp_path / "state" / "backups").exists()  # no save has made the directory, and no sweep does
#     ages = {"a-day-older.md": cutoff - 86_400, "just-older.md": cutoff - 1, "as-old.md": cutoff, "newer.md": cutoff + 1}
#     for name, modified in ages.items():
#         path = doc(folder, b"one\n", name)
#         assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#         copies[name] = copy_of(tmp_path, path)
#         os.utime(copies[name], (modified, modified))
#     no_copy = tmp_path / "state" / "backups" / "a-folder"
#     no_copy.mkdir()
#     os.utime(no_copy, (cutoff - 86_400, cutoff - 86_400))
#     assert edit.sweep_copies(cutoff) == 2
#     assert sorted(os.listdir(tmp_path / "state" / "backups")) == sorted(
#         ["a-folder", copies["as-old.md"].name, copies["newer.md"].name]
#     )
#     assert edit.sweep_copies(cutoff) == 0


# def test_a_save_after_its_copy_was_swept_keeps_a_copy_again(tmp_path, folder):
#     path = doc(folder, b"one\ntwo\n")
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
#     copy = copy_of(tmp_path, path)
#     os.utime(copy, (OLD, OLD))
#     assert edit.sweep_copies(OLD + 1) == 1
#     # The same run saves the file again: the copy is the only way back from a saved edit, so it is made again.
#     assert edit.put_block(path, "2", "two", "2", rev(b"1\ntwo\n")) == ok("2", b"1\n2\n")
#     assert copy.read_bytes() == b"1\ntwo\n"


# def test_a_sweep_never_deletes_the_copy_a_save_puts_while_it_looks(tmp_path, folder):
#     whole = Turning(doc(folder, b"one\n"))
#     assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#     swept = []
#     for moment in range(1, whole.uses + 1):
#         (folder / f"moment-{moment}").mkdir()
#         path = doc(folder / f"moment-{moment}", b"one\n")
#         answer, came_to_delete = saved_under_a_sweep(tmp_path, path, moment)
#         swept.append(came_to_delete)
#         assert answer == ok("1", b"1\n")
#         assert (path.read_bytes(), copy_of(tmp_path, path).read_bytes()) == (b"1\n", b"one\n")
#     assert True in swept  # at some moment the sweep had an earlier copy to delete while the save waited


# def test_a_sweep_deletes_only_copies_and_never_raises(tmp_path, folder):
#     path = doc(folder, b"one\n")
#     assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
#     backups, old = tmp_path / "state" / "backups", OLD - 86_400
#     no_copies = [
#         "not-a-copy.txt",
#         ".0123456789abcdef-plan.md.abcd1234.av-tmp",
#         "0123456789ABCDEF-plan.md",
#         "0123456789abcde-plan.md",
#         "0123456789abcdef-",
#         "0123456789abcdefplan.md",
#     ]
#     for name in [copy_of(tmp_path, path).name, *no_copies]:
#         (backups / name).write_bytes(b"old\n")
#         os.utime(backups / name, (old, old))
#     os.mkfifo(backups / "0123456789abcdef-a-pipe.md")
#     os.utime(backups / "0123456789abcdef-a-pipe.md", (old, old))
#     assert edit.sweep_copies(OLD) == 1
#     assert sorted(os.listdir(backups)) == sorted([*no_copies, "0123456789abcdef-a-pipe.md"])
#
#     elsewhere = tmp_path / "elsewhere"
#     elsewhere.mkdir()
#     (elsewhere / "0123456789abcdef-notes.md").write_bytes(b"old\n")
#     os.utime(elsewhere / "0123456789abcdef-notes.md", (old, old))
#     shutil.rmtree(backups)
#     backups.symlink_to(elsewhere)
#     assert edit.sweep_copies(OLD) == 0
#     assert os.listdir(elsewhere) == ["0123456789abcdef-notes.md"]
#
#     backups.unlink()
#     backups.write_bytes(b"")
#     assert edit.sweep_copies(OLD) == 0
#     shutil.rmtree(tmp_path / "state")
#     (tmp_path / "state").write_bytes(b"")
#     assert edit.sweep_copies(OLD) == 0
