"""git/tidy.py against real git: gather, act and the installed `git tidy` entry point.

One origin, clone and set of worktrees is built per session with `git fast-import` and copied per
test with `cp -c` (an APFS clone), so a test starts few processes beyond what tidy itself starts.
tidy_test.py holds the decision table, in-process.
"""

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "git"))

OLD = 7200  # seconds before the build: outside any freshness window

# Branch: (how it reached main, commits, remote branch deleted, tip committed now, worktree).
# Worktrees carry what only a worktree has (dirt, .agent-local, a caller inside, removal); loose
# branches carry the merge evidence, which tidy gathers the same way for both.
WORLD = {
    "dirty": ("merge", 1, False, False, True),
    "recent": ("merge", 1, False, True, True),
    "handoff": ("merge", 1, True, False, True),
    # Fresh, but its remote branch is gone; .agent-local holds only logs and the notes link.
    "scratch": ("merge", 1, True, True, True),
    "mine": ("merge", 1, True, False, True),  # the caller's shell is in it
    "busy": ("merge", 1, True, False, True),  # another session's process is in it
    "stale": ("merge", 1, True, False, False),
    "squashed": ("squash", 1, True, False, False),  # main has an equivalent patch
    "multi": ("squash", 2, False, False, False),  # two commits squashed: only the merged PR shows it
    "onward": ("squash", 3, False, False, False),  # its PR merged at commit 2, then commit 3 was pushed
    "open": ("none", 1, False, False, False),  # its PR was merged into another branch, not main
    "base": ("none", 1, False, False, False),  # named like the primary's file "base", which once made git log fatal
    # Never pushed from here: no branch.<name>.remote, as after `git push origin HEAD` without -u.
    "unpushed": ("squash", 1, True, False, False),  # main has an equivalent patch
    "elsewhere": ("squash", 2, True, False, False),  # a merged PR holds its tip
    "wip": ("none", 1, True, False, False),  # commits main lacks
}
UNPUSHED = ("unpushed", "elsewhere", "wip")


def git(cwd: Path, *args: str, env: dict[str, str] | None = None, input: str | None = None) -> str:
    """git's stdout. A failure raises with git's stderr, which CalledProcessError's message leaves out."""
    r = subprocess.run(["git", *args], cwd=cwd, env=env, input=input, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} exited {r.returncode} in {cwd}: {r.stderr.strip()}")
    return r.stdout


@dataclass(frozen=True)
class World:
    root: Path

    @property
    def primary(self) -> Path:
        return self.root / "repo"

    def wt(self, name: str) -> Path:
        return self.root / f"wt-{name}"

    def git(self, *args: str) -> str:
        return git(self.primary, *args)


def fast_import_stream(now: int) -> str:
    """main and every WORLD branch, landed on main as WORLD says, as one git fast-import stream."""
    out, marks = [], iter(range(1, 1000))

    def commit(ref: str, files: dict[str, str], parents: list[str], when: int) -> str:
        m = f":{next(marks)}"
        out.append(f"commit {ref}\nmark {m}\ncommitter t <t@t> {when} +0000\ndata {len(m)}\n{m}\n")
        out.extend(f"{'merge' if i else 'from'} {p}\n" for i, p in enumerate(parents))
        out.extend(f"M 100644 inline {path}\ndata {len(body)}\n{body}\n" for path, body in files.items())
        return m

    main = commit("refs/heads/main", {"base": "base\n"}, [], now - OLD)
    for name, (how, count, _, recent, _) in WORLD.items():
        tip, files = main, {}
        for i in range(1, count + 1):
            files[f"{name}{i}"] = f"{name}{i}\n"
            tip = commit(f"refs/heads/{name}", {f"{name}{i}": f"{name}{i}\n"}, [tip], now if recent else now - OLD)
            if i == 2:
                out.append(f"reset refs/tags/pr-{name}\nfrom {tip}\n")  # the merged PR's head
        if how == "merge":
            main = commit("refs/heads/main", files, [main, tip], now - OLD)
        elif how == "squash":
            main = commit("refs/heads/main", {k: v for k, v in files.items() if k != "onward3"}, [main], now - OLD)
    return "".join(out) + "done\n"


def git_env(home: Path) -> dict[str, str]:
    """Only this repo's git/ignore, so .agent-local/ is ignored as on an installed machine; no hooks.
    No reflogs and one pack per push keep the world small, and each copy of it cheap."""
    gitconfig = home / "gitconfig"
    if not gitconfig.exists():
        gitconfig.write_text(f"[user]\n\tname = t\n\temail = t@t\n[init]\n\tdefaultBranch = main\n"
                             f"[core]\n\texcludesFile = {REPO / 'git/ignore'}\n\tlogAllRefUpdates = false\n"
                             "[transfer]\n\tunpackLimit = 1\n")
    return {**os.environ, "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1"}


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> World:
    world = World(Path(os.path.realpath(tmp_path_factory.mktemp("tidy-world"))))
    env = git_env(world.root.parent)

    def run(*args: str, input: str | None = None) -> str:
        return git(world.primary, *args, env=env, input=input)

    origin = world.root / "origin.git"
    world.primary.mkdir()
    run("init", "-q", "--template=")
    run("fast-import", "--quiet", "--done", input=fast_import_stream(int(time.time())))
    heads = dict(line.split() for line in run("for-each-ref", "--format=%(refname:lstrip=2) %(objectname)").splitlines())
    live = ["main"] + [n for n, (_, _, gone, _, _) in WORLD.items() if not gone]
    config = f'[remote "origin"]\n\turl = {origin}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
    config += "".join(f'[branch "{n}"]\n\tremote = origin\n\tmerge = refs/heads/{n}\n'
                      for n in ["main", *WORLD] if n not in UNPUSHED)
    # cut tracks origin/main, as `git worktree add -b cut <p> origin/main` does; fresh tracks nothing.
    config += '[branch "cut"]\n\tremote = origin\n\tmerge = refs/heads/main\n'
    with open(world.primary / ".git/config", "a") as f:
        f.write(config)
    refs = "".join(f"update refs/remotes/origin/{h} {heads[h]}\n" for h in live)
    refs += f"update refs/heads/cut {heads['main']}\nupdate refs/heads/fresh {heads['main']}\n"
    run("update-ref", "--stdin", input=refs + "".join(f"delete refs/tags/{t}\n" for t in heads if t.startswith("pr-")))
    # origin holds main and the branches not deleted on merge. A local clone hardlinks, unlike a push.
    run("clone", "-q", "--bare", "--template=", str(world.primary), str(origin))
    gone = [n for n in heads if n not in live and not n.startswith("pr-")] + ["cut", "fresh"]
    git(origin, "update-ref", "--stdin", env=env, input="".join(f"delete refs/heads/{n}\n" for n in gone))
    run("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    run("reset", "-q", "--hard")  # fast-import wrote objects and refs, not the work tree
    # One at a time: an add lists the other worktrees and dies (128) on a commondir that a
    # concurrent add has created but not yet written.
    for name in [n for n, s in WORLD.items() if s[4]]:
        run("worktree", "add", "-q", str(world.wt(name)), name)
    (world.wt("dirty") / "wip").write_text("wip\n")
    for path in ("handoff/h.md", "logs/run.log"):
        owner = world.wt("handoff" if path.startswith("handoff") else "scratch") / ".agent-local" / path
        owner.parent.mkdir(parents=True)
        owner.write_text("state\n")
    (world.root / "vault").mkdir()
    (world.root / "vault/n.md").write_text("note\n")
    (world.wt("scratch") / ".agent-local/notes").symlink_to("../../vault")  # relative, so copies keep it
    (world.primary / "base").write_text("parked\n")
    run("stash", "push", "-q", "-m", "parked")
    # The merged PRs' records, by commit: the base each was merged into.
    (world.root / "prs" / "merged").mkdir(parents=True)
    for tip, base in [(heads["multi"], "main"), (heads["pr-onward"], "main"), (heads["elsewhere"], "main"),
                      (heads["open"], "feature")]:
        (world.root / "prs" / "merged" / tip).write_text(base + "\n")
    return world


@pytest.fixture(scope="session")
def bin_dir(tmp_path_factory) -> Path:
    """Stubs written once: a new executable's first run costs ~50 ms on macOS (the exec policy check)."""
    d = tmp_path_factory.mktemp("bin")
    # Fake gh: `api repos/{owner}/{repo}/commits/<sha>/pulls` prints what its --jq would, the bases of the
    # merged PRs recorded in $TIDY_PRS/merged/<sha>; a commit with none is GitHub's 422.
    (d / "gh").write_text('#!/bin/sh\ncase $2 in */commits/*/pulls) sha=${2#*/commits/}; sha=${sha%/pulls} ;; esac\n'
                          'cat "$TIDY_PRS/merged/$sha" 2>/dev/null || exit 1\n')
    (d / "git-tidy").symlink_to(REPO / "git/tidy.sh")  # as utils/lib/links.sh installs it
    (d / "noauth").mkdir()
    (d / "noauth/gh").write_text('#!/bin/sh\necho "gh auth login" >&2\nexit 4\n')
    for stub in (d / "gh", d / "noauth/gh"):
        stub.chmod(0o755)
    return d


@pytest.fixture
def tools(built, bin_dir, monkeypatch) -> None:
    """git's config, the stubs, and the PR records, for tidy and for the test's own git calls."""
    for name, value in git_env(built.root.parent).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("TIDY_PRS", str(built.root / "prs"))
    monkeypatch.setenv("GIT_TIDY_FRESH_SECS", "600")


@pytest.fixture
def world(built, tools, tmp_path) -> World:
    """A private copy of the built clone and worktrees, rewritten to its new paths. They fetch from
    the built origin, which nothing writes."""
    copy = World(Path(os.path.realpath(tmp_path)))
    reflink = ["-c"] if sys.platform == "darwin" else ["--reflink=auto"]
    parts = [str(p) for p in built.root.iterdir() if p.name not in ("origin.git", "prs")]
    subprocess.run(["cp", *reflink, "-R", *parts, str(copy.root)], check=True)
    for path in [*copy.primary.glob(".git/worktrees/*/gitdir"), *copy.root.glob("wt-*/.git")]:
        path.write_text(path.read_text().replace(str(built.root), str(copy.root)))
    return copy


@pytest.fixture
def other_session(world):
    """A process in wt-busy that is no parent of tidy, as another session's harness is between its
    commands, when no shell of it runs there."""
    p = subprocess.Popen(["sleep", "60"], cwd=world.wt("busy"))
    yield p
    p.kill()
    p.wait()


def git_tidy(world: World, *args: str) -> tuple[int, str, list[str]]:
    """`git -C <primary> tidy` from a shell in wt-mine, the way a session runs it after a merge. The
    shell stays git's parent (no exec of the last command), as an interactive one does."""
    r = subprocess.run(["sh", "-c", 'p=$1; shift; git -C "$p" tidy "$@"; :', "sh", str(world.primary), *args],
                       cwd=world.wt("mine"), capture_output=True, text=True, timeout=60)
    return r.returncode, r.stderr, sorted(re.sub(r"\(.+ ago\)", "(ago)", line) for line in r.stdout.splitlines())


def snapshot(world: World) -> tuple[list[str], str, str]:
    """The worktrees on disk, every branch and the stash with their commits, and the primary's HEAD."""
    refs = world.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/stash")
    return sorted(p.name for p in world.root.glob("wt-*")), refs, (world.primary / ".git/HEAD").read_text()


@pytest.mark.slow
def test_git_tidy_from_a_worktree_after_a_merge(world, other_session):
    w = world.root
    removed = [f"removed worktree {w}/wt-scratch", *(f"removed branch {n}" for n in (
        "scratch", "stale", "squashed", "multi", "unpushed", "elsewhere"))]
    kept = [
        f"keep {w}/wt-mine: you are in it (this shell or a parent process)",
        f"keep {w}/wt-busy: in use by sleep (pid {other_session.pid})",
        f"keep {w}/wt-dirty: uncommitted work",
        f"keep {w}/wt-recent: committed in the last 10 min",
        f"keep {w}/wt-handoff: .agent-local has handoff/; move them to {w}/repo/.agent-local or delete them",
        "keep branch onward: not merged into origin/main",
        "keep branch open: not merged into origin/main",
        "keep branch base: not merged into origin/main",
        "keep branch cut: never pushed",
        "keep branch wip: never pushed",
        "keep branch fresh: never pushed",
        "keep stash stash@{0} (ago): On main: parked",
    ]
    before = snapshot(world)
    assert git_tidy(world, "-n") == (0, "", sorted(kept + [r.replace("removed", "would remove") for r in removed]))
    assert snapshot(world) == before
    assert git_tidy(world) == (0, "", sorted(kept + removed))
    worktrees, refs, head = snapshot(world)
    assert worktrees == [f"wt-{n}" for n in ("busy", "dirty", "handoff", "mine", "recent")]
    assert sorted(line.split()[0] for line in refs.splitlines()) == [f"refs/heads/{n}" for n in (
        "base", "busy", "cut", "dirty", "fresh", "handoff", "main", "mine", "onward", "open", "recent", "wip")] + [
        "refs/stash"]
    assert head == "ref: refs/heads/main\n"
    assert (w / "vault/n.md").read_text() == "note\n"


# @pytest.mark.slow
# def test_a_dangling_origin_head_falls_back_to_origin_main_and_no_base_merges_nothing(built, tools, tmp_path,
#                                                                                     monkeypatch, capsys):
#     world = World(tmp_path)
#     world.primary.mkdir()
#     reflink = "-c" if sys.platform == "darwin" else "--reflink=auto"
#     subprocess.run(["cp", reflink, "-R", str(built.primary / ".git"), str(world.primary)], check=True)  # refs only
#     monkeypatch.chdir(world.primary)
#     world.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/retired")
#     assert tidy.resolve_base() == ("origin/main", True)
#     assert "origin/retired no longer exists, using origin/main" in capsys.readouterr().err
#     world.git("update-ref", "-d", "refs/remotes/origin/main")
#     assert tidy.resolve_base() == ("origin/main", False)
#     assert "origin/main does not exist; nothing counts as merged" in capsys.readouterr().err


# def test_without_a_working_gh_no_pr_counts_as_merged(built, tools, bin_dir, monkeypatch):
#     multi = built.git("rev-parse", "multi").strip()
#     assert tidy.in_merged_pr(multi, "main")
#     # A PR merged into another branch is not in main.
#     assert not tidy.in_merged_pr(built.git("rev-parse", "open").strip(), "main")
#     assert not tidy.in_merged_pr(built.git("rev-parse", "wip").strip(), "main")  # GitHub has never seen it
#     monkeypatch.setenv("PATH", f"{bin_dir / 'noauth'}{os.pathsep}{os.environ['PATH']}")
#     assert not tidy.in_merged_pr(multi, "main")
#     monkeypatch.setenv("PATH", str(built.root / "prs"))  # no gh anywhere on it
#     assert not tidy.in_merged_pr(multi, "main")


# @pytest.mark.skipif(not Path("/usr/bin/python3").exists(), reason="no system python3")
# def test_tidy_loads_on_the_system_python3():
#     # macOS's is 3.9; ruff's py39 target checks syntax, not what runs at import.
#     r = subprocess.run(["/usr/bin/python3", "-I", str(REPO / "git/tidy.py"), "-h"], capture_output=True, text=True)
#     assert (r.returncode, r.stderr) == (2, "usage: git tidy [-n]\n")
