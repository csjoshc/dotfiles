"""What a link handler runs is what its install wrote, and nobody else's to change. On Linux the desktop entry
is the caller's own file, and so is each folder the install makes on the way to it: a folder its group can
write lets another user put their own file at the entry's name, whatever the entry's mode
(av/attachlib/linux.py). On Windows the registered command is a template where a percent sign starts a
place Windows fills in, `%1` with the link: a helper under a path that holds one is not registered
(av/attachlib/wsl.py).

The machines and their doubles are the other attach tests': the Linux desktop and its xdg-mime are
attach_linux_test.py's, the WSL and its registry attach_wsl_test.py's. No test registers a handler, runs
xdg-mime or reg.exe, or writes outside its own temporary folder. Pure."""

import os
import stat
from pathlib import Path

import attach_linux_test as linux_test
import attach_wsl_test as wsl_test
import pytest

pytestmark = pytest.mark.pure

# The fixtures of the other attach tests, taken through their modules: a test's parameter would redefine a
# name that `from ... import` brought in.
xdg, entry, setup = linux_test.xdg, linux_test.entry, linux_test.setup
registry = wsl_test.registry


def mode(path: Path) -> str:
    """The permission bits of what is at `path`, as chmod writes them."""
    return f"{stat.S_IMODE(path.stat().st_mode):04o}"


@pytest.fixture()
def umask():
    """umask(mask) sets the mask this process makes files and folders under; the one it had is back after the
    test. The mask can only be read by setting one."""
    was = os.umask(0)
    os.umask(was)
    yield os.umask
    os.umask(was)


def test_a_directory_the_install_makes_is_owner_only(xdg, setup, umask, tmp_path, monkeypatch):
    found = {}
    for mask in (0o077, 0o022, 0o002):
        # A home that its group reads and nothing is installed in, as the caller made it.
        home = tmp_path / f"home-{mask:03o}"
        home.mkdir()
        home.chmod(0o750)
        monkeypatch.setenv("HOME", str(home))
        umask(mask)
        assert setup("--install") == (0, ["ok"])
        assert setup("--check") == (0, ["ok"])
        applications = home / ".local" / "share" / "applications"
        made = (home / ".local", home / ".local" / "share", applications, applications / "av-attach.desktop")
        found[f"{mask:03o}"] = [mode(path) for path in (home, *made)]
    # The home keeps its mode. Each folder the install made is its owner's alone, and so is the entry.
    assert found == {mask: ["0750", "0700", "0700", "0700", "0600"] for mask in ("077", "022", "002")}


# def test_a_directory_others_can_write_is_reported_and_not_changed(xdg, entry, setup, umask, monkeypatch):
#     folder = entry.parent
#     above = (folder.parent, folder.parent.parent)
#     # The folders were there before the install, as another program made them under umask 022: the install
#     # writes its entry there and leaves each mode alone. Others cannot write there, so all is well.
#     umask(0o022)
#     folder.mkdir(parents=True)
#     assert setup("--install") == (0, ["ok"])
#     assert [mode(path) for path in (folder, *above, entry)] == ["0755", "0755", "0755", "0600"]
#
#     # Its group can write in the entry's folder, or everyone can: a member can rename their own file over
#     # the entry. The check says so with the mode it found and the command that mends it, and so does an
#     # install, which mends no folder that was there. Neither changes a mode.
#     for open_to in (0o775, 0o757, 0o1777):
#         folder.chmod(open_to)
#         for word in ("--check", "--install"):
#             status, (line,) = setup(word)
#             assert status == 1 and line.startswith(f"DRIFT av-attach link handler folder {folder} is mode {open_to:o}, ")
#             assert line.endswith(f": chmod go-w {folder}"), line
#         assert [mode(path) for path in (folder, *above, entry)] == [f"{open_to:04o}", "0755", "0755", "0600"]
#     # The command the line names is what mends it.
#     folder.chmod(0o1755)
#     assert setup("--check") == (0, ["ok"])
#
#     # The folder is another user's, who can write there whatever its mode says of the rest.
#     owner = folder.stat().st_uid
#     monkeypatch.setattr(os, "getuid", lambda: owner + 1)
#     status, (line,) = setup("--check")
#     assert status == 1 and line.startswith(f"DRIFT av-attach link handler folder {folder} is not owned by you")
#     assert line.endswith(f": chown $USER {folder}"), line
#     assert mode(folder) == "1755"


# def test_a_percent_sign_in_the_helpers_path_is_refused(registry, setup, monkeypatch):
#     for name in ("build%1", "100%"):
#         helper = f"/home/josh/{name}/av/attach.py"
#         monkeypatch.setattr(machine, "HELPER", helper)
#         registry.keys.clear()
#         registry.calls.clear()
#         # No handler is there: the install writes none, and says why in one line that names the path.
#         status, (refused,) = setup("--install")
#         assert status == 1 and refused.startswith("DRIFT ") and helper in refused and "percent sign" in refused
#         assert registry.keys == {} and [call[1] for call in registry.calls if call[1] != "query"] == []
#
#         # A handler is there, the one an install wrote for this path before it refused one. Under build%1
#         # the command holds %1 twice: Windows would write the link into the program's own name as well.
#         command = f'wsl.exe -d Ubuntu-24.04 -e {helper} --window "%1"'
#         before = {wsl_test.KEY: {"URL Protocol": ""}, wsl_test.COMMAND: {"": command}}
#         registry.keys = copy.deepcopy(before)
#         assert setup("--check") == (1, [refused])
#         # Another install mends nothing and leaves what is there.
#         assert setup("--install") == (1, [refused])
#         assert registry.keys == before
#
#     # A path that only spells the word is registered as every other path is.
#     monkeypatch.setattr(machine, "HELPER", "/home/josh/100-percent/av/attach.py")
#     assert setup("--install") == (0, ["ok"])
#     assert registry.keys[wsl_test.COMMAND] == {
#         "": 'wsl.exe -d Ubuntu-24.04 -e /home/josh/100-percent/av/attach.py --window "%1"'
#     }
