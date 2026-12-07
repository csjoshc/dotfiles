"""Helpers shared by the edit tests: docs under tmp_path, revisions, the ways a path changes and
the copies a save keeps. Pure."""

import functools
import hashlib
import importlib
import os
import shutil
import stat
import threading
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from avlib import edit

BOM = b"\xef\xbb\xbf"
OLD = 1_600_000_000  # a modification time no write of today gives

CHANGED = {"ok": False, "changed": True, "said": "the lines changed on disk"}
READ_ONLY = {"ok": False, "changed": False, "said": "read-only on disk"}
NOT_UTF8 = {"ok": False, "changed": False, "said": "not UTF-8"}
GONE = {"ok": False, "changed": False, "said": "plan.md is gone from disk"}
LINK = {"ok": False, "changed": False, "said": "plan.md is now a link or a folder"}

# What a snapshot holds of an entry: its kind, modification time and a file's bytes or a link's target.
Entry = tuple[int, int, bytes | str | None]


@pytest.fixture(autouse=True)
def a_run_of_its_own() -> None:
    """A new server run for each test. The paths copied in a run live in the module, and pytest gives a test
    the tmp_path of one that passed before it: without this, a first save here would be a later save there."""
    importlib.reload(edit)


@pytest.fixture()
def folder(tmp_path: Path) -> Iterator[Path]:
    """The doc's directory. A test may take its write permission, and pytest needs it back to remove it."""
    made = tmp_path / "docs"
    made.mkdir()
    yield made
    made.chmod(0o755)


def doc(folder: Path, data: bytes, name: str = "plan.md") -> Path:
    """A doc of these bytes, last written long ago, so a test can tell that a save wrote nothing."""
    path = folder / name
    path.write_bytes(data)
    os.utime(path, (OLD, OLD))
    return path


def lf(lines: Iterable[str]) -> bytes:
    """A file's bytes: these lines, each ended by LF."""
    return "".join(line + "\n" for line in lines).encode()


def rev(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# What a page drew before another writer changed its file: a revision that no file of these tests has.
DRAWN_BEFORE = rev(b"the file as the page drew it, before another writer changed it\n")


def ok(lines: str, after: bytes) -> dict[str, Any]:
    return {"ok": True, "lines": lines, "rev": rev(after)}


def reads(data: bytes, text: str | None, why: str = "") -> dict[str, Any]:
    return {"text": text, "rev": rev(data), "editable": why == "", "why": why}


def not_written(name: str, refusal: int) -> dict[str, Any]:
    return {"ok": False, "changed": False, "said": f"{name} could not be written: {os.strerror(refusal)}"}


def count_of_lines(text: str) -> int:
    """As cmark-gfm counts the lines of a file's text: a final LF ends the last line and starts none."""
    return len(text.split("\n")) - (text == "" or text.endswith("\n"))


def copy_of(tmp_path: Path, path: Path) -> Path:
    """Where the copy of a doc is kept: under this test's state directory, by the name the server contract gives."""
    return tmp_path / "state" / "backups" / f"{hashlib.sha256(os.fsencode(path)).hexdigest()[:16]}-{path.name}"


class Turning(Path):
    """A doc's path that runs `become` on the plain path at one moment of a call: the time, counted from 1,
    that the module hands the path to the system, to look at it, open it or rename over it. `then`, if
    given, runs at the next such time. `uses` counts those times, so a test can try every moment of a call
    and name none. A path made from this one, such as its directory, is a plain Path."""

    def __init__(
        self,
        path: Path | str,
        moment: int = 0,
        become: Callable[[Path], None] | None = None,
        then: Callable[[Path], None] | None = None,
    ) -> None:
        super().__init__(path)
        self.plain, self.moment, self.become, self.then, self.uses = Path(path), moment, become, then, 0

    def with_segments(self, *segments: Any) -> Any:
        return Path(*segments)

    def __fspath__(self) -> str:
        self.uses += 1
        if self.become is not None and self.uses == self.moment:
            self.become(self.plain)
        elif self.uses == self.moment + 1 and self.then:
            self.then(self.plain)
        return super().__fspath__()


class Before(float):
    """The cutoff of a sweep, which acts when a copy of one age is compared with it: the moment the sweep has
    read that copy's age and has not yet deleted it. `acted` says whether that moment came."""

    def __new__(cls, cutoff: float, age: float, act: Callable[[], None]) -> Any:
        return super().__new__(cls, cutoff)

    def __init__(self, cutoff: float, age: float, act: Callable[[], None]) -> None:
        self.age, self.act, self.acted = age, act, False

    def compared(self, age: float) -> None:
        if age == self.age:
            self.acted = True
            self.act()

    def __lt__(self, age: float) -> bool:
        self.compared(age)
        return float.__lt__(self, age)

    def __le__(self, age: float) -> bool:
        self.compared(age)
        return float.__le__(self, age)

    def __gt__(self, age: float) -> bool:
        self.compared(age)
        return float.__gt__(self, age)

    def __ge__(self, age: float) -> bool:
        self.compared(age)
        return float.__ge__(self, age)


def snapshot(root: Path) -> dict[str, Entry]:
    """Every entry under a directory, and the directory, with no link followed: its kind and modification
    time, a file's bytes and a link's target. Equal snapshots: nothing was written, made or removed."""
    seen: dict[str, Entry] = {}
    for folder, folders, files in os.walk(root):
        for path in [folder, *(os.path.join(folder, name) for name in folders + files)]:
            found = os.lstat(path)
            holds: bytes | str | None = None
            if stat.S_ISLNK(found.st_mode):
                holds = os.readlink(path)
            elif stat.S_ISREG(found.st_mode):
                holds = Path(path).read_bytes()
            seen[path] = (stat.S_IFMT(found.st_mode), found.st_mtime_ns, holds)
    return seen


def at_once(*calls: Callable[[], Any]) -> list[Any]:
    """The answers of calls started together, each on a thread of its own."""
    start = threading.Barrier(len(calls))
    answers: list[Any] = [None] * len(calls)

    def run(index: int) -> None:
        start.wait()
        answers[index] = calls[index]()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return answers


def kept(root: Path) -> dict[str, Entry]:
    """The files and links of a snapshot, with no temporary file of a save: what a refused save must leave,
    though it made and removed its temporary file, which changes the time of the directory."""
    entries = snapshot(root).items()
    return {path: entry for path, entry in entries if entry[0] != stat.S_IFDIR and not path.endswith(".av-tmp")}


EARLIER = b"the copy an earlier run kept\n"


def saved_while(tmp_path: Path, path: Path, become: Callable[[Path], None]) -> tuple[dict[str, Any], dict[str, Entry]]:
    """Change the path after its earlier backup is replaced and before the doc rename."""
    earlier = copy_of(tmp_path, path)
    earlier.parent.mkdir(parents=True)
    earlier.write_bytes(EARLIER)
    replace = os.replace
    left: dict[str, Entry] | None = None

    def replace_then_change(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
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


def saved_under_a_sweep(tmp_path: Path, path: Path, moment: int) -> tuple[dict[str, Any], bool]:
    """A first save of the doc that waits, at one moment of its work, for a sweep: its answer, and whether
    the sweep came to delete a copy. The sweep finds the copy an earlier run kept, old enough to delete.
    Once it has read that copy's age it lets the save go on, and looks many times for the save's copy at
    that name before it deletes what it found."""
    copy = copy_of(tmp_path, path)
    copy.write_bytes(EARLIER)
    os.utime(copy, (OLD, OLD))
    found = copy.stat().st_ino
    at_its_moment, go_on = threading.Event(), threading.Event()
    answers: list[Any] = []

    def wait_for_the_sweep(_: Path) -> None:
        at_its_moment.set()
        go_on.wait(10)  # bounded: a save that waits here while it holds what the sweep needs must not hang the run

    def look_for_the_save() -> None:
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


def as_it_is(path: Path) -> None:
    pass


def without_write_permission(path: Path) -> None:
    path.chmod(0o444)


def in_a_directory_without_write_permission(path: Path) -> None:
    path.parent.chmod(0o555)


def gone(path: Path) -> None:
    path.unlink()


def under_what_is_now_a_file(path: Path) -> None:
    path.unlink()
    path.parent.rmdir()
    path.parent.write_bytes(b"")


def now_a_directory(path: Path) -> None:
    path.unlink()
    path.mkdir()


def now_a_link_to_another_file(path: Path) -> None:
    other = doc(path.parent, path.read_bytes(), "other.md")
    path.unlink()
    path.symlink_to(other)


def now_a_link_to_a_directory(path: Path) -> None:
    (path.parent / "folder").mkdir()
    path.unlink()
    path.symlink_to(path.parent / "folder")


def now_a_link_to_nothing(path: Path) -> None:
    path.unlink()
    path.symlink_to(path.parent / "nothing.md")


def now_a_link_to_itself(path: Path) -> None:
    path.unlink()
    path.symlink_to(path)


def under_a_directory_that_is_now_a_link(path: Path) -> None:
    moved = path.parent.with_name("moved")
    path.parent.rename(moved)
    path.parent.symlink_to(moved)


def under_a_directory_that_now_links_to_itself(path: Path) -> None:
    shutil.rmtree(path.parent)
    path.parent.symlink_to(path.parent)


def now_a_link_to_a_file_of_other_text(path: Path) -> None:
    other = doc(path.parent, b"another file\n", "other.md")
    path.unlink()
    path.symlink_to(other)


def under_a_directory_now_a_link_to_another(path: Path) -> None:
    """The doc's directory is moved away, and its name links to a directory that holds another file of the
    doc's name."""
    folder = path.parent
    other = folder.with_name(folder.name + "-other")
    other.mkdir()
    doc(other, b"another file\n")
    folder.rename(folder.with_name(folder.name + "-moved"))
    folder.symlink_to(other)


def the_file_again(path: Path) -> None:
    path.unlink()
    doc(path.parent, b"one\n", path.name)


def under_a_directory_now_a_link_to_one_whose_file_cannot_be_read(path: Path) -> None:
    under_a_directory_now_a_link_to_another(path)
    path.chmod(0o000)


def without_read_permission(path: Path) -> None:
    path.chmod(0o200)


def in_a_directory_that_cannot_be_searched(path: Path) -> None:
    path.parent.chmod(0o000)


def where_no_copy_can_be_kept(path: Path) -> None:
    """A file stands where this test's state directory would hold the copies."""
    state = path.parent.parent / "state"
    state.mkdir()
    (state / "backups").write_bytes(b"")


# The page of every kind of line a save can splice: accents, CJK, emoji and right-to-left words; tabs and
# trailing spaces; U+2028 and a form feed, which str.splitlines takes for line ends and cmark-gfm does not;
# a line of 1 MB.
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
THREE = b"one\ntwo\nthree\n"
TWICE = b"one\ntwo\nthree\ntwo\n"
