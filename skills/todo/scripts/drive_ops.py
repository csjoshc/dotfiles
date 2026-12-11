"""Git command allowlist, process runner, and drive/write observation for /todo.

Imported by append.py, cancel.py, and todo.py. Imports only plan_io.py.
"""

import os
import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import plan_io
from plan_io import OWNED_DIRS, SHA, Facts, FeatureSeen, TodoError, WriteSeen


def any_ref(arg: str, cwd: Path) -> bool:
    return not arg.startswith("-")


def full_sha(arg: str, cwd: Path) -> bool:
    return SHA.fullmatch(arg) is not None


def owned_worktree(arg: str, cwd: Path) -> bool:
    return Path(arg).parent == cwd / ".worktrees"


# Every Git command this script may run, as exact argv shapes after GIT_PREFIX. A literal token must
# match exactly; a function token checks its argument. Anything else is refused, so a bug here cannot
# reach reset, checkout, push or a hook-running commit, and an agent can see exactly what may run.
GitToken = str | Callable[[str, Path], bool]
GIT_SHAPES: tuple[tuple[GitToken, ...], ...] = (
    ("rev-parse", any_ref),
    ("rev-parse", "--is-bare-repository"),
    ("rev-parse", "--verify", any_ref),
    ("rev-list", "--parents", any_ref),
    ("rev-list", "--count", any_ref),
    ("rev-list", "--parents", "-n", "1", full_sha),
    ("log", "-z", "--format=%H %P%n%B", any_ref),
    ("log", "--boundary", "--format=%T", any_ref),
    ("status", "--porcelain"),
    ("status", "--porcelain=v2", "--branch", "--untracked-files=all"),
    ("patch-id", "--stable"),
    ("check-ignore", "--no-index", "--stdin", "-z"),
    ("diff", "--no-ext-diff", "--no-textconv", "--binary", full_sha, full_sha),
    ("merge-base", full_sha, full_sha),
    ("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"),
    ("remote", "get-url", "origin"),
    ("worktree", "list", "--porcelain", "-z"),
    ("worktree", "add", "-b", any_ref, owned_worktree, full_sha),
    ("worktree", "add", "--detach", owned_worktree, full_sha),
    ("worktree", "add", owned_worktree, any_ref),
    ("worktree", "remove", owned_worktree),
    ("branch", "-D", any_ref),
    ("branch", "--list", any_ref),
    ("merge", "--ff-only", full_sha),
    ("cherry-pick", full_sha),
    ("cherry-pick", "--allow-empty", full_sha),
    ("cherry-pick", "--abort"),
    ("ls-files",),
)
# Inspection must not take the index lock or start an fsmonitor daemon in a worktree a builder is using.
GIT_PREFIX = ("git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C")
LSOF = ["lsof", "-d", "cwd", "-FpRcn"]


def git_allowed(args: list[str], cwd: Path) -> bool:
    return any(
        len(shape) == len(args)
        and all(token == arg if isinstance(token, str) else token(arg, cwd)
                for token, arg in zip(shape, args, strict=True))
        for shape in GIT_SHAPES
    )


def process_run(cwd: Path, argv: list[str], input: str | None = None) -> subprocess.CompletedProcess[str]:
    """The only place this script starts a process; argv must be a GIT_SHAPES entry or a listed probe."""
    longrun = str(Path(__file__).resolve().parents[3] / "lib/tools/longrun.sh")  # link-ok: base package owns the repository tooling
    if not cwd.is_absolute() or not cwd.is_dir():
        raise TodoError(f"invalid command cwd: {cwd}")
    if argv[:6] == [*GIT_PREFIX, str(cwd)]:
        if not git_allowed(argv[6:], cwd):
            raise TodoError(f"unlisted git command: {argv[6:]}")
    elif argv not in ([longrun, "state"], LSOF):
        raise TodoError(f"unlisted command: {argv}")
    # An inherited GIT_DIR (set inside hooks) would point every -C call at the wrong repository.
    env = {key: item for key, item in os.environ.items() if key not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
    }}
    try:
        # Every listed command is local and quick; a hang means a lock or a stuck mount, so fail closed.
        return subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=10, check=False, env=env, input=input,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TodoError(f"command failed in {cwd}: {exc}") from exc


def run(cwd: Path, *args: str, allowed: tuple[int, ...] = (0,), input: str | None = None) -> str:
    result = process_run(cwd, [*GIT_PREFIX, str(cwd), *args], input)
    if result.returncode not in allowed:
        raise TodoError(f"git {args[0]} exited {result.returncode} in {cwd}: {result.stderr.strip()}")
    return result.stdout


def _remote_ref_exists(primary: Path, branch: str) -> bool:
    """Whether the remote-tracking ref is on disk, loose or packed. File reads only, so a
    hand-built record or a repo that never fetched the branch costs no process."""
    gitdir = primary / ".git"
    if gitdir.is_file():
        text = gitdir.read_text().strip()
        gitdir = Path(text.removeprefix("gitdir:").strip())
        if not gitdir.is_absolute():
            gitdir = primary / gitdir
    common = gitdir
    commondir = gitdir / "commondir"
    if commondir.is_file():
        pointed = commondir.read_text().strip()
        common = Path(pointed) if Path(pointed).is_absolute() else (gitdir / pointed).resolve()
    ref = f"refs/remotes/origin/{branch}"
    if (common / ref).exists():
        return True
    packed = common / "packed-refs"
    return packed.is_file() and f" {ref}\n" in packed.read_text(errors="replace")


def _commit_tip(primary: Path, ref: str) -> str:
    """A ref's commit in the primary, or "" when Git cannot read it there."""
    try:
        return run(primary, "rev-parse", "--verify", f"{ref}^{{commit}}", allowed=(0, 1)).strip()
    except TodoError:
        return ""


def remote_divergence(primary: Path, branch: str, tip: str) -> str:
    """Why the feature branch moved against its remote-tracking ref, or "" when it has not.
    Local ahead is ordinary work in flight; behind or diverged means another session pushed.
    A primary Git cannot read (a hand-built record, a plain directory) warns of nothing."""
    if not tip or not _remote_ref_exists(primary, branch):
        return ""
    remote = _commit_tip(primary, f"refs/remotes/origin/{branch}")
    if not remote or remote == tip:
        return ""
    diverged = (f"Feature-Branch {branch} has diverged from its remote (local {tip[:12]}, remote {remote[:12]}); "
                "fetch and merge before pushing")
    try:
        base = run(primary, "merge-base", tip, remote, allowed=(0, 1)).strip()
    except TodoError:
        return diverged
    if base == remote:
        return ""
    if base == tip:
        return f"Feature-Branch {branch} is behind its remote ({remote[:12]}); fetch and integrate before pushing"
    return diverged


def tree_state(path: Path) -> tuple[str, str, bool]:
    """A worktree's branch ("" when HEAD is detached), its commit and whether anything in it is changed
    or untracked, from one status call."""
    branch = tip = ""
    dirty = False
    for line in run(path, "status", "--porcelain=v2", "--branch", "--untracked-files=all").splitlines():
        if line.startswith("# branch.head "):
            branch = line.removeprefix("# branch.head ")
        elif line.startswith("# branch.oid "):
            tip = line.removeprefix("# branch.oid ")
        elif not line.startswith("# "):
            dirty = True
    # A branch with no commit yet has no id here; rev-parse refuses it in Git's own words.
    tip = tip if SHA.fullmatch(tip) else run(path, "rev-parse", "--verify", "HEAD").strip()
    return "" if branch == "(detached)" else branch, tip, dirty


def lsof_output() -> str:
    """lsof for git tidy's process probe, failing closed: git tidy treats no output as no processes."""
    result = process_run(Path.cwd().resolve(), LSOF)
    # lsof exits 1 when some processes were unreadable; that is fine only if it still listed others.
    if result.returncode not in (0, 1) or result.returncode == 1 and not result.stdout:
        raise TodoError("process probe failed; cleanup refused")
    return result.stdout


def observe_drive(dag: Path, header: dict[str, str]) -> tuple[list[dict[str, str]], FeatureSeen]:
    """Read only: Git's worktree records and the feature worktree's state. Nothing runs inside the
    feature path unless it is registered and a directory."""
    listing = run(dag.parent, "worktree", "list", "--porcelain", "-z")
    worktrees = []
    for record in listing.split("\0\0"):
        fields = dict((line.split(" ", 1) + [""])[:2] for line in record.split("\0") if line)
        if "worktree" in fields:
            worktrees.append(fields)
    primary = plan_io.primary_checkout(dag, worktrees)
    feature = plan_io.absolute(header["Feature-Worktree"], "Feature-Worktree").resolve()
    registered = any(Path(item["worktree"]).resolve() == feature for item in worktrees[1:])
    default = run(primary, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", allowed=(0, 1)).strip()
    seen = FeatureSeen(default, registered, feature.is_dir() if registered else None)
    if not seen.is_dir:
        return worktrees, seen
    branch, tip, dirty = tree_state(feature)
    # Divergence is the branch dispatch will push, not a detached worktree's HEAD.
    branch_tip = _commit_tip(primary, f"refs/heads/{header['Feature-Branch']}")
    return worktrees, replace(seen, branch=branch, tip=tip, dirty=dirty,
                              divergence=remote_divergence(primary, header["Feature-Branch"], branch_tip))


def gather(dag: Path) -> Facts:
    """Where every verb starts: read the DAG, observe the repository, build Facts."""
    dag = dag.resolve()
    header, entries = plan_io.parse_dag(plan_io.read(dag))
    worktrees, seen = observe_drive(dag, header)
    return plan_io.drive_facts(dag, header, entries, worktrees, seen)


def observe_write(facts: Facts) -> WriteSeen:
    """Read only: where the caller stands, whether Git ignores the owned directories, and the
    baseline log's exit sidecar."""
    caller = Path.cwd().resolve()
    plan_io.recorded_worktrees(facts)  # a relative recorded Worktree refuses before anything is probed
    if run(facts.primary, "rev-parse", "--is-bare-repository").strip() == "true":
        raise TodoError(f"primary checkout {facts.primary} is bare (core.bare=true), so no write verb can run there; "
                        f"fix: git -C {facts.primary} config core.bare false")
    probes = {str(facts.primary / name / "todo-ignore-probe"): name for name in OWNED_DIRS}
    listed = run(facts.primary, "check-ignore", "--no-index", "--stdin", "-z", allowed=(0, 1),
                 input="\0".join(probes)).split("\0")
    ignored = frozenset(name for probe, name in probes.items() if probe in listed)
    baseline = plan_io.absolute(facts.header["Baseline-Log"], "Baseline-Log")
    sidecar = Path(str(baseline) + ".exit")
    return WriteSeen(caller, ignored, plan_io.read(sidecar) if baseline.is_file() and sidecar.is_file() else None)


def drive_write_check(facts: Facts, worktree: bool = True) -> None:
    """The drive-wide refusals for a verb that writes the plan but takes no worker (append, cancel):
    what dispatch's write_facts() reads and write_guard() raises, a caller inside a recorded worker among them.
    worktree=False leaves out the broken feature worktree, for cancel: it is how such a plan is wound down."""
    facts.write_errors.extend(plan_io.drive_write_errors(facts, observe_write(facts)))
    plan_io.write_guard(facts if worktree else replace(facts, feature_errors=()))
