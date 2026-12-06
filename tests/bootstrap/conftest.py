"""The sandbox fixture for tests that run bootstrap.sh against a throwaway HOME.

The tree is built once per pytest run, shared by every xdist worker, and cloned into each test's tmp_path.
"""

import contextlib
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import freebuff_stub
import pytest
from secrets_box import Box, load_cli
from shared_tree import build_once_for, clone_renamed

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linux/tests/fixtures"))  # link-ok: the shared doubles live with the Linux layer tests
import mwg_stub  # noqa: E402
from skills_stub import install_step, pin_stub_skill  # noqa: E402  # link-ok: the shared doubles live with the Linux layer tests

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("impact", REPO / "lib/tools/impact.py")  # link-ok: base package owns the repository tooling
assert _spec and _spec.loader
impact = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(impact)
# A real run takes seconds; this only keeps a hung bootstrap from stalling the suite.
TIMEOUT = 300


class Sandbox:
    """A temp dir whose bin/ shadows each external command bootstrap.sh runs, a committed copy of this
    checkout whose bootstrap.sh runs, and homes to run it in. Built once per process, cloned per test."""

    # The checkout copies made since the last test ended, for test-impact to be told what was read in each.
    copies: list[Path] = []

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
        # Answers mwg_status with the pinned version, so mwg_install never reaches npm.
        self.stub("modern-web-guidance", mwg_stub.body())
        # home() answers the python-tooling check, so this is only a guard against a download.
        self.stub("uv", "exit 0")
        # utils/lib/skills.sh drives skillshare; without this stub a run would call the real binary against
        # the throwaway HOME, which has no config. It records each call's argv to $HOME/skillshare-calls,
        # answers `diff --json` with no targets, so `status` parses it as in sync, and on `install` writes
        # the stub skill the copy pins (bin/ and repo/ are siblings in the base and in every clone), so a
        # run installs then syncs as on a fresh machine and stays offline.
        self.repo, names = self._copy_repo()
        self.stub("skillshare", 'echo "$*" >> "$HOME/skillshare-calls"\n'
                                '[ "$1" = diff ] && echo \'{"targets":[]}\'\n'
                                + install_step(names, '"$(dirname "$0")/../repo/skills"') + 'exit 0')
        return self

    def clone(self, root: Path) -> "Sandbox":
        """A private copy-on-write clone of this tree at `root`, which may already exist.

        A home bootstrap.sh ran in names this tree in absolute links and config files; the clone's
        copy names the clone instead, as if bootstrap.sh had run there.
        """
        # The checkout copy names no sandbox, and walking it would cost more than the clone.
        clone_renamed(self.root, root, skip=("repo",))
        Sandbox.copies.append(root / "repo")
        return Sandbox(root)

    def stub(self, name: str, body: str) -> None:
        """Puts a /bin/sh script called `name` first on bootstrap.sh's PATH."""
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    @staticmethod
    def tooling_python(home: Path) -> None:
        """The uv-managed tooling interpreter (lib/python_runtime.py) as its version probe sees it, so
        bootstrap.sh's python-tooling step passes without uv downloading anything."""
        runtime = home / ".local/bin/python3.12"
        runtime.parent.mkdir(parents=True, exist_ok=True)
        runtime.write_text('#!/bin/sh\n[ "$1" = -c ] && { echo 3.12; exit 0; }\nexec python3 "$@"\n')
        runtime.chmod(0o755)

    def home(self, name: str) -> Path:
        """A HOME holding what bootstrap.sh expects to find already: ~/.local/bin, ~/AGENTS.md and the
        builds it would otherwise fetch."""
        home = self.root / name
        (home / ".local/bin").mkdir(parents=True)
        (home / "AGENTS.md").touch()
        self.tooling_python(home)
        freebuff_stub.install(home)
        return home

    def _copy_repo(self) -> tuple[Path, list[str]]:
        """A committed copy of this checkout, so a clean-tree check does not depend on your working
        tree and a stray write lands in the copy; returned with the skill names it pins to the stub.

        The copy holds what `git add -A` would commit: tracked and untracked files, not ignored ones.
        """
        copy = self.root / "repo"
        impact.copy_checkout(REPO, copy)
        self.git(copy, "init", "-q")
        # A clone has new inodes and ctimes; without these its first status re-reads every file.
        self.git(copy, "config", "core.checkStat", "minimal")
        self.git(copy, "config", "core.trustCtime", "false")
        self.git(copy, "add", "-A")
        self.git(copy, "commit", "-qm", "copy")
        # `git add` read every file to commit it, which says nothing about what a test needs of the copy; from
        # here on test-impact counts a read in it. The pin is the first: it reads the file it rewrites.
        impact.mark_unread(REPO, copy)
        names = pin_stub_skill(copy)
        self.git(copy, "commit", "-q", "--amend", "-am", "copy")
        return copy, names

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
        return self._as_user([str(self.repo / "bootstrap.sh"), *args], home, env)

    def dt(self, home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Runs the copy's dt (a verb such as `pack add`) as `home`'s user, like result()."""
        return self._as_user([sys.executable, "-B", str(self.repo / "utils/tools/dt.py"), *args], home,
                             {"DT_REPO": str(self.repo), **(env or {})})

    def admin(self, home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Runs one utils/lib/admin.sh action (fix-links, which no user command exposes) like result()."""
        return self._as_user([str(self.repo / "utils/lib/admin.sh"), *args], home, env)

    def _as_user(self, cmd: list[str], home: Path, env: dict[str, str] | None) -> subprocess.CompletedProcess[str]:
        with subprocess.Popen(
            cmd,
            # No installed apps: the iTerm2 check would otherwise judge this machine.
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
        return subprocess.run(['bash', str(self.repo / 'utils/lib/check.sh'), name],
                              env={**os.environ, 'HOME': str(home),
                                   'PATH': f"{self.bin}{os.pathsep}{os.environ['PATH']}", **(env or {})},
                              capture_output=True, text=True, timeout=TIMEOUT)

    def run(self, home: Path, *args: str, env: dict[str, str] | None = None) -> str:
        """Runs bootstrap.sh as `home`'s user and returns stdout and stderr interleaved."""
        return self.result(home, *args, env=env).stdout


class Phase:
    """Functions from shell libraries (`libs`, repo-relative .sh paths) run in one bash under a throwaway
    HOME, for a case that tests one phase of bootstrap.sh without paying for the rest. Its REPO holds copies of only the paths the case names,
    so a write through a link lands in the copy, and a link source that is not named dangles."""

    def __init__(self, root: Path, libs: tuple[str, ...], paths: tuple[str, ...]) -> None:
        self.root, self.libs = root, libs
        self.home, self.repo = root / "home", root / "repo"
        self.home.mkdir()
        self.repo.mkdir()
        for rel in paths:
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            if (REPO / rel).is_dir():
                shutil.copytree(REPO / rel, self.repo / rel, symlinks=True)
            else:
                shutil.copy2(REPO / rel, self.repo / rel)

    def run(self, script: str, *args: str, dry: bool = False,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Runs `script` (with `args` as $1...) after bootstrap.sh's shell options and `libs`.

        A failing phase comes back as its returncode and output, never raised; stdout holds stderr too.
        """
        sources = "; ".join(f'. "{REPO}/{lib}"' for lib in self.libs)
        return subprocess.run(
            ["bash", "-c", f"set -euo pipefail; {sources}; {script}", "phase", *args], stdin=subprocess.DEVNULL,
            timeout=TIMEOUT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env={**os.environ, "HOME": str(self.home), "REPO": str(self.repo), "DRY": str(int(dry)),
                 "CC_RULES_SRC": str(self.repo / "config/cc-safety-net/rules"),
                 "GITCONFIG_SRC": str(self.repo / "git/gitconfig"),
                 "GH_GUARD_SRC": str(self.repo / "git/gh-guard.sh"),
                 "VAULT_IGNORE_SRC": str(self.repo / "obsidian/vault.gitignore"),
                 "FREEBBUFF_BUILD_SRC": str(self.repo / "freebuff/build-herdr.sh"),
                 "MCP_TEMPLATE_SRC": str(self.repo / "skills/sync/references/mcp.example.json"),
                 "SKILLS_LIB": "utils/lib/skills.sh",
                 "PACKS_LIB": str(self.repo / "utils/lib/packs.sh"),
                 "STAMP": "20261104-000000", **(env or {})})

    def points_at(self, rel: str) -> str | None:
        return Sandbox.points_at(self.home / rel)


@pytest.fixture
def phase(tmp_path: Path) -> Callable[..., Phase]:
    """`phase(*paths, libs=...)`: a Phase holding copies of repo-relative `paths`, running with `libs` sourced.

    The test file names its libs (no default here), so the suites map ties each test to the libs it uses."""
    def make(*paths: str, libs: tuple[str, ...]) -> Phase:
        return Phase(tmp_path, libs, paths)
    return make


@pytest.fixture(scope="session", name="build_once")
def build_once_fixture(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, Callable[[Path], object]], Path]:
    """The sandbox repo copy is built once per run, however many workers ask for it."""
    return build_once_for(tmp_path_factory)


@pytest.fixture(scope="session")
def sandbox_tree(build_once: Callable[[str, Callable[[Path], object]], Path]) -> Iterator[Sandbox]:
    base = Sandbox(build_once("sandbox", Sandbox.build))
    yield base
    impact.report_reads(REPO, base.repo)


@pytest.fixture(scope="session")
def sandbox_base(request: pytest.FixtureRequest) -> Sandbox:
    if sys.platform != "darwin":
        pytest.skip("bootstrap.sh is macOS only")
    base: Sandbox = request.getfixturevalue("sandbox_tree")
    return base


# A test's clones go with its tmp_path, so test-impact is told what was read in them before the fixtures
# are torn down: a clone starts with the access times of the tree it was cloned from.
@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown() -> None:
    while Sandbox.copies:
        impact.report_reads(REPO, Sandbox.copies.pop())


@pytest.fixture
def sandbox(sandbox_base: Sandbox, tmp_path: Path) -> Sandbox:
    return sandbox_base.clone(tmp_path)


# Every test whose fixture closure holds sandbox runs bootstrap.sh, so it is e2e with no per-file mark,
# and the in-process tests in the same module stay in the ticket loop. tryfirst: before -m deselects.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if item.path.is_relative_to(here) and "sandbox" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.e2e)


@pytest.fixture(scope="module")
def secrets_box(tmp_path_factory: pytest.TempPathFactory) -> Box:
    """One secrets HOME per module and worker, for tests that only read it (secrets_box.py)."""
    return Box(tmp_path_factory.mktemp("secrets"))


@pytest.fixture
def secrets_fresh(tmp_path: Path) -> Box:
    """A secrets HOME this test may change."""
    return Box(tmp_path)


@pytest.fixture(scope="module")
def secrets_cli() -> Any:
    return load_cli()


@pytest.fixture
def secrets_home(secrets_fresh: Box, monkeypatch: pytest.MonkeyPatch) -> Path:
    """secrets_fresh's root as this process's HOME, for tests that call bin/secrets.py's functions."""
    monkeypatch.setenv("HOME", str(secrets_fresh.root))
    return secrets_fresh.root
