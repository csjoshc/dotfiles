"""What the act tests (tests/av/act/) share: a tracker in memory (Tracker, over fake_bd.py), a project whose task
tracks a pull request, with gh and git as act reaches them (Repo), runs and acp in memory (Host), and acp itself
over a fake agent per bead (Agents, _ACP). rounds/run_lifecycle_test.py, server_test.py and browser/board_test.py take Host, Agents
and _ACP from here too.

The fixtures that hand these to an act test are in tests/av/act/conftest.py.
"""

import itertools
import json
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from avlib import passkey, procs, pulls, runs, views
from avlib.acp import client, harnesses, supervisor
from avlib.board import paths

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_acp import FakeAgent
from fake_bd import FakeBd

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures
from avlib.act import autocontinue, cancelling, landing, press, teardown
from avlib.act.landing import step

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


# The data the last refresh of each project's board read (`board.refresh`'s `seen`): what the board shows.
_SEEN: dict[Path, dict] = {}


class Tracker:
    """A tracker in a project, and every call the runner got: (project, argv)."""

    def __init__(self, project: Path) -> None:
        self.project, self.bd = project, FakeBd(NOW)
        self.calls: list[tuple[Path, list[str]]] = []
        self.says = ""  # what bd prints with a refusal
        self.reads: list[tuple[str, ...]] = []  # what the board asked the tracker, a refresh's reads included

    def read(self, project: Path, *args: str) -> str | None:
        self.reads.append(args)
        return self.bd.answer(project, *args)

    def saw(self, data: dict) -> None:
        _SEEN[self.project] = data

    def refreshes(self) -> int:
        """How often the board was refreshed: each refresh asks what is ready, and nothing else does."""
        return self.reads.count(("ready", "--json"))

    def run(self, project: Path, argv: list[str]) -> tuple[int, str]:
        self.calls.append((project, argv))
        status = self.bd.run(argv)
        # A create prints the new bead's id, as bd does; any other call is said by its verb. A refusal says what
        # the test set, else what the tracker printed.
        return status, (self.says or self.bd.printed) if status else self.bd.printed or f"did {argv[1]}"


def shown_view(project: Path, bead: str) -> dict:
    """The task as the board's client gets it (`views.task_view`), of what the last refresh read."""
    data = _SEEN[project]
    [issue] = [i for i in data["issues"] if i["id"] == bead]
    return views.task_view(issue, data, "r")


def shown(project: Path, bead: str) -> str:
    """The state the board gives a task."""
    return shown_view(project, bead)["state"]


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
URL = "https://github.com/o/r/pull/7"
COMMIT = "abc1234"  # where the checkout is after the pull, as git names it in short
FORWARDED = f"The checkout at %s was fast-forwarded to {COMMIT}."


class Repo:
    """A project whose tracker holds one task tracking pull 7, with gh and git as act reaches them: the
    read of a pull (pulls._view) and the runner (act.press.call). `calls` is every call the runner got, as
    (project, argv, timeout); `reads` the numbers gh was asked to show. A test changes `pull`, or what
    a call of `outcomes` answers: an (exit status, printed) pair, or an exception to raise. The owner's
    passkey is the fixtures' test key, registered for the passkey window's origin; `confirmed` stands for
    the panel's read of the pull and the window: it issues the merge's challenge and delivers `answer` to
    it, the owner's assertion unless a test says otherwise (None delivers nothing)."""

    def __init__(self, tracker: Tracker) -> None:
        self.tracker, self.project, self.bd = tracker, tracker.project, tracker.bd
        self.task = self.bd.create("one task", external_ref="gh-7")
        self.pull: dict | None = {
            "number": 7,
            "title": "Add the thing",
            "state": "OPEN",
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "baseRefName": "main",
            "headRefOid": HEAD,
            "url": URL,
        }
        self.outcomes: dict[str, object] = {"fetch": (0, ""), "merge-base": (0, ""), "merge": (0, "merged it\n")}
        # What git answers after a merge: the project is its own primary checkout, on main, which is
        # origin's default branch, with no tracked file changed, and the pull leaves it at COMMIT.
        # "on" and "default" are the two symbolic-ref reads, of HEAD and of origin's HEAD.
        self.outcomes |= {
            "worktree": (0, f"worktree {self.project}\nHEAD {HEAD}\nbranch refs/heads/main\n"),
            "on": (0, "main\n"),
            "default": (0, "origin/main\n"),
            "status": (0, ""),
            "pull": (0, "Updating 1111111..abc1234\nFast-forward\n"),
            "rev-parse": (0, f"{COMMIT}\n"),
        }
        self.calls: list[tuple[Path, list[str], float]] = []
        self.managed: list[tuple[Path, str, str | None, str | None, str | None]] = []
        self._merge_at = 0
        self.reads: list[int] = []
        # What gh lists of the repo's pulls, for the board: `lists` counts how often it was asked.
        self.listed = "OPEN"
        self.lists = 0
        self.answer: object = "owner"
        self.count = 0  # the signature count of the owner's last assertion
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""

    def view(self, project: Path, number: int) -> str | None:
        self.reads.append(number)
        return json.dumps(self.pull) if self.pull else None

    def gh_list(self, project: Path) -> str:
        self.lists += 1
        return json.dumps([{"number": 7, "state": self.listed, "isDraft": False, "url": URL, "title": "Add the thing"}])

    def run(self, project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append((project, argv, timeout))
        named = argv[2] if argv[0] == "gh" else argv[1]
        if named == "symbolic-ref":
            named = "on" if argv[-1] == "HEAD" else "default"
        return self._answered(self.outcomes[named])

    def confirmed(self, head: str = HEAD) -> str:
        """The challenge the panel's read of pull 7 at `head` answered, with `answer` delivered to it by
        the passkey window."""
        ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
        if self.answer == "owner":
            self.count += 1
            passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=self.count))
        elif self.answer is not None:
            passkey.deliver(ticket, self.answer)
        return ticket

    @staticmethod
    def _answered(outcome: object) -> tuple[int, str]:
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, tuple)
        return outcome

    def managed_merge(self, project: Path, pr: str, base: str | None = None, head: str | None = None,
                      repo: str | None = None) -> SimpleNamespace:
        """The shared managed merge (lib/tools/managed_merge.py) as this double stands it in:
        `outcomes["merge"]` answers as its gh call did - (status, printed), or the exception that call
        raised, said as the engine says it. The engine's own git/gh sequence is its tests' subject."""
        self.managed.append((project, pr, base, head, repo))
        self._merge_at = len(self.calls)
        outcome = self.outcomes["merge"]
        if isinstance(outcome, subprocess.TimeoutExpired):
            return SimpleNamespace(merged=False, said=f"gh did not answer within 180 seconds: it is not known "
                                     f"whether pull request #{pr} merged. Check it before trying again")
        if isinstance(outcome, OSError):
            return SimpleNamespace(merged=False, said=f"gh could not be started: {outcome.strerror or outcome}")
        assert isinstance(outcome, tuple)
        status, said = outcome
        if status == 0:
            return SimpleNamespace(merged=True, said=said.strip())
        return SimpleNamespace(merged=False, said=said.strip()[:500] or f"gh exited {status}")

    def merges(self) -> list[list[str]]:
        return [["gh", "pr", "merge", pr, "--merge", "--match-head-commit", head or ""]
                for _, pr, _, head, _ in self.managed]

    def after(self) -> list[tuple[Path, list[str], float]]:
        """The calls that followed the merge call."""
        return self.calls[self._merge_at:]


def kept_pulls(repo: Repo, state: str = "open") -> Path:
    """The answer from gh the board keeps beside its page, written now, so it is under a minute old."""
    cache = paths.page_path(repo.project).with_name(pulls.CACHE)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps([{"number": 7, "state": state, "url": URL}]))
    return cache


class Row:
    """A row of acp's harness table as act reads it: why it cannot start here ("" when it can), and the
    folder it asks to trust first."""

    mode = ""  # what acp's own start reads of a row: no mode to set and no model to pick
    models = None

    def __init__(self, name: str, why: str = "", resume: tuple[str, ...] | None = None) -> None:
        self.name, self.binary, self.why, self.resume = name, name.removeprefix("g-"), why, resume
        self.offer: dict | None = None

    def available(self) -> str:
        return self.why

    def trust_offer(self, worktree: Path) -> dict | None:
        return self.offer


class Host:
    """runs and acp in memory, with gh and git as act reaches them. `worktrees` holds each worktree that is
    there (path -> branch), `branches` the local branches and `origin` those origin holds; `agents` each live
    agent by session ({bead, harness, worktree, texts, trust}), `failed` the cause of each task whose agent
    failed. A test sets `broken` (no worktree can be made, with why), `fails` (the next start fails, with
    why), `resumable` (whether a harness continues a session) and `lost` (sessions the agent no longer
    has); `dirty` lists, by worktree, the files not committed there; `pulls` what gh lists; `ran` every
    call act.press.call got. A merge's calls are answered as GitHub and origin would: gh's merge call merges the
    pull it names, and a push delete removes the branch from `origin`. `stuck` lists the tabs that will not
    close, `outliving` the pids of agents whose process outlives their stop."""

    def __init__(self, bd: FakeBd, project: Path) -> None:
        self.bd, self.project = bd, project
        self.rows = {name: Row(name) for name in ("codex", "devin", "g-omp")}
        self.rows["codex"].resume = ("codex", "resume", "{session}")
        self.worktrees: dict[str, str] = {}
        self.branches: set[str] = set()
        self.origin: set[str] = set()
        self.agents: dict[str, dict] = {}
        self.failed: dict[str, str] = {}
        self.broken = self.fails = ""
        self.resumable = True
        self.lost: set[str] = set()
        self.dirty: dict[str, list[str]] = {}
        self.pulls: list[dict] = []
        self.ran: list[list[str]] = []
        self.stuck: set[str] = set()
        self.outliving: set[int] = set()
        self.merge_refused = ""
        self.merge_timeout = False
        self._sessions = itertools.count(1)
        # The processes whose working directory is in a worktree (worktree -> [(name, pid)]).
        self.users: dict[str, list[tuple[str, int]]] = {}

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("avlib.act.handoff._boot", lambda: "boot-a")
        for name in ("make", "restore", "teardown"):
            monkeypatch.setattr(runs, name, getattr(self, name))
        for name in ("start", "stop", "resume", "send", "release", "holds", "statuses", "offers"):
            monkeypatch.setattr(supervisor, name, getattr(self, name))
        monkeypatch.setattr(harnesses, "HARNESSES", self.rows)
        monkeypatch.setattr(press, "call", self.run)
        monkeypatch.setattr(teardown, "kept_files", lambda worktree: list(self.dirty.get(str(worktree), [])))
        # contract: av/avlib/act/cancelling.py, on_origin(project, branch) -> bool: whether origin holds the branch.
        monkeypatch.setattr(cancelling, "on_origin", lambda project, branch: branch in self.origin)
        # contract: av/avlib/act/cancelling.py, outlives(pid) -> bool: whether a process of the group the stopped agent led is there.
        monkeypatch.setattr(cancelling, "outlives", lambda pid: pid in self.outliving)
        # contract: lib/tools/managed_merge.py, merge(project, pr, base, head, repo) -> Result.
        monkeypatch.setattr(landing, "submit_merge", self.managed_merge)
        # contract: av/avlib/procs.py, users(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree.
        monkeypatch.setattr(procs, "users", lambda worktree: list(self.users.get(str(worktree), [])))
        monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(self.pulls))
        monkeypatch.setattr(pulls, "KEEP", 0.0)
        # The continue is off for every test but the ones that raise its cap back (autocontinue_test.py).
        monkeypatch.setattr(autocontinue, "AUTO_CONTINUES", 0)

    # runs

    def make(self, project: Path, bead: str) -> runs.Run | runs.Refusal:
        if self.broken:
            return runs.Refusal(self.broken)
        worktree = project / ".worktrees" / bead
        if str(worktree) in self.worktrees:
            return runs.Refusal(f"{worktree} is there already")
        worktree.mkdir(parents=True)
        self.worktrees[str(worktree)] = f"task/{bead}"
        self.branches.add(f"task/{bead}")
        return runs.Run(str(worktree), f"task/{bead}", "main")

    def restore(self, project: Path, run: runs.Run) -> runs.Run | runs.Refusal:
        if run.branch not in self.branches | self.origin:
            return runs.Refusal(f"{run.branch} is neither a branch here nor one origin gave")
        Path(run.worktree).mkdir(parents=True)
        self.worktrees[run.worktree] = run.branch
        self.branches.add(run.branch)
        return run

    def teardown(self, project: Path, run: runs.Run, delete_branch: bool, own: str | None = None) -> runs.Teardown:
        kept = tuple(self.dirty.get(run.worktree, []))
        if kept:
            return runs.Teardown(False, False, kept, f"The worktree at {run.worktree} was kept: it holds files that are not committed: {', '.join(kept)}.")
        Path(run.worktree).rmdir()
        del self.worktrees[run.worktree]
        # As runs.teardown: the one branch deleted is the one `own` vouches for, the task's own when it names none.
        if delete_branch and run.branch == (own or f"task/{Path(run.worktree).name}"):
            self.branches.discard(run.branch)
            return runs.Teardown(True, True, (), f"The worktree at {run.worktree} was removed and its branch {run.branch} deleted.")
        return runs.Teardown(True, False, (), f"The worktree at {run.worktree} was removed; its branch {run.branch} was kept.")

    # acp

    def start(self, spec: client.AgentSpec, brief: str, trust: bool = False) -> str | supervisor.Refusal:
        bead, harness, worktree = spec.bead, spec.harness, spec.worktree
        if self.rows[harness].offer and not trust:
            return supervisor.Refusal(f"{harness} does not trust it yet")
        if self.fails:
            self.failed[bead], self.fails = self.fails, ""
            return supervisor.Refusal(self.failed[bead])
        self.failed.pop(bead, None)
        session = f"s-{next(self._sessions)}"
        self.agents[session] = {"bead": bead, "harness": harness, "worktree": str(worktree), "texts": [brief], "trust": trust,
                                "alive": spec.callbacks.on_alive}
        return session

    def resume(self, spec: client.AgentSpec, session: str, text: str = "") -> tuple[str, str] | supervisor.Refusal:
        bead, harness, worktree = spec.bead, spec.harness, spec.worktree
        if not self.resumable:
            return supervisor.Refusal(f"{harness} cannot continue a conversation: Resume starts a fresh agent", gone=True)
        if session in self.lost:
            self.failed[bead] = "Session not found"
            return supervisor.Refusal("Session not found", gone=True)
        self.agents[session] = {"bead": bead, "harness": harness, "worktree": str(worktree), "texts": [text], "resumed": True,
                                "alive": spec.callbacks.on_alive}
        return session, "load"

    def stop(self, session: str) -> supervisor.Refusal | None:
        if session not in self.agents:
            return supervisor.Refusal(f"no agent of this server holds {session}")
        del self.agents[session]
        return None

    def send(self, session: str, text: str) -> supervisor.Refusal | None:
        self.agents[session]["texts"].append(text)
        return None

    def release(self, session: str) -> int | supervisor.Refusal:
        if session not in self.agents:
            return supervisor.Refusal(f"no agent of this server holds {session}")
        del self.agents[session]
        return 4242

    def holds(self, session: str) -> bool:
        return session in self.agents

    def statuses(self, project: Path | str) -> dict:
        live = {a["bead"]: {"status": "working"} for a in self.agents.values()}
        return live | {bead: {"status": "failed", "cause": cause} for bead, cause in self.failed.items()}

    def offers(self, project: Path) -> dict:
        return {name: row.offer for name, row in self.rows.items() if row.offer}

    def end_all(self) -> None:
        """The server's processes end, as at a restart."""
        self.agents.clear()

    def agent(self, bead: str) -> dict:
        [found] = [dict(a, session=s) for s, a in self.agents.items() if a["bead"] == bead]
        return found

    def managed_merge(self, project: Path, pr: str, base: str | None = None, head: str | None = None,
                      repo: str | None = None) -> SimpleNamespace:
        """The shared managed merge as this host stands it in: gh's merge call, recorded in `ran`."""
        self.ran.append(["gh", "pr", "merge", pr, "--merge", "--match-head-commit", head or ""])
        if self.merge_timeout:
            return SimpleNamespace(merged=False, said=f"gh did not answer within 180 seconds: it is not known "
                                     f"whether pull request #{pr} merged. Check it before trying again")
        if self.merge_refused:
            return SimpleNamespace(merged=False, said=self.merge_refused.strip())
        for pull in self.pulls:
            if pull["number"] == int(pr):
                pull["state"] = "MERGED"
        return SimpleNamespace(merged=True, said=f"Merged pull request #{pr}")

    # gh and git, as act.press.call reaches them

    def run(self, cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.ran.append(argv)
        if argv[:3] == ["gh", "pr", "close"]:
            for pull in self.pulls:
                if pull["number"] == int(argv[3]):
                    pull["state"] = "CLOSED"
            return 0, f"Closed pull request #{argv[3]}\n"
        if argv[:3] == ["git", "fetch", "--porcelain"]:
            return 0, f"* {'0' * 40} {HEAD} FETCH_HEAD\n"
        if argv[:3] == ["git", "diff", "--stat"]:
            return 0, " lib/thing.py | 4 ++--\n 1 file changed\n"
        return self._merging(argv)

    def _merging(self, argv: list[str]) -> tuple[int, str]:
        """A merge's calls: its two checks, gh's merge call, the push that deletes a branch on origin, and the
        fast-forward's first question, which finds no checkout to move here."""
        if argv[:2] == ["git", "fetch"] or argv[:3] == ["git", "merge-base", "--is-ancestor"]:
            return 0, ""
        if argv[:3] == ["gh", "pr", "merge"]:
            for pull in self.pulls:
                if pull["number"] == int(argv[3]):
                    pull["state"] = "MERGED"
            return 0, f"Merged pull request #{argv[3]}\n"
        if argv[:2] == ["git", "push"] and argv[3:5] == ["origin", "--delete"]:
            # The delete names the branch's full ref. Of one origin does not hold, the lease says what it says of one that moved.
            branch = argv[5].removeprefix("refs/heads/")
            if branch not in self.origin:
                return 1, f" ! [rejected]        {argv[5]} (stale info)\n"
            self.origin.discard(branch)
            return 0, ""
        if argv[:3] == ["git", "worktree", "list"]:
            return 128, "fatal: not a git repository\n"
        raise AssertionError(f"no call expected: {argv}")


def meta(tracker: Tracker, bead: str) -> dict:
    return tracker.bd.beads[bead].get("metadata", {})


def opened(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch) -> str:
    """Start a task and have its agent push its branch and open pull 7 on it, open and mergeable at HEAD; the
    owner's passkey is registered. Answers the bead."""
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    publish_pull(host, bead, monkeypatch)
    if not passkey.registered():
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    return bead


def publish_pull(host: Host, bead: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate the agent pushing its task branch and opening pull 7."""
    host.origin.add(f"task/{bead}")
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})

    def view(project: Path, number: int) -> str | None:
        [pull] = [p for p in host.pulls if p["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)


def owners_passkey(head: str = HEAD, answer: object = "owner") -> str:
    """The challenge the panel's read of pull 7 at `head` answered, with the owner's assertion delivered to it,
    or `answer` when it is another (None delivers nothing)."""
    ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
    if answer == "owner":
        passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=1))
    elif answer is not None:
        passkey.deliver(ticket, answer)
    return ticket


# Allow and Deny: acp itself runs each task's agent, a fake one per bead (fake_acp.py), over Host's runs and gh.
_ACP = {name: getattr(supervisor, name) for name in ("start", "stop", "resume", "send", "holds", "statuses", "release")}
# The installed harness table, captured here: Host.install rebinds harnesses.HARNESSES to its fake
# rows, so a test that seeds a fake row from the real one reads this dict, never the rebound name.
_REAL_HARNESSES = harnesses.HARNESSES


# How long a condition a test waits on is given. Under a parallel run the board can take seconds
# to draw, and the wait is no assertion of speed: the condition must hold either way.
SOON = 10.0


class Agents:
    """The fake agent of each bead, made at its start, each numbering its permission requests apart."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.fakes: dict[str, FakeAgent] = {}

    def spawn(self, row: harnesses.Harness, cwd: Path) -> Any:
        bead = Path(cwd).name
        if bead not in self.fakes:
            self.fakes[bead] = FakeAgent(session=f"sess-{bead}", first_request=1001 + 100 * len(self.fakes))
        return self.fakes[bead].spawn(row, cwd)

    def status(self, bead: str) -> dict:
        return supervisor.statuses(self.project).get(bead) or {}

    def until(self, what: str, held: Callable[[], bool]) -> None:
        end = time.monotonic() + SOON
        while not held():
            assert time.monotonic() < end, f"not within {SOON:g} s: {what}"
            time.sleep(0.005)

    def waiting(self, bead: str) -> dict:
        """The permission request `bead`'s agent waits on, once it does."""
        self.until(f"{bead} waits on a permission", lambda: self.status(bead).get("status") == "waiting")
        return self.status(bead)["request"]

    def answers(self, bead: str) -> list:
        return [said for method, said in self.fakes[bead].seen if method == "answer"]


def git(where: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.test"]
    return subprocess.run(["git", *who, *args], cwd=where, check=True, capture_output=True, text=True).stdout
