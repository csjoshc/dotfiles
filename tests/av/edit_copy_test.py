"""The copy edit keeps before the first write of a file in a server run, and its sweep. Pure."""

import errno
import importlib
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
    Turning,
    as_it_is,
    copy_of,
    doc,
    gone,
    kept,
    not_written,
    now_a_directory,
    ok,
    rev,
    saved_under_a_sweep,
    snapshot,
    without_write_permission,
)
from edit_support import (
    a_run_of_its_own as a_run_of_its_own,
)
from edit_support import (
    folder as folder,
)

pytestmark = pytest.mark.pure


# The copy kept before the first write of a file in a server run.


def test_the_first_save_of_a_file_keeps_a_copy_of_the_bytes_it_had(tmp_path, folder):
    path = doc(folder, b"one\ntwo\n")
    drawn = rev(b"one\ntwo\n")
    assert edit.put_block(path, "1", "uno", "1", drawn) == CHANGED
    assert edit.put_block(path, "1", "one", "one", drawn) == ok("1", b"one\ntwo\n")
    assert edit.put_block(path, "1", "one", "1", drawn) == ok("1", b"1\ntwo\n")
    copy = copy_of(tmp_path, path)
    assert copy.read_bytes() == b"one\ntwo\n"
    assert os.listdir(copy.parent) == [copy.name]


def test_a_second_save_makes_no_second_copy(tmp_path, folder):
    path = doc(folder, b"one\ntwo\n")
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
    assert edit.put_block(path, "2", "two", "2", rev(b"1\ntwo\n")) == ok("2", b"1\n2\n")
    copy = copy_of(tmp_path, path)
    assert os.listdir(copy.parent) == [copy.name]
    assert copy.read_bytes() == b"one\ntwo\n"


@pytest.mark.parametrize(
    ("data", "become", "lines", "was", "text", "drawn", "answer"),
    [
        pytest.param(TWICE, as_it_is, "1", "uno", "new", rev(TWICE), CHANGED, id="a save refused as changed"),
        pytest.param(
            b"one\n\xff\n", as_it_is, "1", "one", "new", rev(b"one\n\xff\n"), NOT_UTF8, id="a save refused as not UTF-8"
        ),
        pytest.param(
            TWICE, without_write_permission, "1", "one", "new", rev(TWICE), READ_ONLY, id="a save refused as read-only"
        ),
        pytest.param(TWICE, gone, "1", "one", "new", rev(TWICE), GONE, id="a save of a path that is gone"),
        pytest.param(
            TWICE, now_a_directory, "1", "one", "new", rev(TWICE), LINK, id="a save of a path that is now a directory"
        ),
        pytest.param(TWICE, as_it_is, "1", "one", "one", rev(TWICE), ok("1", TWICE), id="text that is the old text"),
        pytest.param(
            TWICE, as_it_is, "1", "uno", "one", DRAWN_BEFORE, ok("1", TWICE), id="text that already stands at its lines"
        ),
        pytest.param(
            TWICE, as_it_is, "1", "uno", "", DRAWN_BEFORE, ok("", TWICE), id="a removal of old text that is not there"
        ),
        pytest.param(TWICE, as_it_is, "2", "", "", rev(TWICE), ok("", TWICE), id="an insert of empty text"),
    ],
)
def test_a_save_that_writes_nothing_keeps_no_copy(tmp_path, folder, data, become, lines, was, text, drawn, answer):
    path = doc(folder, data)
    become(path)
    before = snapshot(tmp_path)
    assert edit.put_block(path, lines, was, text, drawn) == answer
    assert snapshot(tmp_path) == before


def test_refused_save_does_not_extend_an_earlier_backups_lifetime(tmp_path, folder, monkeypatch):
    path = doc(folder, b"one\n")
    copy = copy_of(tmp_path, path)
    copy.parent.mkdir(parents=True)
    copy.write_bytes(EARLIER)
    os.utime(copy, (OLD, OLD))
    replace = os.replace

    def refuse_doc(source, target):
        if target == path:
            raise PermissionError(errno.EACCES, "doc is busy")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", refuse_doc)
    assert not edit.put_block(path, "1", "one", "1", rev(b"one\n"))["ok"]
    assert copy.read_bytes() == EARLIER
    assert edit.sweep_copies(OLD + 1) == 1


def test_a_save_refused_after_its_copy_was_kept_takes_the_copy_back(tmp_path, folder):
    whole = Turning(doc(folder, b"one\n"))
    assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
    copies, rename_refused = tmp_path / "state" / "backups", not_written("plan.md", errno.EISDIR)
    answers = []
    for moment in range(1, whole.uses + 1):
        beside = folder / f"moment-{moment}"
        beside.mkdir()
        turning = Turning(doc(beside, b"one\n"), moment, now_a_directory)
        answers.append(edit.put_block(turning, "1", "one", "1", rev(b"one\n")))
        assert (os.listdir(beside), os.listdir(beside / "plan.md")) == (["plan.md"], [])
        assert os.listdir(copies) == [copy_of(tmp_path, whole.plain).name]
    # Refused by the check of the path, or by the system at the rename, which the last moments reach.
    assert [answer for answer in answers if answer not in (LINK, rename_refused)] == []
    assert rename_refused in answers


def test_a_save_never_puts_its_copy_through_a_link(tmp_path, folder):
    path = doc(folder, b"one\ntwo\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "backups").symlink_to(elsewhere)
    before, there = kept(tmp_path), snapshot(elsewhere)
    # Refused in the words of a save whose copies would go where a file stands.
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == not_written("plan.md", errno.EEXIST)
    assert kept(tmp_path) == before
    assert snapshot(elsewhere) == there
    assert os.listdir(folder) == ["plan.md"]


def test_a_new_runs_first_save_replaces_the_copy_and_each_file_has_a_copy_of_its_own(tmp_path, folder):
    path = doc(folder, b"one\ntwo\n")
    copy = copy_of(tmp_path, path)
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
    assert copy.read_bytes() == b"one\ntwo\n"
    importlib.reload(edit)  # a new server run: the module starts with no path copied
    assert edit.put_block(path, "2", "two", "2", rev(b"1\ntwo\n")) == ok("2", b"1\n2\n")
    assert copy.read_bytes() == b"1\ntwo\n"
    (folder / "other").mkdir()
    namesake = doc(folder / "other", b"three\n")
    its_copy = copy_of(tmp_path, namesake)
    assert edit.put_block(namesake, "1", "three", "3", rev(b"three\n")) == ok("1", b"3\n")
    assert (copy.read_bytes(), its_copy.read_bytes()) == (b"1\ntwo\n", b"three\n")
    assert sorted(os.listdir(copy.parent)) == sorted([copy.name, its_copy.name])
    assert [stat.S_IMODE(kept.stat().st_mode) for kept in (copy.parent, copy, its_copy)] == [0o700, 0o600, 0o600]


def test_copies_older_than_the_cutoff_are_swept(tmp_path, folder):
    cutoff, copies = 1_700_000_000, {}
    assert edit.sweep_copies(cutoff) == 0
    assert not (tmp_path / "state" / "backups").exists()  # no save has made the directory, and no sweep does
    ages = {"a-day-older.md": cutoff - 86_400, "just-older.md": cutoff - 1, "as-old.md": cutoff, "newer.md": cutoff + 1}
    for name, modified in ages.items():
        path = doc(folder, b"one\n", name)
        assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
        copies[name] = copy_of(tmp_path, path)
        os.utime(copies[name], (modified, modified))
    no_copy = tmp_path / "state" / "backups" / "a-folder"
    no_copy.mkdir()
    os.utime(no_copy, (cutoff - 86_400, cutoff - 86_400))
    assert edit.sweep_copies(cutoff) == 2
    assert sorted(os.listdir(tmp_path / "state" / "backups")) == sorted(
        ["a-folder", copies["as-old.md"].name, copies["newer.md"].name]
    )
    assert edit.sweep_copies(cutoff) == 0


def test_a_save_after_its_copy_was_swept_keeps_a_copy_again(tmp_path, folder):
    path = doc(folder, b"one\ntwo\n")
    assert edit.put_block(path, "1", "one", "1", rev(b"one\ntwo\n")) == ok("1", b"1\ntwo\n")
    copy = copy_of(tmp_path, path)
    os.utime(copy, (OLD, OLD))
    assert edit.sweep_copies(OLD + 1) == 1
    # The same run saves the file again: the copy is the only way back from a saved edit, so it is made again.
    assert edit.put_block(path, "2", "two", "2", rev(b"1\ntwo\n")) == ok("2", b"1\n2\n")
    assert copy.read_bytes() == b"1\ntwo\n"


def test_a_sweep_never_deletes_the_copy_a_save_puts_while_it_looks(tmp_path, folder):
    whole = Turning(doc(folder, b"one\n"))
    assert edit.put_block(whole, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
    swept = []
    for moment in range(1, whole.uses + 1):
        (folder / f"moment-{moment}").mkdir()
        path = doc(folder / f"moment-{moment}", b"one\n")
        answer, came_to_delete = saved_under_a_sweep(tmp_path, path, moment)
        swept.append(came_to_delete)
        assert answer == ok("1", b"1\n")
        assert (path.read_bytes(), copy_of(tmp_path, path).read_bytes()) == (b"1\n", b"one\n")
    assert True in swept  # at some moment the sweep had an earlier copy to delete while the save waited


def test_a_sweep_deletes_only_copies_and_never_raises(tmp_path, folder):
    path = doc(folder, b"one\n")
    assert edit.put_block(path, "1", "one", "1", rev(b"one\n")) == ok("1", b"1\n")
    backups, old = tmp_path / "state" / "backups", OLD - 86_400
    no_copies = [
        "not-a-copy.txt",
        ".0123456789abcdef-plan.md.abcd1234.av-tmp",
        "0123456789ABCDEF-plan.md",
        "0123456789abcde-plan.md",
        "0123456789abcdef-",
        "0123456789abcdefplan.md",
    ]
    for name in [copy_of(tmp_path, path).name, *no_copies]:
        (backups / name).write_bytes(b"old\n")
        os.utime(backups / name, (old, old))
    os.mkfifo(backups / "0123456789abcdef-a-pipe.md")
    os.utime(backups / "0123456789abcdef-a-pipe.md", (old, old))
    assert edit.sweep_copies(OLD) == 1
    assert sorted(os.listdir(backups)) == sorted([*no_copies, "0123456789abcdef-a-pipe.md"])

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "0123456789abcdef-notes.md").write_bytes(b"old\n")
    os.utime(elsewhere / "0123456789abcdef-notes.md", (old, old))
    shutil.rmtree(backups)
    backups.symlink_to(elsewhere)
    assert edit.sweep_copies(OLD) == 0
    assert os.listdir(elsewhere) == ["0123456789abcdef-notes.md"]

    backups.unlink()
    backups.write_bytes(b"")
    assert edit.sweep_copies(OLD) == 0
    shutil.rmtree(tmp_path / "state")
    (tmp_path / "state").write_bytes(b"")
    assert edit.sweep_copies(OLD) == 0
