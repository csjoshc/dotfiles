#!/usr/bin/env python3
"""git tidy: remove worktrees and branches whose work already reached origin's default branch,
and list what needs a person (uncommitted work, unmerged branches, stashes). Drops nothing else.

Usage: git tidy [-n]   (-n shows what would be removed)

gather() reads the repo with a few batched git calls, plan() decides without touching anything,
and act() removes, re-checking each worktree first. tests/git/tidy_test.py drives plan() and act()
in-process; tests/git/tidy_git_test.py runs the rest against real git. Keeps to Python 3.9: macOS's
/usr/bin/python3 may be the one on PATH (ruff checks it, see pyproject.toml).

The /todo helper (skills/todo/scripts/todo.py) loads this file for the guards its own cleanup must share:
inside(), durable_entries() and processes(), with the Process they return. Renaming one breaks a landing.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Iterable, TypeVar, Union

K = TypeVar("K")
R = TypeVar("R")

# .agent-local entries that outlive the branch belong in the primary; scratch beside them may go.
# notes/ counts only as a real directory, a second copy the vault never got; the link is skipped.
DURABLE = ("handoff/", "memory.md", "notes/", "plan/", "tickets/")
BRANCH_FORMAT = "%00".join(("%(refname:lstrip=2)", "%(objectname)", "%(upstream:short)", "%(upstream:track)",
                            "%(committerdate:unix)", "%(worktreepath)"))


@dataclass(frozen=True)
class Worktree:
    path: str
    branch: str = ""  # '' when detached


@dataclass(frozen=True)
class Branch:
    name: str
    head: str = ""
    upstream: str = ""  # '' when none
    gone: bool = False  # the upstream was deleted on the remote, as a merged PR's branch is
    committed: int = 0  # the tip's committer date
    worktree: str = ""  # where it is checked out; '' when nowhere
    remote: bool = False  # branch.<name>.remote is set
    ancestor: bool = False  # every commit is in base


@dataclass(frozen=True)
class Evidence:
    """What a branch with commits of its own has to show they reached base, pushed or not."""

    patches_in_base: bool = False  # git cherry: base has an equivalent patch for every commit
    in_merged_pr: bool = False  # gh: a PR merged into base contains the tip, so a squash of several commits too


@dataclass(frozen=True)
class Process:
    pid: int
    ppid: int
    command: str
    cwd: str  # '' when it cannot be read


@dataclass(frozen=True)
class Facts:
    primary: str
    base: str
    base_exists: bool
    now: int
    fresh: int  # a commit this recent may belong to a live session
    cwds: tuple[str, ...] = ()  # where tidy and its parents run
    others: tuple[Process, ...] = ()  # every other process this user can see
    worktrees: tuple[Worktree, ...] = ()
    branches: dict[str, Branch] = field(default_factory=dict)
    dirty: frozenset[str] = frozenset()  # worktree paths with uncommitted work
    durable: dict[str, tuple[str, ...]] = field(default_factory=dict)  # worktree path: DURABLE entries it holds
    stashes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Keep:
    line: str


@dataclass(frozen=True)
class Drop:
    worktree: str  # '' for a branch checked out nowhere
    branch: str
    head: str = ""  # the commit plan() saw; act() keeps the worktree if the branch has moved


Step = Union[Keep, Drop]


# Decide: pure functions of what gather() read.

def pushed(b: Branch, base: str) -> bool:
    """A branch cut from base tracks it, which is not a push of its own."""
    return b.remote and b.upstream != base


def merged(b: Branch, facts: Facts, evidence: dict[str, Evidence]) -> bool:
    """Every commit is in base, or has an equivalent patch there (squash of one commit), or GitHub
    says a PR merged into base contains the tip (squash of several). Whether it was pushed from here
    matters only without commits of its own: that branch is at a commit base has, as a session that
    has not committed yet is, so it counts once pushed and not before."""
    if not facts.base_exists:
        return False
    if b.ancestor:
        return pushed(b, facts.base)
    e = evidence.get(b.name, Evidence())
    return e.patches_in_base or e.in_merged_pr


def linked(facts: Facts) -> list[Worktree]:
    return [w for w in facts.worktrees if w.path != facts.primary]


def loose(facts: Facts) -> list[Branch]:
    """Branches checked out nowhere, except base's own."""
    default = facts.base.split("/", 1)[-1]
    return [b for b in facts.branches.values() if not b.worktree and b.name != default]


def inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root + "/")


def held_back(w: Worktree, facts: Facts) -> str | None:
    """Why a linked worktree stays whatever its merge state, or None when the merge check decides."""
    if any(inside(d, w.path) for d in facts.cwds):
        return "you are in it (this shell or a parent process)"
    # Another session's harness stays in its worktree between commands, when no shell of it runs there.
    user = next((p for p in facts.others if inside(p.cwd, w.path)), None)
    if user:
        return f"in use by {user.command} (pid {user.pid})"
    # git worktree remove deletes an ignored .worktrees/ inside it, and the worktrees there with it.
    inner = next((o.path for o in facts.worktrees if o.path.startswith(w.path + "/")), None)
    if inner:
        return f"worktree {inner} is inside it"
    if fnmatch.fnmatchcase(w.path, "*/.treehouse/*"):
        # treehouse prune --yes deletes the slot with whatever it holds, so name what to save first.
        held = facts.durable.get(w.path)
        return "treehouse worktree, use treehouse prune" + (f"; {save_advice(held, facts.primary)} first" if held else "")
    if not w.branch:
        return "detached HEAD, check by hand"
    if w.path in facts.dirty:
        return "uncommitted work"
    b = facts.branches.get(w.branch)
    if b is None:
        return f"{w.branch} has no commits yet, check by hand"
    if not b.gone and facts.now - b.committed < facts.fresh:
        return f"committed in the last {facts.fresh // 60} min"
    held = facts.durable.get(w.path)
    if held:
        return f"{save_advice(held, facts.primary)} or delete them"
    return None


def save_advice(held: tuple[str, ...], primary: str) -> str:
    """Where each held DURABLE entry goes. The primary's notes is a link to the vault, so mv of a real
    notes/ onto it fails; its files are merged into the vault instead."""
    files = [e for e in held if e != "notes/"]
    if len(files) == len(held):
        return f".agent-local has {', '.join(held)}; move them to {primary}/.agent-local"
    steps = [f"move {', '.join(files)} to {primary}/.agent-local"] if files else []
    steps.append("merge notes/ into the vault")
    return f".agent-local has {', '.join(held)}; {' and '.join(steps)}"


def triage(facts: Facts) -> list[Keep | tuple[str, Branch]]:
    """A Keep per held-back worktree, else (worktree path, or '' for a loose branch, branch) for merged()."""
    out: list[Keep | tuple[str, Branch]] = []
    for w in linked(facts):
        reason = held_back(w, facts)
        out.append(Keep(f"keep {w.path}: {reason}") if reason is not None else (w.path, facts.branches[w.branch]))
    return out + [("", b) for b in loose(facts)]


def merge_candidates(facts: Facts) -> list[str]:
    """The branches plan() asks merged() about whose answer needs git cherry or gh."""
    if not facts.base_exists:
        return []
    return [t[1].name for t in triage(facts) if not isinstance(t, Keep) and not t[1].ancestor]


def plan(facts: Facts, evidence: dict[str, Evidence]) -> list[Step]:
    steps: list[Step] = []
    for t in triage(facts):
        if isinstance(t, Keep):
            steps.append(t)
            continue
        path, b = t
        if merged(b, facts, evidence):
            steps.append(Drop(path, b.name, b.head))
        elif not pushed(b, facts.base):
            steps.append(Keep(f"keep {path or 'branch ' + b.name}: never pushed"))
        elif path:
            steps.append(Keep(f"keep {path}: {b.name} not merged into {facts.base}"))
        else:
            steps.append(Keep(f"keep branch {b.name}: not merged into {facts.base}"))
    return steps + [Keep(f"keep {s}") for s in facts.stashes]


def ancestors(pid: int, parent: Callable[[int], int]) -> list[int]:
    """pid and its parents, up to but not including init."""
    chain = [pid]
    while (pid := parent(pid)) > 1:
        chain.append(pid)
    return chain


def split_cwds(procs: dict[int, Process], me: int, cwd: str) -> tuple[tuple[str, ...], tuple[Process, ...]]:
    """The cwds of tidy and its parents, and every other process. After `git -C <primary> tidy` or
    `cd <primary>`, the caller's shell or agent harness is still in its worktree."""
    chain = ancestors(me, lambda p: procs[p].ppid if p in procs else 0)
    cwds = (cwd, *(procs[p].cwd for p in chain if p in procs))
    return cwds, tuple(procs[p] for p in sorted(procs) if p not in chain)


# Parse: pure functions of git's output.

def parse_worktrees(porcelain: str) -> tuple[Worktree, ...]:
    found = []
    for record in porcelain.split("\n\n"):
        path = branch = ""
        for line in record.splitlines():
            if line.startswith("worktree "):
                path = line[len("worktree "):]
            elif line.startswith("branch refs/heads/"):
                branch = line[len("branch refs/heads/"):]
        if path:
            found.append(Worktree(path, branch))
    return tuple(found)


def parse_remotes(config_z: str) -> set[str]:
    """Branch names from `git config -z --get-regexp '^branch\\..*\\.remote$'`."""
    keys = (entry.split("\n", 1)[0] for entry in config_z.split("\0") if entry)
    return {k[len("branch."):-len(".remote")] for k in keys}


def parse_branches(refs: str, remotes: set[str], in_base: set[str]) -> dict[str, Branch]:
    branches = {}
    for line in refs.splitlines():
        name, head, upstream, track, committed, worktree = line.split("\0")
        branches[name] = Branch(name, head, upstream, track == "[gone]", int(committed or 0), worktree,
                                name in remotes, name in in_base)
    return branches


def parse_cherry(out: str) -> bool:
    """True when `git cherry` marks no commit '+': base has an equivalent of each."""
    return not any(line.startswith("+") for line in out.splitlines())


def parse_lsof(out: str) -> list[Process]:
    """`lsof -d cwd -FpRcn`: p, R and c lines open each process, and its n line is the cwd."""
    found: list[Process] = []
    fields: dict[str, str] = {}
    for line in out.splitlines():
        tag, value = line[:1], line[1:]
        if tag == "p":
            fields = {}
        fields[tag] = value
        if tag == "n":
            found.append(Process(int(fields["p"]), int(fields.get("R", 0)), fields.get("c", ""), value))
    return found


def parse_proc_stat(stat: str, cwd: str) -> Process:
    """/proc/<pid>/stat is 'pid (command) state ppid ...'; the command may hold spaces or ')'."""
    head, _, tail = stat.rpartition(")")
    pid, _, command = head.partition(" (")
    return Process(int(pid), int(tail.split()[1]), command, cwd)


# Gather: the only reads.

def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """stdout captured; stderr left to the terminal, so git says why it failed."""
    return subprocess.run(["git", *args], stdout=subprocess.PIPE, text=True, check=check)


def at_once(fn: Callable[[K], R], keys: Iterable[K]) -> dict[K, R]:
    """fn of each key. Each call is one subprocess that mostly waits; running them together hides
    the spawn cost."""
    keys = list(keys)
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(keys, pool.map(fn, keys)))


def warn(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def processes(lsof: Callable[[], str] | None = None) -> dict[int, Process]:
    """Every process this user can see, by pid. Removing a worktree a process runs in ends that session.
    lsof replaces the lsof call: the /todo helper passes one that refuses instead of seeing no process."""
    if os.path.isdir("/proc/self"):
        return {p.pid: p for p in map(proc_process, filter(str.isdigit, os.listdir("/proc"))) if p}
    if lsof:
        return {p.pid: p for p in parse_lsof(lsof())}
    # One lsof for every process: about 0.7 s on a loaded Mac, run beside the fetch.
    out = subprocess.run(["lsof", "-d", "cwd", "-FpRcn"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True).stdout
    return {p.pid: p for p in parse_lsof(out)}


def proc_process(pid: str) -> Process | None:
    try:
        with open(f"/proc/{pid}/stat") as f:
            stat = f.read()
    except OSError:
        return None  # exited since the listing
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        cwd = ""  # another user's: its parent link still counts
    return parse_proc_stat(stat, cwd)


def resolve_base() -> tuple[str, bool]:
    """origin's default branch, and whether it exists."""
    head = subprocess.run(["git", "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"],
                          stdout=subprocess.PIPE, text=True)
    base = head.stdout.strip() if head.returncode == 0 else "origin/main"

    def exists(ref: str) -> bool:
        return subprocess.run(["git", "rev-parse", "-q", "--verify", ref], stdout=subprocess.DEVNULL).returncode == 0

    if exists(base):
        return base, True
    # origin/HEAD outlives a deleted default branch; a dangling base would fail every merged check.
    if base != "origin/main":
        warn(f"tidy: {base} no longer exists, using origin/main (repair: git remote set-head origin -a)")
        base = "origin/main"
        if exists(base):
            return base, True
    # tidy.sh read a failed git cherry against a missing base as merged and force-deleted the branch.
    warn(f"tidy: {base} does not exist; nothing counts as merged (repair: git remote set-head origin -a)")
    return base, False


def holds_file(path: str, scratch: str) -> bool:
    """A regular file at or under path. Links are skipped, not followed: removing one loses nothing.
    What cannot be read counts as held, since git worktree remove would delete it unseen.
    The folder scratch is never read, so nothing under it counts."""
    if os.path.islink(path) or path == scratch:
        return False
    try:
        with os.scandir(path) as entries:
            return any(e.is_file(follow_symlinks=False)
                       or (e.is_dir(follow_symlinks=False) and holds_file(e.path, scratch)) for e in entries)
    except NotADirectoryError:
        return os.path.isfile(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def durable_entries(worktree: str) -> tuple[str, ...]:
    root = os.path.join(worktree, ".agent-local")
    # A linked .agent-local is the primary's own; removing the worktree removes only the link.
    if os.path.islink(root):
        return ()
    # tickets/tdd/ holds a ticket build's TOQs (skills/tdd/SCOPING.md), scratch like logs/.
    toqs = os.path.join(root, "tickets", "tdd")
    # treehouse seeds notes as a file naming the vault, so only a notes directory is a copy;
    # a file at any other entry is still state that git worktree remove would delete.
    return tuple(e for e in DURABLE if holds_file(path := os.path.join(root, e.rstrip("/")), toqs)
                 and (e != "notes/" or os.path.isdir(path)))


def is_dirty(path: str) -> bool:
    return bool(subprocess.run(["git", "-C", path, "status", "--porcelain"], stdout=subprocess.PIPE, text=True).stdout)


def gather(dry: bool, fresh: int) -> Facts:
    primary = os.path.dirname(git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    with ThreadPoolExecutor(max_workers=2) as pool:  # overlap lsof with the fetch
        procs = pool.submit(processes)
        stash_list = pool.submit(git, "stash", "list", "--format=stash %gd (%cr): %gs")
        if subprocess.run(["git", "fetch", "-q", "--prune", "origin"], stderr=subprocess.DEVNULL).returncode:
            warn("tidy: fetch failed, using cached remote refs")
        cwds, other_procs = split_cwds(procs.result(), os.getpid(), os.getcwd())
        stashes = tuple(stash_list.result().stdout.splitlines())
    if not dry:
        git("worktree", "prune")
    base, base_exists = resolve_base()
    now = int(time.time())
    worktrees = parse_worktrees(git("worktree", "list", "--porcelain").stdout)
    remotes = parse_remotes(git("config", "-z", "--get-regexp", r"^branch\..*\.remote$", check=False).stdout)
    in_base = set(git("for-each-ref", f"--merged={base}", "--format=%(refname:lstrip=2)",
                      "refs/heads").stdout.splitlines()) if base_exists else set()
    branches = parse_branches(git("for-each-ref", f"--format={BRANCH_FORMAT}", "refs/heads").stdout, remotes, in_base)
    others = [w for w in worktrees if w.path != primary]
    checked = [w.path for w in others if w.branch and not fnmatch.fnmatchcase(w.path, "*/.treehouse/*")]
    dirty = frozenset(p for p, d in at_once(is_dirty, checked).items() if d)
    durable = {w.path: held for w in others if (held := durable_entries(w.path))}
    return Facts(primary, base, base_exists, now, fresh, cwds, other_procs, worktrees, branches, dirty, durable,
                 stashes)


def gather_evidence(facts: Facts) -> dict[str, Evidence]:
    names = merge_candidates(facts)
    default = facts.base.split("/", 1)[-1]

    def patches_in_base(name: str) -> bool:
        r = git("cherry", facts.base, name, check=False)
        return r.returncode == 0 and parse_cherry(r.stdout)

    local = at_once(patches_in_base, names)
    asked = at_once(lambda n: in_merged_pr(facts.branches[n].head, default), [n for n in names if not local[n]])
    return {n: Evidence(local[n], asked.get(n, False)) for n in names}


def in_merged_pr(sha: str, base: str) -> bool:
    """True when GitHub lists a merged PR into `base` that contains the commit. A PR merged into
    another branch does not count. No gh, no auth, no network, or a commit GitHub has never seen
    (422) reads as no, so the local checks decide."""
    gh = shutil.which("gh")
    if gh is None:
        return False
    r = subprocess.run([gh, "api", f"repos/{{owner}}/{{repo}}/commits/{sha}/pulls", "--jq",
                        ".[] | select(.merged_at != null) | .base.ref"],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return r.returncode == 0 and base in r.stdout.split("\n")


# Act: the only writes.

def changed_since_plan(s: Drop) -> bool:
    """A session may have committed or written a handoff while gather() ran the slow calls."""
    head = git("rev-parse", "-q", "--verify", f"refs/heads/{s.branch}", check=False).stdout.strip()
    return head != s.head or bool(durable_entries(s.worktree))


def act(steps: list[Step], dry: bool) -> bool:
    """Prints each step as it runs; False when git refused one (it says why)."""
    ok = True
    for s in steps:
        if isinstance(s, Keep):
            print(s.line)
            continue
        if s.worktree:
            if dry:
                print(f"would remove worktree {s.worktree}")
            elif changed_since_plan(s):
                print(f"keep {s.worktree}: changed while tidy ran; run it again")
                continue
            elif git("worktree", "remove", s.worktree, check=False).returncode == 0:
                print(f"removed worktree {s.worktree}")
            else:
                ok = False
                continue  # the branch stays with its worktree
        if dry:
            print(f"would remove branch {s.branch}")
        elif git("branch", "-q", "-D", s.branch, check=False).returncode == 0:
            print(f"removed branch {s.branch}")
        else:
            ok = False
    return ok


def main(argv: list[str]) -> int:
    if argv[1:] not in ([], ["-n"]):  # tidy.sh ran for real on --dry-run or -h
        print("usage: git tidy [-n]", file=sys.stderr)
        return 2
    dry = argv[1:] == ["-n"]
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]  # keeps order with git's stderr
    try:
        facts = gather(dry, int(os.environ.get("GIT_TIDY_FRESH_SECS", "600")))
        return 0 if act(plan(facts, gather_evidence(facts)), dry) else 1
    except subprocess.CalledProcessError as e:
        return e.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
