"""riddle/store.py between two processes: a server whose code changed serves until the next one says
it serves, so two av processes may write one note at once. Each test starts Python processes that
write through `store.write`."""

import subprocess
import sys
from pathlib import Path

import pytest
from avlib.riddle import store

AV = Path(__file__).resolve().parents[3] / "av"

# One writer: it loads `store`, says it is ready, and after a line on its input adds its items one a write.
ADDS = """
import sys
from pathlib import Path

av, note, name, count = sys.argv[1:]
sys.path.insert(0, av)
from avlib.riddle import store

print("ready", flush=True)
sys.stdin.readline()
for each in range(int(count)):
    item = f"{name} {each}"
    store.write(Path(note), lambda stored: {"items": [*(stored or {"items": []})["items"], item]})
"""


def writer(note: Path, name: str, count: int) -> subprocess.Popen[str]:
    """A process that has loaded the store and waits for `begin`; it then makes `count` changes to
    the note, each adding one item."""
    argv = [sys.executable, "-B", "-c", ADDS, str(AV), str(note), name, str(count)]
    made = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert made.stdout is not None
    if made.stdout.readline() != "ready\n":
        pytest.fail(f"a writer did not start: {made.communicate()[1]}")
    return made


def begin(waiting: subprocess.Popen[str]) -> None:
    assert waiting.stdin is not None
    waiting.stdin.write("go\n")
    waiting.stdin.flush()


def test_two_processes_lose_no_change(tmp_path):
    note = tmp_path / "plan.md"
    writers = [writer(note, name, 40) for name in ("old", "new")]
    try:
        for each in writers:  # both wait with the store loaded, so they write at the same time
            begin(each)
        ended = [(each.communicate(timeout=60)[1], each.returncode) for each in writers]
    finally:
        for each in writers:
            each.kill()
            each.communicate()

    assert ended == [("", 0), ("", 0)]  # neither raised
    items = store.read(note)[0]["items"]
    assert sorted(items) == sorted(f"{name} {each}" for name in ("old", "new") for each in range(40))


# def test_a_failed_write_lets_go_of_the_lock(tmp_path):
#     # red-first: exempt the code before held no lock between processes, so it had none to keep
#     note = tmp_path / "plan.md"
#     store.write(note, lambda stored: {"items": ["first"]})
#
#     def change(stored):
#         raise KeyError("items")
#
#     # This process lives on after each write that ends early, so a lock it kept would still be held.
#     with pytest.raises(KeyError, match="items"):
#         store.write(note, change)
#     with pytest.raises(ValueError, match="^the thoughts changed since the page read them$"):
#         store.write(note, change, rev="0" * 64)
#
#     second = writer(note, "second", 1)
#     try:
#         begin(second)
#         ended = second.communicate(timeout=20)[1], second.returncode  # a wait only when it is kept waiting
#     finally:
#         second.kill()
#         second.communicate()
#
#     assert ended == ("", 0)
#     assert store.read(note)[0] == {"items": ["first", "second 0"]}


# def test_a_write_under_way_keeps_a_second_process_waiting(tmp_path):
#     # red-first: exempt the Base passes it; the new bounds are for a lock taken once a write, which had it wait for good
#     first, second = tmp_path / "first.md", tmp_path / "second.md"
#     running, done = threading.Event(), threading.Event()
#
#     def held(stored):
#         running.set()
#         done.wait()
#         return {"items": [*(stored or {"items": []})["items"], "first"]}
#
#     # Both writes of this process run in daemon threads and are waited for with a bound. With a lock
#     # taken once a write, each waits on the other for good: the test then fails, and the run goes on.
#     slow = threading.Thread(target=store.write, args=(first, held), daemon=True)
#     quick = threading.Thread(target=store.write, args=(second, lambda stored: {"items": []}), daemon=True)
#     other = writer(first, "second", 1)
#     slow.start()
#     try:
#         assert running.wait(5)
#         # Another note of the folder, written whole by this process meanwhile: the two writes share the
#         # folder's lock, and the one that ends first leaves it held.
#         quick.start()
#         quick.join(5)  # a wait only when this write is stuck behind the first
#         assert store.read(second)[0] == {"items": []}
#         begin(other)
#         with pytest.raises(subprocess.TimeoutExpired):
#             other.wait(timeout=0.3)
#         done.set()
#         slow.join(5)
#         ended = other.communicate(timeout=20)[1], other.returncode
#     finally:
#         done.set()
#         slow.join(2)  # it has ended already, or ends at once; with the lock broken, never
#         other.kill()
#         other.communicate()
#
#     assert ended == ("", 0)
#     assert store.read(first)[0] == {"items": ["first", "second 0"]}  # it read what the first write stored


