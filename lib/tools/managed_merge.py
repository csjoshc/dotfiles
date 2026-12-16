#!/usr/bin/env python3
"""Merge a pull request only for a candidate whose inputs already passed, serialized on this machine.

The candidate is Git's own merge commit for the current base tip and the pull's current head tip
(`git merge-tree --write-tree`, so no cached "mergeable" preview is trusted). It is checked against the
test-impact records: every unit whose inputs the candidate would change needs a passing run on the
candidate's own content. Evidence is content-based, so an unrelated advance of the base reuses the
feature's records; a changed or unrecorded input refuses and names the stale units and a command that
runs them in an isolated checkout.

A candidate that changes the extra gate's source also needs a passing smoke log for the candidate tree:
a longrun log of the command impact.extra_gate selects from the base tree's selected test-impact config, with
its exit 0, at least one test passed and none skipped.

The candidate is also judged against its tree's hub budget over newest-record reader counts for
that tree, through the push gate's one hub evaluation, so a merge cannot land a hub the push
gate would refuse.

All local merges into one GitHub repository and base share one advisory lock, taken from a state
directory keyed by both, so linked worktrees and separate checkouts on the host queue behind each other.
The lock is held only while the refs are refreshed, evidence is checked and the merge is submitted; AV
releases it before its cleanup, and a staged terminal command holds it only once the user runs it.
Before submitting, the refs are read again: a base or head that moved since the check invalidates it.
The merge call pins the head (`--match-head-commit`); GitHub has no expected-base parameter, so a web
merge or a merge from another machine can still race this one.
Started from a terminal, it hands that terminal to gh, so `git/gh-guard.sh` can ask for the pull's number
and the answer is read back from the pull; captured, the guard would refuse the submission.

A durable marker per repository and base records a submission until its outcome is known. A marker left
by a lost answer or an interrupted request blocks every later managed merge for that base until gh says
the pull merged or closed; an open pull is not proof that the request failed. One case is provable: a pull
gh still reports OPEN at the marker's recorded head has neither submitted nor moved, so the marker is
cleared and the merge continues. A moved head, or a gh that cannot answer, keeps the refusal. To recover
a permanently unknown operation, check the pull in GitHub and remove the marker the refusal names.

Usage:
  managed_merge.py check <pr> [--repo owner/name] [--base main]
  managed_merge.py merge <pr> [--repo owner/name] [--base main] [--head SHA]
  managed_merge.py validate <pr> [--repo owner/name] [--base main] [--dir DIR]
  managed_merge.py repair <pr> [--repo owner/name] [--base main]
  managed_merge.py resolve <pr> [--repo owner/name]

`repair` runs the stale units a check names in a disposable worktree of the candidate, then removes it.

`merge --head SHA` is what AV passes after its passkey authorized that head; without it the head read
under the lock is the one merged. Any `gh pr merge` option that would change which commit lands
(`--squash`, `--rebase`, `--auto`, `--admin`) is refused: they bypass the candidate this checked.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact
import push_gate  # link-ok: the one hub evaluation lives in the push gate in this folder

GIT_TIMEOUT = 120
GH_TIMEOUT = 180
LONGRUN = re.compile(r"^longrun: \S+ in (.+?): (.*)$")
PASSED = re.compile(r"\b[1-9]\d* passed\b")  # a run with none passed proved nothing
SKIPPED = re.compile(r"\b[1-9]\d* skipped\b")


class Refused(Exception):
    """The candidate may not merge; the message says why and what to run."""


@dataclass
class Check:
    """What one candidate looks like: its identities, stale units, extra-gate proof and refusals."""
    base: str
    head: str
    tree: str
    stale: dict[str, list[str]] = field(default_factory=dict)
    gate: bool = False
    smoke: Path | None = None
    problems: list[str] = field(default_factory=list)
    basis: str = ""  # the captured-basis digest judged over, "" only under the explicit off opt-out


@dataclass
class Result:
    """Whether the merge call ran and what came of it."""
    merged: bool
    said: str


def git(root: Path, *args: str, timeout: float = GIT_TIMEOUT) -> str:
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout,
                          env=impact.cleaned_env())
    if proc.returncode:
        raise Refused(f"git {' '.join(args)} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout.strip()


def gh(root: Path, *args: str, timeout: float = GH_TIMEOUT) -> subprocess.CompletedProcess[str]:
    # gh reads the repository from its working directory; unlike git, it has no `-C` flag.
    return subprocess.run(["gh", *args], cwd=str(root), capture_output=True, text=True, timeout=timeout,
                          env=impact.cleaned_env())


def slug(project: Path, repo: str | None = None) -> str:
    """The repository's owner/name, from `--repo` or gh, since the lock spans every local checkout."""
    if repo:
        return repo
    proc = gh(project, "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner")
    if proc.returncode or not proc.stdout.strip():
        raise Refused(f"cannot name the GitHub repository: {proc.stderr.strip()[:200] or 'gh gave no answer'}")
    return proc.stdout.strip()


def base_of(project: Path, pr: str, base: str | None = None) -> str:
    """The pull's base branch, from `--base` or gh."""
    if base:
        return base
    proc = gh(project, "pr", "view", pr, "--json", "baseRefName", "--jq", ".baseRefName")
    if proc.returncode or not proc.stdout.strip():
        raise Refused(f"cannot read pull request {pr}'s base: {proc.stderr.strip()[:200] or 'gh gave no answer'}")
    return proc.stdout.strip()


def key(repository: str, base: str) -> str:
    return hashlib.blake2b(f"{repository}\0{base}".encode(), digest_size=16).hexdigest()


def state_dir() -> Path:
    """Where the host keeps the locks and markers; read per call, so a test's XDG_STATE_HOME holds."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "managed-merge"


def lock_path(repository: str, base: str) -> Path:
    return state_dir() / f"{key(repository, base)}.lock"


def marker_path(repository: str, base: str) -> Path:
    return state_dir() / f"{key(repository, base)}.pending"


def _private(path: Path) -> int:
    """Open a state file for locking; refuse one another user could have planted."""
    state_dir().mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    st = os.fstat(fd)
    if st.st_uid != os.getuid() or st.st_nlink != 1:
        os.close(fd)
        raise Refused(f"the merge lock {path} is not a private file; remove it and rerun")
    return fd


class Lock:
    """One repository and base, host-wide; the kernel drops it when its holder exits."""

    def __init__(self, repository: str, base: str, label: str) -> None:
        self.path, self.label, self.fd = lock_path(repository, base), label, -1

    def __enter__(self) -> Lock:
        self.fd = _private(self.path)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held = os.pread(self.fd, 4096, 0).decode(errors="replace").strip() or "another merge"
            print(f"managed-merge: waiting for {self.label} (held by {held})", file=sys.stderr, flush=True)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        os.ftruncate(self.fd, 0)
        os.pwrite(self.fd, self.label.encode(), 0)
        return self

    def __exit__(self, *_: Any) -> None:
        os.ftruncate(self.fd, 0)
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def fetch(project: Path, base: str, pr: str) -> tuple[str, str]:
    """(base tip, head tip) read from origin now, into refs no branch of a checkout moves."""
    git(project, "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}")
    git(project, "fetch", "--quiet", "--no-tags", "origin", f"+refs/pull/{pr}/head:refs/managed-merge/pr-{pr}")
    return (git(project, "rev-parse", f"refs/remotes/origin/{base}"),
            git(project, "rev-parse", f"refs/managed-merge/pr-{pr}"))


def candidate_tree(project: Path, base: str, head: str) -> str:
    """Git's merge tree of the two tips; a conflict refuses with git's own words."""
    proc = subprocess.run(["git", "-C", str(project), "merge-tree", "--write-tree", "--messages", base, head],
                          capture_output=True, text=True, timeout=GIT_TIMEOUT, env=impact.cleaned_env())
    if proc.returncode == 1:
        conflicts = " ".join(line.split(maxsplit=1)[-1] for line in proc.stdout.splitlines()[1:] if line.strip())
        raise Refused(f"the candidate has merge conflicts: {conflicts[:400] or 'git named none'}")
    if proc.returncode:
        raise Refused(f"git could not build the candidate merge tree: {proc.stderr.strip()[:300]}")
    return proc.stdout.splitlines()[0].strip()


def extra_gate_changed(project: Path, base: str, tree: str) -> bool:
    """Whether the candidate changes the extra gate's source, compared with the base tip. The source is
    the base tree's own [extra_gates] source; a base tree naming no gate changes nothing to prove."""
    try:
        gate = impact.extra_gate(project, base)
    except ValueError as error:
        raise Refused(str(error)) from error
    if gate is None:
        return False
    code = subprocess.run(["git", "-C", str(project), "diff", "--quiet", base, tree, "--", gate[0]],
                          capture_output=True, env=impact.cleaned_env()).returncode
    if code > 1:
        raise Refused("git could not compare the candidate with its base")
    return code == 1


def smoke_log(project: Path, base: str, tree: str, logs: list[Path] | None = None) -> Path | None:
    """The newest finished log of the extra gate's smoke command that ran on `tree`, passed and skipped nothing.
    The command is the base tree's: impact.extra_gate reads the shared rule from the base's test-impact.toml,
    so a candidate rewriting its own smoke command cannot trivialise the evidence demanded.
    `logs`, when given, is the path list captured with the evaluation's basis."""
    folder = project / ".agent-local/logs"
    if logs is None and not folder.is_dir():
        return None
    candidates = sorted(folder.glob("*.log"), key=lambda path: path.stat().st_mtime, reverse=True) \
        if logs is None else sorted((path for path in logs if path.is_file()),
                                    key=lambda path: path.stat().st_mtime, reverse=True)
    try:
        gate = impact.extra_gate(project, base)
    except ValueError as error:
        raise Refused(str(error)) from error
    if gate is None:
        return None
    wanted = gate[1]
    for log in candidates:
        with log.open(errors="replace") as stream:
            state, command = stream.readline().strip(), stream.readline().rstrip("\n")
        match = LONGRUN.match(command)
        if state != f"state={tree}" or not match:
            continue
        try:
            argv = shlex.split(match[2])
        except ValueError:
            continue
        if os.path.realpath(match[1]) != os.path.realpath(project) or argv != wanted:
            continue
        sidecar = log.with_name(log.name + ".exit")
        if not sidecar.is_file() or sidecar.read_text().strip() != "0":
            continue
        text = log.read_text(errors="replace")
        if PASSED.search(text) and not SKIPPED.search(text):
            return log
    return None


def check(project: Path, pr: str, base_sha: str, head_sha: str) -> Check:
    """Everything the candidate for these two tips needs, without writing to a checkout."""
    import package_gate

    found = Check(base=base_sha, head=head_sha, tree=candidate_tree(project, base_sha, head_sha))
    # One capture under the merge lock (merge() holds it here) for the stale judgment, both
    # hub counts and their base deltas, so a concurrent publication cannot tear the candidate
    # against its base. Only the explicit off opt-out calls the live functions instead; a
    # corrupt-at-capture record refuses the hub leg by name below (the Refused conversion).
    gate = push_gate.PinnedGate(project, push_gate.pinned_mode(), lambda tree: (tree, base_sha))
    if (basis := gate.basis_for(found.tree)) is not None:
        found.basis = basis.digest
        print(f"managed-merge: candidate {basis.describe()}", file=sys.stderr)
    stale = gate.stale_of(found.tree)
    if stale is None:
        found.problems.append(f"{impact.config_label(project, found.tree)} names no test-impact units, so the candidate has no evidence to check")
    found.stale = stale or {}
    if found.stale:
        found.problems.append(stale_message(found.stale))
    try:
        found.problems.extend(package_gate.problems(project, base_sha, found.tree))
        budget = push_gate.hub_budget_at(project, found.tree)
        hub_messages = push_gate.hub_problems(
            gate.counts_of(found.tree, found.tree),
            push_gate.hub_entries(budget),
            base_counts=gate.counts_of(found.tree, base_sha),
            dirs=push_gate.DirBudget(gate.dir_counts_of(found.tree, found.tree),
                                     push_gate.dir_entries(budget),
                                     gate.dir_counts_of(found.tree, base_sha)))
    except ValueError as error:
        raise Refused(str(error)) from error
    found.problems.extend(hub_messages)
    found.gate = extra_gate_changed(project, base_sha, found.tree)
    if found.gate:
        found.smoke = smoke_log(project, base_sha, found.tree,
                                gate.log_snapshot(found.tree) if gate.mode != "off" else None)
        if found.smoke is None:
            found.problems.append(smoke_message(project, base_sha, found.tree))
    return found


def stale_message(stale: dict[str, list[str]]) -> str:
    named = "\n  ".join(f"{name}: {', '.join(why[:2]) or 'no passing run recorded'}"
                        for name, why in sorted(stale.items())[:20])
    return (f"{len(stale)} test-impact unit(s) would change with this candidate and have no passing run "
            f"on its content:\n  {named}")


def smoke_message(project: Path, base: str, tree: str) -> str:
    try:
        gate = impact.extra_gate(project, base)
    except ValueError as error:
        raise Refused(str(error)) from error
    if gate is None:
        raise Refused("the extra gate changed a source the base tree names no smoke command for")
    source, smoke = gate
    command = " ".join(shlex.quote(word) for word in smoke)
    return (f"the candidate changes {source}, so it needs a passing extra-gate smoke log for tree "
            f"{tree}: none in {project / '.agent-local/logs'} (zero skipped).\nRun:\n"
            f"  {impact.LONGRUN} start board-ui -- {command}")


def candidate_commit(project: Path, check_: Check) -> str:
    """The candidate as a commit of its own, named by this tool: a machine with no git identity still gets it."""
    return git(project, "-c", "user.name=managed-merge", "-c", "user.email=managed-merge@localhost",
               "commit-tree", check_.tree, "-p", check_.base, "-p", check_.head,
               "-m", f"managed-merge candidate for {check_.head[:12]}")


def isolated(project: Path, check_: Check, directory: Path) -> str:
    """The command that runs the candidate's stale units in a checkout of its own, warming its records."""
    commit = candidate_commit(project, check_)
    units = " ".join(shlex.quote(name) for name in sorted(check_.stale))
    impact_script = Path(__file__).resolve().parent / "impact.py"
    return (f"git -C {shlex.quote(str(project))} worktree add --detach {shlex.quote(str(directory))} {commit}\n"
            f"cd {shlex.quote(str(directory))} && python3 -B {shlex.quote(str(impact_script))} run {units}\n"
            f"git -C {shlex.quote(str(project))} worktree remove {shlex.quote(str(directory))}")


def refusals(found: Check, project: Path, directory: Path | None = None) -> list[str]:
    """What `check` found, each stale refusal followed by the isolated command that repairs it."""
    if not found.stale:
        return list(found.problems)
    # A refusal only names a path: creating it here left an empty directory behind on every refusal.
    where = directory or Path(tempfile.gettempdir(), f"managed-merge-candidate-{uuid.uuid4().hex[:12]}")
    return [problem for problem in found.problems if problem != stale_message(found.stale)] + [
        stale_message(found.stale), "Check the candidate in isolation, without touching a checkout:\n  "
        + isolated(project, found, where).replace("\n", "\n  ")]


def on_terminal() -> bool:
    """Whether gh-guard's typed merge confirmation can be answered on this process's own terminal."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def submit(project: Path, pr: str, base: str, head: str) -> Result:
    """The head-pinned merge call itself; a lost or ambiguous answer keeps the marker that blocks."""
    number = pr.lstrip("#")
    if not number.isdigit():
        return Result(False, "a managed merge names the number of the pull request")
    args = ["pr", "merge", number, "--merge", "--match-head-commit", head]
    terminal = on_terminal()
    try:
        if terminal:
            # gh-guard.sh confirms a merge only on a terminal it can prompt on: gh keeps this one, so
            # the typed answer works, and the outcome is read from the pull, not a captured stdout.
            code = subprocess.run(["gh", *args], cwd=str(project), timeout=GH_TIMEOUT,
                                  env=impact.cleaned_env()).returncode
            said = ""
        else:
            proc = gh(project, *args)
            code, said = proc.returncode, (proc.stdout.strip() or proc.stderr.strip())[:500]
    except subprocess.TimeoutExpired:
        return Result(False, f"gh did not answer within {GH_TIMEOUT} seconds: it is not known whether "
                             f"pull request #{number} merged. Check it before trying again")
    except OSError as e:
        return Result(False, f"gh could not be started: {e.strerror or e}")
    if code == 0:
        return Result(True, said or f"merged pull request #{number}")
    if not terminal:
        return Result(False, said or f"gh exited {code}")
    state = pull_state(project, pr)
    if state == "MERGED":
        return Result(True, f"pull request #{number} is merged")
    return Result(False, f"gh exited {code} and pull request #{number} is {state or 'in an unknown state'}")


def pull_state(project: Path, pr: str) -> str:
    """gh's state for the pull (OPEN, MERGED, CLOSED), or "" when it cannot be read."""
    proc = gh(project, "pr", "view", pr, "--json", "state", "--jq", ".state")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def pull_head(project: Path, pr: str) -> str:
    """gh's current head tip for the pull, or "" when it cannot be read."""
    proc = gh(project, "pr", "view", pr, "--json", "headRefOid", "--jq", ".headRefOid")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def blocked_by_marker(project: Path, pr: str, marker: Path) -> str | None:
    """Why an earlier submission still blocks this one, or None after gh confirmed its outcome.

    A marker whose pull is still open is not proof that the earlier request failed: GitHub may have
    accepted it and lost the answer, or the answer may have arrived after the process died. The one
    provable case is an open pull still at the marker's recorded head: nothing was submitted and
    nothing moved, so the marker is stale and is cleared."""
    try:
        recorded = json.loads(marker.read_text())
    except (OSError, ValueError):
        return (f"an earlier managed merge left {marker} and its record cannot be read: check the pull in "
                "GitHub, then remove that file")
    number = str(recorded.get("pr", pr))
    state = pull_state(project, number)
    if state in {"MERGED", "CLOSED"}:
        marker.unlink(missing_ok=True)
        return None
    head = recorded.get("head")
    if state == "OPEN" and head and pull_head(project, number) == head:
        marker.unlink(missing_ok=True)
        print(f"managed-merge: cleared {marker}: #{number} is still open at {head[:12]}, so the earlier "
              f"request never submitted", file=sys.stderr)
        return None
    return (f"an earlier managed merge of #{recorded.get('pr', pr)} into {recorded.get('base', '')} has no "
            f"confirmed outcome (gh says {state or 'nothing'}), so nothing is submitted. Check the pull in "
            f"GitHub; once its outcome is known, remove {marker} or run:\n"
            f"  managed_merge.py resolve {recorded.get('pr', pr)}")


def merge(project: Path, pr: str, base: str | None = None, head: str | None = None,
          repo: str | None = None) -> Result:
    """Check and submit one candidate under the repository-and-base lock."""
    repository, branch = slug(project, repo), base_of(project, pr, base)
    lock = Lock(repository, branch, f"managed merge of #{pr} into {branch} ({os.getpid()})")
    with lock:
        marker = marker_path(repository, branch)
        if marker.exists() and (blocked := blocked_by_marker(project, pr, marker)):
            return Result(False, blocked)
        try:
            base_sha, head_sha = fetch(project, branch, pr)
        except (Refused, subprocess.TimeoutExpired) as error:
            return Result(False, str(error))
        if head and head_sha != head:
            return Result(False, f"pull request #{pr}'s head moved to {head_sha[:12]} after it was confirmed "
                                 f"({head[:12]}); nothing is submitted. Read the pull again.")
        try:
            found = check(project, pr, base_sha, head_sha)
        except (Refused, OSError, subprocess.TimeoutExpired) as error:
            return Result(False, str(error))
        if found.problems:
            return Result(False, "\n".join(refusals(found, project)))
        # Last look: the check just made is only worth submitting while both tips still hold.
        try:
            again = fetch(project, branch, pr)
        except (Refused, subprocess.TimeoutExpired) as error:
            return Result(False, str(error))
        if again != (base_sha, head_sha):
            return Result(False, "the base or head moved while the candidate was checked, so the evidence "
                                 "no longer covers it; run the merge again")
        marker.write_text(json.dumps({"pr": pr, "base": branch, "base_sha": base_sha, "head": head_sha,
                                      "tree": found.tree, "started": time.time()}))
        outcome = submit(project, pr, branch, head_sha)
        if outcome.merged:
            marker.unlink(missing_ok=True)
        return outcome


def resolve(project: Path, pr: str, base: str | None = None, repo: str | None = None) -> str:
    """Clear a marker only once gh says the pull merged or closed."""
    repository, branch = slug(project, repo), base_of(project, pr, base)
    marker = marker_path(repository, branch)
    if not marker.exists():
        return f"no managed merge is pending for #{pr} into {branch}"
    state = pull_state(project, pr)
    if state not in {"MERGED", "CLOSED"}:
        raise Refused(f"gh says #{pr} is {state or 'unknown'}; its outcome is not confirmed and the marker "
                      f"{marker} stays")
    marker.unlink()
    return f"#{pr} is {state.lower()}; the pending marker was removed"


def validate(project: Path, pr: str, base: str | None = None, repo: str | None = None,
             directory: Path | None = None) -> int:
    """Print the isolated command for the candidate's stale units, without writing to the user's checkout."""
    branch = base_of(project, pr, base)
    base_sha, head_sha = fetch(project, branch, pr)
    found = check(project, pr, base_sha, head_sha)
    if not found.stale:
        print("managed-merge: every unit the candidate reaches already passed on its content")
        return 0
    where = directory or Path(tempfile.mkdtemp(prefix="managed-merge-candidate-"))
    print(isolated(project, found, where))
    return 1


def run_units(where: Path, units: list[str]) -> int:
    """Run the stale units in the candidate worktree with this interpreter; impact handles containers."""
    impact_script = Path(__file__).resolve().parent / "impact.py"
    return subprocess.run([sys.executable, "-B", str(impact_script), "run", *units],
                          cwd=str(where), env=impact.cleaned_env()).returncode


def repair(project: Path, pr: str, base: str | None = None, repo: str | None = None) -> int:
    """Run the candidate's stale units in a disposable worktree and remove it, even on failure."""
    branch = base_of(project, pr, base)
    base_sha, head_sha = fetch(project, branch, pr)
    found = check(project, pr, base_sha, head_sha)
    if not found.stale:
        print("managed-merge: every unit the candidate reaches already passed on its content")
        return 0
    holder = Path(tempfile.mkdtemp(prefix="managed-merge-repair-"))
    where = holder / "candidate"
    try:
        git(project, "worktree", "add", "--detach", str(where), candidate_commit(project, found))
        units = sorted(found.stale)
        code = run_units(where, units)
    finally:
        subprocess.run(["git", "-C", str(project), "worktree", "remove", "--force", str(where)],
                       capture_output=True, text=True, env=impact.cleaned_env())
        shutil.rmtree(holder, ignore_errors=True)
    print(f"managed-merge: {len(units)} stale unit(s) {'passed' if code == 0 else 'failed'} in the candidate worktree")
    return 0 if code == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="managed_merge.py", description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("action", choices=("check", "merge", "validate", "repair", "resolve"))
    parser.add_argument("pr")
    parser.add_argument("--repo")
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--dir", type=Path)
    args = parser.parse_args(argv)
    project = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    match args.action:
        case "check":
            branch = base_of(project, args.pr, args.base)
            base_sha, head_sha = fetch(project, branch, args.pr)
            found = check(project, args.pr, base_sha, head_sha)
            print(f"candidate {found.tree} for #{args.pr} on {branch} ({base_sha[:12]} + {head_sha[:12]})")
            for problem in refusals(found, project, args.dir):
                print(problem)
            return 1 if found.problems else 0
        case "merge":
            outcome = merge(project, args.pr, args.base, args.head, args.repo)
            print(outcome.said, file=sys.stdout if outcome.merged else sys.stderr)
            return 0 if outcome.merged else 1
        case "validate":
            return validate(project, args.pr, args.base, args.repo, args.dir)
        case "repair":
            return repair(project, args.pr, args.base, args.repo)
        case "resolve":
            try:
                print(resolve(project, args.pr, args.base, args.repo))
            except Refused as error:
                print(f"managed-merge: {error}", file=sys.stderr)
                return 1
            return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
