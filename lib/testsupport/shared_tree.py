"""Build a costly tree once per run and clone it per worker or test (macOS, APFS).

A tree a script ran in names itself in absolute links and config files, so a clone renames those.
Shared by tests/bootstrap/conftest.py (the sandbox) and tests/dt/real_repo_test.py (the seeded home);
skills/todo/scripts/test_todo_git.py takes `built_once` for the one real drive its tests copy.
`build_once` is the fixture that hands either suite `built_once`: it lives here so a change to it reruns
those suites, not every test under tests/ (the file that used to hold it was read by all of them).
"""

import ctypes
import fcntl
import os
import shutil
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest


def clone_tree(src: Path, dst: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
    # CLONE_NOFOLLOW (1): a top-level link, like a home's .zshrc, is cloned as a link, not as its target.
    # No copy fallback: a failure means another volume or not APFS, and a full copy would hide the cost.
    if libc.clonefile(os.fsencode(src), os.fsencode(dst), 1) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(src), None, str(dst))


def repoint(root: Path, old: Path, new: Path, skip: Iterable[str] = ()) -> None:
    """Rename `old`'s path to `new`'s in the links and files under `root`, leaving top-level names in `skip`."""
    # Realpath first: bootstrap.sh writes /private/var/... as well as /var/..., and the realpath
    # contains the plain spelling.
    swaps = [(os.path.realpath(old), os.path.realpath(new)), (str(old), str(new))]
    skipped = set(skip)
    for top in root.iterdir():
        if top.name in skipped:
            continue
        for d, dirs, files in os.walk(top):
            for path in (Path(d, name) for name in dirs + files):
                if path.is_symlink():
                    target = renamed = os.readlink(path)
                    for a, b in swaps:
                        renamed = renamed.replace(a, b)
                    if renamed != target:
                        path.unlink()
                        path.symlink_to(renamed)
                elif path.is_file():
                    data = renamed_data = path.read_bytes()
                    for a, b in swaps:
                        renamed_data = renamed_data.replace(os.fsencode(a), os.fsencode(b))
                    if renamed_data != data:
                        st = path.stat()
                        path.write_bytes(renamed_data)
                        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def clone_renamed(src: Path, dst: Path, skip: Iterable[str] = ()) -> None:
    """A copy-on-write clone of the tree at `src` as `dst` (which may already exist), renamed to name `dst`."""
    dst.mkdir(exist_ok=True)
    for entry in src.iterdir():
        clone_tree(entry, dst / entry.name)
    repoint(dst, src, dst, skip)


def built_once(shared: Path, name: str, build: Callable[[Path], object]) -> Path:
    """The tree `build` makes at `shared`/`name`, made once however many xdist workers ask for it.

    The first caller builds under a lock and the others wait, then reuse it; a failed build is redone.
    """
    root, done = shared / name, shared / f"{name}.done"
    with open(shared / f"{name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not done.exists():
            shutil.rmtree(root, ignore_errors=True)
            root.mkdir()
            build(root)
            done.touch()
    return root


def build_once_for(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, Callable[[Path], object]], Path]:
    """The `build_once` fixture's body: a suite declares the fixture, so only that suite reads this code.

    build_once(name, build) is the path of a tree built once per run, in the temp dir every worker shares.
    Session scope alone builds once per worker, so a costly tree its cases spread over would be built N times.
    """
    base = tmp_path_factory.getbasetemp()
    # Under xdist each worker's basetemp is a child of the run's.
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    return lambda name, build: built_once(shared, name, build)
