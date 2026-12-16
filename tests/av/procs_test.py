"""avlib/procs.py: which of this user's processes work in a worktree, read from /proc or libproc, never
by starting a process; and one listing shared by the asks of a look."""

import os
from pathlib import Path
from unittest.mock import MagicMock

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


def test_a_mac_is_asked_libproc_for_the_processes_in_a_worktree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The Mac reads what lsof's `-d cwd` reads, through libproc: only this machine's suites can run it."""
    worktree = (tmp_path / "one").resolve()
    (worktree / "src").mkdir(parents=True)
    monkeypatch.setattr(procs.sys, "platform", "darwin")
    monkeypatch.setattr(procs, "_mac_processes", lambda: [
        (os.getpid(), "python", str(worktree)),  # this server itself, which never keeps its own worktree
        (5150, "codex", str(worktree / "src")),  # a TUI an attach command left running in it
        (5151, "vim", str(tmp_path.resolve())),  # beside it, not in it
        (5152, "sleep", str(worktree) + "sibling"),  # a name that shares its prefix
    ])
    assert procs.users(worktree) == [("codex", 5150)]



def test_a_mac_that_cannot_load_libproc_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    def missing() -> list[tuple[int, str, str]]:
        raise OSError("dlopen(libproc.dylib): no such file")

    monkeypatch.setattr(procs.sys, "platform", "darwin")
    monkeypatch.setattr(procs, "_mac_processes", missing)
    assert procs.users(tmp_path) == "av could not list the processes that work in it: dlopen(libproc.dylib): no such file"



@pytest.mark.pure
@pytest.mark.parametrize("counts", [[0], [20, -1], [20, 0]])
def test_a_failed_mac_process_list_never_proves_a_worktree_idle(monkeypatch, tmp_path, counts):
    lib = MagicMock()
    lib.proc_listallpids.side_effect = counts + [0]
    monkeypatch.setattr(procs.sys, "platform", "darwin")
    monkeypatch.setattr(procs.ctypes, "CDLL", lambda *args: lib)
    assert isinstance(procs.users(tmp_path), str)



def test_a_platform_with_no_process_scan_names_itself(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(procs.sys, "platform", "win32")
    assert procs.users(tmp_path) == "av cannot see which processes work in it on win32"


@pytest.mark.parametrize(("name", "argv", "kind"), [
    ("codex", ("codex", "resume", "s-1"), "agent"),  # a TUI continuing a session
    ("opencode", ("opencode", "--session", "s-1"), "agent"),
    ("opencode", ("opencode", "acp"), "agent"),  # the harness's own server writes the session too
    ("claude", ("claude", "--resume", "s-1"), "agent"),
    ("omp", ("omp",), "agent"),
    ("freebuff", ("/opt/homebrew/bin/freebuff",), "agent"),
    ("node", ("node", "/opt/av/node_modules/.bin/codex-acp"), "agent"),  # an adapter server: its script names it
    ("codex", (), "agent"),  # no argv read (a listing that gives none): the name alone says
    ("zsh", ("-zsh",), "shell"),  # a login shell: argv[0] carries its dash
    ("zsh", ("zsh", "-c", "codex resume s-1"), "shell"),  # a shell that would run a TUI is the shell, not the TUI
    ("bash", ("/bin/bash", "-lc", "vim src/main.py"), "shell"),
    ("zsh", (), "shell"),
    ("vim", ("vim", "src/main.py"), "editor"),
    ("nvim", ("nvim", "src/main.py"), "editor"),
    ("code", ("code", "--wait", "src/main.py"), "editor"),
    ("vim", (), "editor"),
    ("sleep", ("sleep", "60"), "other"),
    ("git", ("git", "status"), "other"),
    ("node", ("node", "server.js"), "other"),  # a script that names no agent is no agent
    # A shell or an editor is trusted only when the comm name and argv[0] agree on that class: a TUI
    # launched under a shell's argv[0], and a shell-named path whose comm is the agent, both block.
    ("codex", ("zsh", "-c", "codex resume s-1"), "other"),
    ("codex", ("/home/u/bin/zsh", "resume", "s-1"), "other"),  # a renamed copy/symlink path, comm still codex
    ("zsh", ("/home/u/bin/codex", "resume", "s-1"), "other"),
    ("zsh", ("vim", "src/main.py"), "other"),
    ("vim", ("zsh", "-c", "codex resume s-1"), "other"),
    ("zsh", ("/home/u/bin/zsh",), "shell"),  # agreeing path and comm
    ("bash", ("/bin/zsh",), "shell"),  # both shell-like, though not the same binary
    ("vim", ("nvim", "src/main.py"), "editor"),  # both editor-like
])
def test_a_process_is_told_from_its_argv(name, argv, kind):
    """An agent TUI, a shell and an editor in a worktree are told apart by argv: argv[0]'s name, never a
    word later in the line, with the adapter's script path counting for the node that runs it."""
    assert procs.classify(name, argv) == kind
    assert procs.Process(name, 1, None, argv).kind == kind


def test_only_an_agent_or_an_unknown_blocks_and_a_shell_or_editor_does_not():
    """What stops a Resume: an agent TUI, and a process nobody classifies (it may be one av cannot read
    on this platform). A shell or an editor working in the worktree writes no session, so it is left."""
    users = [
        procs.Process("zsh", 11, None, ("zsh", "-c", "codex resume s-1")),
        procs.Process("vim", 12, None, ("vim", "src/main.py")),
        ("codex", 13),
        procs.Process("node", 14, None, ("node", "server.js")),
    ]
    assert procs.blockers(users) == users[2:]


def test_a_conflicting_comm_and_argv0_blocks_whatever_argv0_claims():
    """A process whose comm name and argv[0] disagree on shell/editor blocks: argv[0] alone is
    spoofable (exec -a, a renamed copy, a title rewrite), so a safe class needs both signals."""
    users = [
        procs.Process("codex", 21, None, ("zsh", "-c", "codex resume s-1")),
        procs.Process("zsh", 22, None, ("/home/u/bin/codex", "resume", "s-1")),
        procs.Process("zsh", 23, None, ("zsh", "-c", "codex resume s-1")),
        procs.Process("vim", 24, None, ("vim", "src/main.py")),
    ]
    assert procs.blockers(users) == users[:2]


def test_a_mac_listing_row_carries_comm_and_exe_path_as_identity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A listing row's identity fields reach the Process: start time where the platform gives one
    (Linux, below), and the executable path both platforms give. Rows of the older shapes, with no
    identity fields, read as empty fields, never as another process's."""
    worktree = (tmp_path / "one").resolve()
    monkeypatch.setattr(procs, "_listing", lambda: [
        (5150, "codex", str(worktree), ("/usr/local/bin/codex", "resume"), "998877", "/usr/local/bin/codex"),
        (5151, "zsh", str(worktree)),
        (5152, "vim", str(worktree), ("vim", "x.py")),
    ])
    found = procs.users(worktree)
    assert [(getattr(user, "started", None), getattr(user, "exe", None)) for user in found] == [
        ("998877", "/usr/local/bin/codex"), ("", ""), ("", ""),
    ]


def test_linux_starttime_is_field_22_of_stat(tmp_path: Path):
    """Linux identity: /proc/<pid>/stat field 22 (clock ticks since boot), read past a comm that may
    hold spaces and parens. An unreadable stat reads "", never a guess."""
    fields = ["S"] + ["0"] * 18 + ["998877"] + ["0"] * 30
    stat = tmp_path / "stat"
    stat.write_text(f"4242 (my agent (x)) {' '.join(fields)}\n")
    assert procs._starttime(stat) == "998877"
    assert procs._starttime(tmp_path / "gone") == ""


def test_identity_matches_on_every_recorded_field_and_legacy_never_matches():
    """The recorded token matches only the same process: same pid, and every field the record holds
    (start time, comm, exe path) equal. A field the record left empty matches anything (a platform
    that gave none), but a bare legacy pid records no identity and matches nothing."""
    held = procs.Process("codex", 4242, None, ("codex", "resume"), started="1000", exe="/usr/local/bin/codex")
    token = procs.identity(held)
    assert procs.identity_matches(token, held)
    recycled = procs.Process("codex", 4242, None, ("codex", "resume"), started="2000", exe="/usr/local/bin/codex")
    assert not procs.identity_matches(token, recycled)
    moved = procs.Process("codex", 4242, None, ("codex", "resume"), started="1000", exe="/opt/other/codex")
    assert not procs.identity_matches(token, moved)
    renamed = procs.Process("omp", 4242, None, ("omp",), started="1000", exe="/usr/local/bin/codex")
    assert not procs.identity_matches(token, renamed)
    other_pid = procs.Process("codex", 4343, None, ("codex",), started="1000", exe="/usr/local/bin/codex")
    assert not procs.identity_matches(token, other_pid)
    # A plain (name, pid) row records only pid and comm: it matches the same plain row, and a row
    # carrying more identity, since its empty fields recorded nothing to disagree with.
    plain_token = procs.identity(("codex", 4242))
    assert procs.identity_matches(plain_token, ("codex", 4242))
    # Fields a record left empty recorded nothing to disagree with, so they match any current value:
    # a plain row cannot tell a recycled pid from the original, which is why production rows carry
    # a start time where the platform gives one.
    assert procs.identity_matches(plain_token, held)
    assert procs.identity_matches(plain_token, recycled)
    assert not procs.identity_matches("4242", ("codex", 4242))  # legacy bare pid: never matches


def test_users_carries_each_process_argv_when_the_listing_read_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Synthetic rows only: a listing row's argv reaches the Process the board reads, and a row with
    none (an older listing) reads as a plain (name, pid) pair still."""
    worktree = (tmp_path / "one").resolve()
    monkeypatch.setattr(procs, "_listing", lambda: [
        (5150, "codex", str(worktree), ("codex", "resume", "s-1")),
        (5151, "zsh", str(worktree / "src")),
    ])
    found = procs.users(worktree)
    assert found == [("codex", 5150), ("zsh", 5151)]
    assert [getattr(user, "argv", ()) for user in found] == [("codex", "resume", "s-1"), ()]
    assert [procs.kind(user) for user in found] == ["agent", "shell"]

