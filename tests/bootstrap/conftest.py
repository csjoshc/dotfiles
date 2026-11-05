"""The sandbox fixture for tests that run bootstrap.sh against a throwaway HOME.

The tree is built once per pytest run, shared by every xdist worker, and cloned into each test's tmp_path.
"""

import contextlib
import ctypes
import fcntl
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
# A real run takes seconds; this only keeps a hung bootstrap from stalling the suite.
TIMEOUT = 300
# sync.py clones the pinned upstream skills into <repo>/skills/.vendor. A copy that lists none keeps
# every run offline and out of the checkout, where parallel workers raced on the clone's rename.
NO_SKILL_SOURCES = {"skills/sync/skill-sources.json": "[]\n"}


def clone_tree(src: Path, dst: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.clonefile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32)
    # No copy fallback: a failure means another volume or not APFS, and a full copy would hide the cost.
    if libc.clonefile(os.fsencode(src), os.fsencode(dst), 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(src), None, str(dst))


class Sandbox:
    """A temp dir whose bin/ shadows each external command bootstrap.sh runs, a committed copy of this
    checkout whose bootstrap.sh runs, and homes to run it in. Built once per process, cloned per test."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.bin = root / "bin"
        self.apps = root / "apps"
        self.repo = root / "repo"

    @classmethod
    def build(cls, root: Path) -> "Sandbox":
        self = cls(root)
        self.bin.mkdir()
        self.apps.mkdir()
        python = shutil.which("python3.12") or shutil.which("python3")
        assert python, "no python3 on PATH"
        (self.bin / "python3").symlink_to(python)
        self.stub("brew", "exit 0")
        # The real code CLI writes logs under the throwaway HOME and breaks the idempotence diff.
        self.stub("code", "exit 0")
        # Any version passes the status check; config get/set go to a fake that writes config.yml.
        # -S: the fake needs only the stdlib, and a first run makes 16 calls (54 ms each with site, 29 without).
        self.stub("omp", f'[ "$1" = --version ] && {{ echo omp/0.0.0; exit 0; }}\n'
                         f"exec python3 -I -S '{REPO}/harness/tests/fake_omp.py' \"$@\"")
        # cc-safety-net laid out as npm installs it (harness/ resolves the package from the bin link);
        # it denies everything, which is all the status probe asks. npm is stubbed so nothing downloads.
        guard = root / "guard/lib/node_modules/cc-safety-net"
        (guard / "dist/bin").mkdir(parents=True)
        (guard / "dist/pi").mkdir()
        (guard / "package.json").write_text('{"name": "cc-safety-net"}\n')
        (guard / "dist/index.js").touch()
        (guard / "dist/pi/index.js").touch()
        cli = guard / "dist/bin/cc-safety-net.js"
        cli.write_text("#!/bin/sh\necho '{\"hookSpecificOutput\":{\"permissionDecision\":\"deny\"}}'\n")
        cli.chmod(0o755)
        # Relative, so each clone's harness/ resolves its own package, not the base's.
        (self.bin / "cc-safety-net").symlink_to(os.path.relpath(cli, self.bin))
        self.stub("npm", "exit 0")
        self.repo = self._copy_repo()
        return self

    def clone(self, root: Path) -> "Sandbox":
        """A private copy-on-write clone of this tree at `root`, which may already exist.

        A home bootstrap.sh ran in names this tree in absolute links and config files; the clone's
        copy names the clone instead, as if bootstrap.sh had run there.
        """
        root.mkdir(exist_ok=True)
        for entry in self.root.iterdir():
            clone_tree(entry, root / entry.name)
        clone = Sandbox(root)
        clone._repoint(self.root)
        return clone

    def _repoint(self, old: Path) -> None:
        # Realpath first: bootstrap.sh writes /private/var/... as well as /var/..., and the realpath
        # contains the plain spelling.
        swaps = [(os.path.realpath(old), os.path.realpath(self.root)), (str(old), str(self.root))]
        for top in self.root.iterdir():
            # The checkout copy names no sandbox, and walking it would cost more than the clone.
            if top.name == "repo":
                continue
            for d, dirs, files in os.walk(top):
                for path in (Path(d, name) for name in dirs + files):
                    if path.is_symlink():
                        target = new = os.readlink(path)
                        for a, b in swaps:
                            new = new.replace(a, b)
                        if new != target:
                            path.unlink()
                            path.symlink_to(new)
                    elif path.is_file():
                        data = new_data = path.read_bytes()
                        for a, b in swaps:
                            new_data = new_data.replace(os.fsencode(a), os.fsencode(b))
                        if new_data != data:
                            st = path.stat()
                            path.write_bytes(new_data)
                            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

    def stub(self, name: str, body: str) -> None:
        """Puts a /bin/sh script called `name` first on bootstrap.sh's PATH."""
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def home(self, name: str) -> Path:
        """A HOME holding what bootstrap.sh expects to find already: ~/.local/bin and ~/AGENTS.md."""
        home = self.root / name
        (home / ".local/bin").mkdir(parents=True)
        (home / "AGENTS.md").touch()
        return home

    def _copy_repo(self) -> Path:
        """A committed copy of this checkout, so a clean-tree check does not depend on your working
        tree and a stray write lands in the copy.

        The copy holds what `git add -A` would commit: tracked and untracked files, not ignored ones.
        """
        copy = self.root / "repo"
        listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                capture_output=True, text=True, timeout=30, check=True).stdout
        for rel in filter(None, listed.split("\0")):
            src = REPO / rel
            # Tracked but deleted in the working tree.
            if not os.path.lexists(src):
                continue
            (copy / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, copy / rel, follow_symlinks=False)
        for rel, text in NO_SKILL_SOURCES.items():
            (copy / rel).write_text(text)
        self.git(copy, "init", "-q")
        # A clone has new inodes and ctimes; without these its first status re-reads every file.
        self.git(copy, "config", "core.checkStat", "minimal")
        self.git(copy, "config", "core.trustCtime", "false")
        self.git(copy, "add", "-A")
        self.git(copy, "commit", "-qm", "copy")
        return copy

    def commit(self, files: dict[str, str]) -> None:
        """Rewrites repo-relative `files` in the copy and commits them, so the copy stays clean.

        Call it before the first run: `add -A` would also commit what a run left in the copy.
        """
        for rel, text in files.items():
            (self.repo / rel).write_text(text)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-qm", "override")

    @staticmethod
    def points_at(link: Path) -> str | None:
        """Where `link` points, one hop and absolute; None when it is not a link."""
        if not link.is_symlink():
            return None
        return os.path.abspath(os.path.join(os.path.realpath(link.parent), os.readlink(link)))

    @staticmethod
    def git(repo: Path, *args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                               "-c", "commit.gpgsign=false", *args], stdout=subprocess.PIPE, text=True, timeout=60,
                              check=True).stdout

    def result(self, home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Runs bootstrap.sh as `home`'s user; stdout holds stdout and stderr interleaved."""
        cmd = [str(self.repo / "bootstrap.sh"), *args]
        with subprocess.Popen(
            cmd,
            # No installed apps: the iTerm2 and Warp checks would otherwise judge this machine.
            env={**os.environ, "HOME": str(home), "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                 "BOOTSTRAP_APPS_DIR": str(self.apps), **(env or {})},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            # Its own process group, so a timeout also stops what bootstrap.sh started.
            start_new_session=True,
        ) as proc:
            try:
                out = proc.communicate(timeout=TIMEOUT)[0]
            except subprocess.TimeoutExpired:
                # Everything in the group may have exited just as the timeout hit.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                raise
        return subprocess.CompletedProcess(cmd, proc.returncode, out)

    def check(self, home: Path, name: str, *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Run one validator owned by dt without bootstrapping the fixture home."""
        return subprocess.run(['bash', str(self.repo / 'lib/check.sh'), name],
                              env={**os.environ, 'HOME': str(home),
                                   'PATH': f"{self.bin}{os.pathsep}{os.environ['PATH']}", **(env or {})},
                              capture_output=True, text=True, timeout=TIMEOUT)

    def run(self, home: Path, *args: str, env: dict[str, str] | None = None) -> str:
        """Runs bootstrap.sh as `home`'s user and returns stdout and stderr interleaved."""
        return self.result(home, *args, env=env).stdout


@pytest.fixture(scope="session")
def sandbox_base(build_once: Callable[[str, Callable[[Path], object]], Sandbox]) -> Sandbox:
    if sys.platform != "darwin":
        pytest.skip("bootstrap.sh is macOS only")
    return build_once("sandbox", Sandbox.build)


@pytest.fixture
def sandbox(sandbox_base: Sandbox, tmp_path: Path) -> Sandbox:
    return sandbox_base.clone(tmp_path)


def built_once(shared: Path, name: str, build: Callable[[Path], object]) -> Sandbox:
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
    return Sandbox(root)


@pytest.fixture(scope="session")
def build_once(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, Callable[[Path], object]], Sandbox]:
    """build_once(name, build): a tree built once per run, in the temp dir every worker shares.

    Session scope alone builds once per worker, so a costly tree its cases spread over would be built N times.
    """
    base = tmp_path_factory.getbasetemp()
    # Under xdist each worker's basetemp is a child of the run's.
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    return lambda name, build: built_once(shared, name, build)


# Every test whose fixture closure holds sandbox runs bootstrap.sh, so it is e2e with no per-file mark,
# and the in-process tests in the same module stay in the ticket loop. tryfirst: before -m deselects.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if item.path.is_relative_to(here) and "sandbox" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.e2e)
