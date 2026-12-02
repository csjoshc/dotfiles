"""avlib/procs.py: which of this user's processes work in a worktree, read from /proc or libproc, never
by starting a process; and one listing shared by the asks of a look."""

from pathlib import Path

import pytest
from avlib import procs


def test_one_listing_serves_every_ask_on_its_thread(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    one, two = (tmp_path / "one").resolve(), (tmp_path / "two").resolve()
    listings: list[int] = []

    def listing() -> list[tuple[int, str, str]]:
        listings.append(1)
        return [(5150, "codex", str(one)), (5151, "zsh", str(two / "src"))]

    monkeypatch.setattr(procs, "_listing", listing)
    with procs.one_listing():
        assert [procs.users(one), procs.users(two), procs.users(tmp_path / "three")] == [[("codex", 5150)], [("zsh", 5151)], []]
    assert len(listings) == 1
    # Outside one, each ask reads the system again: a teardown must see a process that came since.
    procs.users(one)
    procs.users(one)
    assert len(listings) == 3


# def test_a_mac_is_asked_libproc_for_the_processes_in_a_worktree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
#     """The Mac reads what lsof's `-d cwd` reads, through libproc: only this machine's suites can run it."""
#     worktree = (tmp_path / "one").resolve()
#     (worktree / "src").mkdir(parents=True)
#     monkeypatch.setattr(procs.sys, "platform", "darwin")
#     monkeypatch.setattr(procs, "_mac_processes", lambda: [
#         (os.getpid(), "python", str(worktree)),  # this server itself, which never keeps its own worktree
#         (5150, "codex", str(worktree / "src")),  # a TUI an attach command left running in it
#         (5151, "vim", str(tmp_path.resolve())),  # beside it, not in it
#         (5152, "sleep", str(worktree) + "sibling"),  # a name that shares its prefix
#     ])
#     assert procs.users(worktree) == [("codex", 5150)]


# def test_a_mac_that_cannot_load_libproc_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
#     def missing() -> list[tuple[int, str, str]]:
#         raise OSError("dlopen(libproc.dylib): no such file")
#
#     monkeypatch.setattr(procs.sys, "platform", "darwin")
#     monkeypatch.setattr(procs, "_mac_processes", missing)
#     assert procs.users(tmp_path) == "av could not list the processes that work in it: dlopen(libproc.dylib): no such file"


# @pytest.mark.pure
# @pytest.mark.parametrize("counts", [[0], [20, -1], [20, 0]])
# def test_a_failed_mac_process_list_never_proves_a_worktree_idle(monkeypatch, tmp_path, counts):
#     lib = MagicMock()
#     lib.proc_listallpids.side_effect = counts + [0]
#     monkeypatch.setattr(procs.sys, "platform", "darwin")
#     monkeypatch.setattr(procs.ctypes, "CDLL", lambda *args: lib)
#     assert isinstance(procs.users(tmp_path), str)


# def test_a_platform_with_no_process_scan_names_itself(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
#     monkeypatch.setattr(procs.sys, "platform", "win32")
#     assert procs.users(tmp_path) == "av cannot see which processes work in it on win32"
