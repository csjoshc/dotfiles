"""riddle/store.py: the thoughts file beside a note, read with its revision and written whole under
one lock a note. In-process: files under tmp_path and threads."""

import gc
import math
import stat
import threading
from pathlib import Path

import pytest
from avlib.riddle import checks, store

pytestmark = pytest.mark.pure


def test_locks_leave_their_map_when_no_write_holds_them(tmp_path):
    """A long run writes many notes: a lock and a folder kept for each for good is a map that only grows."""
    note = tmp_path / "plan.md"
    note.write_text("# plan\n")
    store.write(note, lambda stored: {"title": "plan"})
    gc.collect()
    assert len(store._LOCKS) == 0 and len(store._FOLDERS) == 0


def test_the_file_sits_beside_its_note(tmp_path):
    assert store.path(tmp_path / "plan.md") == tmp_path / "plan.md.riddle.json"
    assert store.path(tmp_path / "plan.txt") == tmp_path / "plan.txt.riddle.json"
    assert store.path(tmp_path / "notes.v2.md") == tmp_path / "notes.v2.md.riddle.json"

    # Two notes of one stem: a write for one neither reads nor touches the other's thoughts.
    handed = []

    def change(stored):
        handed.append(stored)
        return {"of": "plan.txt"}

    store.write(tmp_path / "plan.md", lambda stored: {"of": "plan.md"})
    store.write(tmp_path / "plan.txt", change)

    assert handed == [None]
    assert (tmp_path / "plan.md.riddle.json").read_bytes() == b'{\n "of": "plan.md"\n}\n'
    assert (tmp_path / "plan.txt.riddle.json").read_bytes() == b'{\n "of": "plan.txt"\n}\n'


# def test_read_gives_the_data_and_its_revision(tmp_path):
#     note = tmp_path / "plan.md"
#     assert store.read(note) == (None, "")
#     (tmp_path / "plan.md.riddle.json").write_bytes(b'{"thoughts": [{"id": 1, "quote": "caf\xc3\xa9"}]}\n')
#     assert store.read(note) == (
#         {"thoughts": [{"id": 1, "quote": "café"}]},
#         "e11c969412b00b86cb94bfecd8f81290e90616e8690ff5959b12bf8334d14eb8",  # shasum -a 256 of those bytes
#     )


# def test_a_write_stores_what_change_answers(tmp_path):
#     handed = []
#
#     def change(stored):
#         handed.append(stored)
#         return {"version": 1, "thoughts": [{"id": 1, "quote": "café"}]}
#
#     answer = store.write(tmp_path / "plan.md", change)
#
#     assert handed == [None]
#     assert (tmp_path / "plan.md.riddle.json").read_bytes() == (
#         b'{\n "version": 1,\n "thoughts": [\n  {\n   "id": 1,\n   "quote": "caf\xc3\xa9"\n  }\n ]\n}\n'
#     )
#     assert answer == (
#         {"version": 1, "thoughts": [{"id": 1, "quote": "café"}]},
#         "8c5001552f2d599fbe5da11f4fc6255029383d4437ae2fc32699c17fd6df53de",  # shasum -a 256 of those bytes
#     )
#     assert [file.name for file in tmp_path.iterdir()] == ["plan.md.riddle.json"]


# def test_a_transaction_can_contain_a_store_write(tmp_path):
#     note = tmp_path / "plan.md"
#
#     with store.transaction(note):
#         assert store.write(note, lambda _: {"version": 1})[0] == {"version": 1}
#
#     assert store.read(note)[0] == {"version": 1}


# def test_a_change_that_raises_leaves_the_file(tmp_path):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     file.write_bytes(b'{"count": 1}\n')
#
#     def change(stored):
#         raise KeyError("thoughts")
#
#     with pytest.raises(KeyError, match="thoughts"):
#         store.write(note, change)
#     with pytest.raises(ValueError):  # an answer JSON cannot hold fails the same way
#         store.write(note, lambda stored: {"count": math.nan})
#
#     assert file.read_bytes() == b'{"count": 1}\n'
#     assert [found.name for found in tmp_path.iterdir()] == ["plan.md.riddle.json"]


# def test_a_change_must_answer_something_to_store(tmp_path):
#     file = tmp_path / "plan.md.riddle.json"
#     file.write_bytes(b'{"count": 1}\n')
#
#     for note in (tmp_path / "plan.md", tmp_path / "other.md"):  # a note with a file, and one without
#         with pytest.raises(TypeError, match="None"):
#             store.write(note, lambda stored: None)
#
#     assert file.read_bytes() == b'{"count": 1}\n'
#     assert [found.name for found in tmp_path.iterdir()] == ["plan.md.riddle.json"]


# def test_a_change_that_writes_a_note_is_refused(tmp_path):
#     # From inside `change` the write holds its note's lock and its folder's flock: a nested write
#     # could wait on a process that waits on this one, so it is refused, and nothing is written.
#     elsewhere = tmp_path / "other"
#     elsewhere.mkdir()
#     note = tmp_path / "plan.md"
#     for nested in (note, tmp_path / "todo.md", elsewhere / "plan.md"):
#
#         def change(stored, nested=nested):
#             store.write(nested, lambda stored: {"nested": True})
#             return {"outer": True}
#
#         with pytest.raises(RuntimeError, match="must not write a note"):
#             store.write(note, change)
#         assert sorted(found.name for found in tmp_path.iterdir()) == ["other"]
#         assert list(elsewhere.iterdir()) == []
#
#     # The refusal is of a write inside a change: the next write is taken.
#     assert store.write(note, lambda stored: {"count": 1})[0] == {"count": 1}


# def test_failed_replace_leaves_only_the_previous_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
#     note = tmp_path / "plan.md"
#     previous = store.write(note, lambda _: {"count": 1})
#
#     def unavailable(*args: object) -> None:
#         raise OSError("replace unavailable")
#
#     monkeypatch.setattr(store.os, "replace", unavailable)
#     with pytest.raises(OSError, match="replace unavailable"):
#         store.write(note, lambda _: {"count": 2})
#     assert store.read(note) == previous
#     assert list(tmp_path.iterdir()) == [store.path(note)]


# def test_a_stale_revision_is_refused(tmp_path):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     file.write_bytes(b'{"count": 1}\n')
#     handed = []
#
#     def change(stored):
#         handed.append(stored)
#         return {"count": 2}
#
#     for stale in ("", "0" * 64):  # a page that saw no thoughts, and one that saw other thoughts
#         with pytest.raises(checks.Refused, match="^the thoughts changed since the page read them$"):
#             store.write(note, change, rev=stale)
#     assert handed == []
#     assert file.read_bytes() == b'{"count": 1}\n'
#
#     # shasum -a 256 of the bytes above
#     store.write(note, change, rev="d58c7d809bd892e0bc2e3a927407ebf87d8f46381061013bc3ad6446b94bd1fc")
#     assert handed == [{"count": 1}]
#     assert file.read_bytes() == b'{\n "count": 2\n}\n'


# def test_a_stale_revision_has_the_kind_stale(tmp_path):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     file.write_bytes(b'{"count": 1}\n')
#
#     with pytest.raises(checks.Refused) as refused:
#         store.write(note, lambda stored: {"count": 2}, rev="0" * 64)
#
#     assert (str(refused.value), refused.value.kind) == ("the thoughts changed since the page read them", "stale")
#     assert file.read_bytes() == b'{"count": 1}\n'


# @pytest.mark.parametrize("raw", [b"thoughts: []\n", b"\x80\x81"], ids=["yaml", "binary"])
# def test_a_file_that_is_not_json_is_refused_and_left(tmp_path, raw):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     file.write_bytes(raw)
#     sentence = r"^plan\.md\.riddle\.json is not a file av wrote \(.+\): move it aside$"
#     handed: list[object] = []
#
#     with pytest.raises(checks.Refused, match=sentence):
#         store.read(note)
#     with pytest.raises(checks.Refused, match=sentence):
#         store.write(note, handed.append)
#
#     assert handed == []
#     assert file.read_bytes() == raw
#     assert [found.name for found in tmp_path.iterdir()] == ["plan.md.riddle.json"]


# def test_a_file_nested_too_deep_is_refused_and_left(tmp_path):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     raw = b"[" * 200_000 + b"]" * 200_000  # JSON by its grammar, and deeper than the parser goes
#     file.write_bytes(raw)
#     sentence = r"^plan\.md\.riddle\.json is not a file av wrote \(.+\): move it aside$"
#     handed: list[object] = []
#
#     with pytest.raises(checks.Refused, match=sentence):
#         store.read(note)
#     with pytest.raises(checks.Refused, match=sentence):
#         store.write(note, handed.append)
#
#     assert handed == []
#     assert file.read_bytes() == raw
#     assert [found.name for found in tmp_path.iterdir()] == ["plan.md.riddle.json"]


# @pytest.mark.parametrize("raw", [b"thoughts: []\n", b"[" * 200_000 + b"]" * 200_000], ids=["not JSON", "nested too deep"])
# def test_a_file_av_did_not_write_has_the_kind_foreign(tmp_path, raw):
#     note = tmp_path / "plan.md"
#     (tmp_path / "plan.md.riddle.json").write_bytes(raw)
#     sentence = r"^plan\.md\.riddle\.json is not a file av wrote \(.+\): move it aside$"
#
#     with pytest.raises(checks.Refused, match=sentence) as read:
#         store.read(note)
#     with pytest.raises(checks.Refused, match=sentence) as written:
#         store.write(note, lambda stored: {})
#
#     assert (read.value.kind, written.value.kind) == ("foreign", "foreign")


# def test_a_file_that_holds_null_is_not_one_av_wrote(tmp_path):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     file.write_bytes(b"null\n")  # handed on, it would read as None, which is how no file reads
#     sentence = "plan.md.riddle.json is not a file av wrote (a thoughts file must be an object): move it aside"
#     handed: list[object] = []
#
#     with pytest.raises(checks.Refused) as read:
#         store.read(note)
#     with pytest.raises(checks.Refused) as written:
#         store.write(note, handed.append)
#
#     assert (str(read.value), read.value.kind) == (sentence, "foreign")
#     assert (str(written.value), written.value.kind) == (sentence, "foreign")
#     assert handed == []
#     assert file.read_bytes() == b"null\n"


# def test_a_write_that_changes_nothing_writes_nothing(tmp_path):
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#     _, rev = store.write(note, lambda stored: {"count": 1})
#     inode = file.stat().st_ino
#
#     assert store.write(note, lambda stored: {"count": 1}) == ({"count": 1}, rev)
#     assert file.stat().st_ino == inode
#
#     # A write that does change it puts a new file in its place, never into the one a page may read.
#     store.write(note, lambda stored: {"count": 2})
#     assert file.stat().st_ino != inode


# def test_the_file_is_its_owners_alone(tmp_path):
#     # red-first: exempt the mode is what a write leaves today; this holds it
#     note, file = tmp_path / "plan.md", tmp_path / "plan.md.riddle.json"
#
#     store.write(note, lambda stored: {"count": 1})
#     assert stat.S_IMODE(file.stat().st_mode) == 0o600
#
#     file.chmod(0o644)  # a file of that name with another mode: the write puts a new one in its place
#     store.write(note, lambda stored: {"count": 2})
#     assert stat.S_IMODE(file.stat().st_mode) == 0o600


# def test_writes_from_several_threads_lose_nothing(tmp_path):
#     (tmp_path / "drafts").mkdir()
#     # Two spellings of one note: its lock is the same one however the path is written.
#     spellings = [tmp_path / "plan.md", tmp_path / "drafts" / ".." / "plan.md"]
#     store.write(spellings[0], lambda stored: {"count": 0})
#     together = threading.Barrier(4)
#
#     def add(stored):
#         stored["count"] += 1  # a change may edit what it was handed and answer that
#         return stored
#
#     def adds(note):
#         together.wait()
#         for _ in range(25):
#             store.write(note, add)
#
#     threads = [threading.Thread(target=adds, args=(spellings[each % 2],)) for each in range(4)]
#     for thread in threads:
#         thread.start()
#     for thread in threads:
#         thread.join()
#
#     assert store.read(spellings[0])[0] == {"count": 100}


def count_up(notes: list[Path], times: int) -> None:
    """One thread a path of `notes`, started together: each adds 1 to its note's count, `times` times."""
    together = threading.Barrier(len(notes))

    def add(stored):
        stored["count"] += 1
        return stored

    def adds(note):
        together.wait()
        for _ in range(times):
            store.write(note, add)

    threads = [threading.Thread(target=adds, args=(note,)) for note in notes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


# def test_two_spellings_of_one_note_lose_nothing(tmp_path):
#     spellings = [tmp_path / "plan.md", tmp_path / "Plan.md"]
#     spellings[0].touch()
#     if not spellings[1].exists():
#         pytest.skip("this volume tells case apart: plan.md and Plan.md are two notes on it")
#     store.write(spellings[0], lambda stored: {"count": 0})
#
#     count_up([spellings[each % 2] for each in range(4)], 300)
#
#     assert store.read(spellings[0])[0] == {"count": 1200}


# def test_two_unicode_forms_of_one_name_lose_nothing(tmp_path):
#     # The e with its accent as one letter, and as an e with the accent after it.
#     forms = [tmp_path / "caf\u00e9.md", tmp_path / "cafe\u0301.md"]
#     forms[0].touch()
#     if not forms[1].exists():
#         pytest.skip("this volume takes the two Unicode forms of a name for two files: two notes on it")
#     store.write(forms[0], lambda stored: {"count": 0})
#
#     count_up(forms, 100)
#
#     assert store.read(forms[0])[0] == {"count": 200}


def written_while_held(first: Path, second: Path) -> None:
    """Holds a write of `first` inside its change and checks that a write of `second` ends meanwhile.

    Both writes run in daemon threads and are waited for with a bound. With a lock that makes each
    wait on the other for good, the test then fails and the run goes on.
    """
    running, done = threading.Event(), threading.Event()

    def held(stored):
        running.set()
        done.wait()
        return {"note": "first"}

    slow = threading.Thread(target=store.write, args=(first, held), daemon=True)
    quick = threading.Thread(target=store.write, args=(second, lambda stored: {"note": "second"}), daemon=True)
    slow.start()
    try:
        assert running.wait(5)
        quick.start()
        quick.join(5)  # a wait only when the second write is stuck behind the first
        assert store.read(second)[0] == {"note": "second"}
        assert store.read(first) == (None, "")  # the first change was still running
    finally:
        done.set()
        slow.join(5)  # it ends at once; with a lock it waits on for good, never
    assert store.read(first)[0] == {"note": "first"}


# @pytest.mark.parametrize("linked", [False, True], ids=["two notes", "a note and a link to it"])
# def test_two_notes_do_not_wait_on_each_other(tmp_path, linked):
#     # red-first: exempt its checks are the ones it had; the new bound is for a lock that has the writes wait for good
#     first, second = tmp_path / "first.md", tmp_path / "second.md"
#     if linked:  # the link is a note of its own name: its own thoughts file, so its own lock
#         first.touch()
#         second.symlink_to(first)
#     written_while_held(first, second)


# def test_two_notes_of_one_folder_do_not_wait_on_each_other(tmp_path):
#     # red-first: exempt two notes of one folder had two locks before as well; this holds it for the new key
#     # Names an accent apart are two files even where case and Unicode form are ignored: a lock that
#     # folds the accent away, or one lock a folder, has the second write wait.
#     written_while_held(tmp_path / "r\u00e9sum\u00e9.md", tmp_path / "resume.md")


# def test_two_notes_do_not_wait_through_a_link_to_their_folder(tmp_path):
#     # red-first: exempt the Base holds a folder's lock once under every path to it; once a spelling is its red
#     folder, link = tmp_path / "notes", tmp_path / "linked"
#     folder.mkdir()
#     link.symlink_to(folder, target_is_directory=True)
#     # Two notes of one folder, the second named through the link: this process holds the folder's lock once
#     # for both. Held once a spelling of the folder, the second write would wait for the first to let go of it.
#     written_while_held(folder / "first.md", link / "second.md")


# def test_two_notes_do_not_wait_through_case_aliases_of_their_folder(tmp_path):
#     folder, alias = tmp_path / "Notes", tmp_path / "NOTES"
#     folder.mkdir()
#     if not alias.exists():
#         pytest.skip("this volume tells directory names apart by case")
#     written_while_held(folder / "first.md", alias / "second.md")
