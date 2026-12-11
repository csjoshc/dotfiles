"""A board seeded for tests, built from the fakes the tests already have.

`build` makes the repos under the test's `tmp_path`, each with its tracker in memory (FakeBd), its
board page written and registered as `av board` leaves it, and every started task's agent a real acp
client over an in-process fake (fake_acp.py), on act_support's in-memory worktrees, pulls and git
(Host, Agents). The tracker's calls — every bd call goes through `avlib.tracker.run`, and the sweep's
fixes through `board.inputs.fix` — are routed to the tracker of the project they name, so one board spans the repos and a press in one
changes only its own.

A later test changes the seed through the `Seed` handles — the repos and their trackers, the host,
the fake agents — instead of writing a second double or editing a shared one.
"""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import registry
from avlib.acp import supervisor
from avlib.act import landing
from avlib.board import inputs, joined, live, paths
from avlib.routes import board_stream

sys.path.insert(0, str(Path(__file__).resolve().parent))

from act_support import _ACP, NOW, Agents, Host, Tracker
from avlib.act.landing import step
from fake_acp import FakeAgent
from fake_bd import FakeBd, answer_reads, answer_writes

_REPO_NAMES = ("north", "south", "east", "west")
# The epic the board draws across the repos: beads cannot span trackers, so it is two epics with one title.
EPIC = "One board across the org's repos"
# The page reads the time the trackers start at, not the browser's clock: board_at puts this in the
# address (App.jsx's test hook), so a seeded stamp sits where the seed put it on any real day.
PAGE_NOW = f"now={int(NOW.timestamp() * 1000)}"
# The span the unfolded Done column shows, back from that time.
WEEK = timedelta(days=7)


def recent(view: dict) -> bool:
    """Whether a done task's close is inside the week the unfolded Done column shows."""
    return bool(view.get("closed")) and datetime.fromisoformat(view["closed"]) >= NOW - WEEK


@dataclass(frozen=True)
class Repo:
    """One repo of the seed: its root, the page id its board is registered under, its name (also its
    beads' prefix) and its tracker in memory."""

    project: Path
    key: str
    name: str
    tracker: Tracker


# Every seed built in this process whose background threads have not been closed yet.
_ACTIVE: list[Seed] = []


class Seed:
    """What a test reads or changes of the seeded board.

    `repos` holds each repo's handles; `host` is the in-memory host the started tasks' worktrees,
    pulls and git run on; `agents` is the fake agent of each started task by bead id; `task` answers
    the bead of the seeded task in a state. `until` waits on the agents' asynchronous turns, as the
    act tests' `Agents.until` does.
    """

    def __init__(self, repos: list[Repo], host: Host, agents: Agents) -> None:
        self.repos, self.host, self.agents = repos, host, agents.fakes
        self._agents = agents
        self._tasks: dict[tuple[int, str], str] = {}
        self._threads: list[threading.Thread] = []

    def task(self, state: str, repo: int = 0) -> str:
        """The bead of the default task in `state`: the one of `repo` when several hold it."""
        bead = self._tasks.get((repo, state))
        if bead is None:
            [bead] = [b for (_, s), b in self._tasks.items() if s == state]
        return bead

    def until(self, what: str, held: Callable[[], bool]) -> None:
        """Wait for `held` to answer true, naming what it is, as the act tests wait on an agent."""
        self._agents.until(what, held)

    def close(self, grace: float = 0.5) -> None:
        """End every agent and join every background start thread of this seed while the test's
        monkeypatches are still installed."""
        try:
            supervisor.end_all(grace)
            stuck: list[threading.Thread] = []
            for thread in self._threads:
                thread.join(timeout=5)
                if thread.is_alive():
                    stuck.append(thread)
        finally:
            if self in _ACTIVE:
                _ACTIVE.remove(self)
        assert not stuck, f"board_seed thread(s) did not exit: {', '.join(t.name for t in stuck)}"

    def _task(self, repo: int, state: str, bead: str) -> None:
        self._tasks[repo, state] = bead


def close_all(grace: float = 0.5) -> None:
    """End every agent and join every background start thread of every seed built so far."""
    supervisor.end_all(grace)
    seeds = list(_ACTIVE)
    _ACTIVE.clear()
    first_error: BaseException | None = None
    for seed in seeds:
        try:
            seed.close(grace)
        except BaseException as exc:
            if first_error is None:
                first_error = exc
    if first_error is not None:
        raise first_error


def drop_kept_boards() -> None:
    """What the server keeps of a board lives as long as its process does: the views last published
    for each repo key and the moves recorded while no page listened (routes/board_stream.py), and a collect
    per repo (board/joined.py). Browser tests run in one process and reuse the same repo keys, so
    without this a test's event stream would open with the board of the test before it."""
    with board_stream._LOCK:
        board_stream._LAST.clear()
        board_stream._STALE.clear()
    joined._KEPT.clear()


def build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    repos: int = 2,
    tasks: int | None = None,
    *,
    starting: bool = True,
) -> Seed:
    """Seed `repos` repos under `tmp_path` and answer their Seed.

    `tasks` replaces the first repo's default tasks with that many plain ones: `repos=1, tasks=0` is
    a first-time user's board. Every repo still gets its board page among av's pages.
    Set `starting=False` for fixtures that must stay stable past the ACP startup timeout.
    """
    if _ACTIVE:
        close_all()
    made = [_repo(tmp_path, name) for name in _names(repos)]
    _route(made, monkeypatch)
    host = Host(made[0].tracker.bd, made[0].project)
    host.install(monkeypatch)
    _managed_merge(host, monkeypatch)
    agents = Agents(made[0].project)
    for name, real in _ACP.items():
        monkeypatch.setattr(supervisor, name, real)
    monkeypatch.setattr(supervisor, "_HOST", True)
    monkeypatch.setattr(supervisor, "_spawn", agents.spawn)
    seed = Seed(made, host, agents)
    _ACTIVE.append(seed)
    if tasks is None:
        _seed_first(made[0], seed, agents, starting)
    else:
        _many(made[0], tasks)
    for index, repo in enumerate(made[1:], start=1):
        _seed_more(repo, index, seed, host, agents)
    for repo in made:
        live.refresh(repo.project)
        registry.save_page(repo.key, str(paths.page_path(repo.project)))
    if tasks is None:
        _stale_claim(made[0])
    return seed


def _managed_merge(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the shared managed merge, as the clean-up tests do: it checks test-impact evidence
    these seeds have none of, and the one gh call it makes is what a board test asserts around. The
    host answers the call as GitHub would, and records it in `host.ran`."""

    def merge(project: Path, pr: str, base: str | None = None, head: str | None = None,
              repo: str | None = None) -> SimpleNamespace:
        code, said = host.run(
            project, ["gh", "pr", "merge", str(pr), "--merge", "--match-head-commit", head or ""], 60
        )
        return SimpleNamespace(merged=code == 0, said=said.strip())

    monkeypatch.setattr(landing.managed_merge, "merge", merge)


def _names(count: int) -> list[str]:
    return [*_REPO_NAMES[:count], *(f"repo{i}" for i in range(len(_REPO_NAMES), count))]


def _repo(tmp_path: Path, name: str) -> Repo:
    project = tmp_path / name
    project.mkdir(parents=True)
    tracker = Tracker(project)
    tracker.bd = FakeBd(NOW, prefix=name, root=project)
    return Repo(project=project, key=name, name=name, tracker=tracker)


def _route(repos: list[Repo], monkeypatch: pytest.MonkeyPatch) -> None:
    """Send the tracker's calls to the tracker of the project they name, and have each board refresh
    measure from its tracker's own time, so no claim of a seed goes stale as the real days pass."""
    answer_reads(monkeypatch, lambda project, *args: _tracker(repos, project).read(project, *args))
    answer_writes(monkeypatch, lambda project, argv: _tracker(repos, project).run(project, argv))
    monkeypatch.setattr(inputs, "fix", lambda project, argv: _tracker(repos, project).bd.run(argv) == 0)
    refresh = getattr(live.refresh, "__wrapped__", live.refresh)
    # `seen` is handed to the refresh, as the real one's caller passes it: a look after a press
    # reaches the settle hooks here too.

    def routed(project: Path, seen: Callable | None = None) -> Path | None:
        return refresh(project, now=_tracker(repos, project).bd.now, seen=seen)

    routed.__wrapped__ = refresh  # type: ignore[attr-defined]
    monkeypatch.setattr(live, "refresh", routed)


def _tracker(repos: list[Repo], where: Path | str) -> Tracker:
    """The tracker of the repo `where` is in, a task worktree's repo included."""
    real = Path(os.path.realpath(where))
    found = next((r.tracker for r in repos if real.is_relative_to(r.project.resolve())), None)
    assert found is not None, f"no seeded repo holds {where}"
    return found


def _seed_first(repo: Repo, seed: Seed, agents: Agents, starting: bool) -> None:
    """The first repo's default seed: the live half of the state table, the shared epic's child here,
    and the one task with a ticket file."""
    bd = repo.tracker.bd
    epic = bd.create(EPIC, kind="epic")
    seed._task(0, "ready", bd.create("Make the board's empty state read well"))
    waiting = bd.create("Wire the board's filter bar", parent=epic)
    bd.block(waiting, seed.task("ready"))
    seed._task(0, "waiting", waiting)
    held = bd.create("Audit the claim leases")
    assert bd.run(["bd", "update", held, "--status", "in_progress", "--assignee", "quinn"]) == 0
    seed._task(0, "held", held)
    ticket = repo.project / "tickets" / "seed-demo.md"
    ticket.parent.mkdir()
    ticket.write_text('---\nid: "seed-demo"\nStage: "BUILD"\n---\n\nThe ticket the seeded task names.\n')
    bd.create("Keep the ticket current", spec_id="tickets/seed-demo.md")
    seed._task(0, "working", _start(repo, agents, "WAIT for the parser tests", "working"))
    seed._task(0, "needs_you", _start(repo, agents, "ASK before pruning the archive", "waiting"))
    if starting:
        seed._task(0, "starting", _starting(repo, seed, agents, "Reconnect the docs build"))


def _seed_more(repo: Repo, index: int, seed: Seed, host: Host, agents: Agents) -> None:
    """The other repos' default seed: the done half of the state table, the same epic's title with a
    child of its own, a done task an open one still waits on, and a pull request In review."""
    bd, project = repo.tracker.bd, repo.project
    epic = bd.create(EPIC, kind="epic")
    dependent = bd.create("Backfill the seed's notes", parent=epic)
    done = bd.create("Ship the seeded board")
    assert bd.run(["bd", "close", done, "--reason", "landed abc1234 on feat/seed"]) == 0
    bd.block(dependent, done)
    seed._task(index, "done", done)
    cancelled = bd.create("Drop the old sketch")
    assert step(project, "cancel", cancelled).done
    seed._task(index, "cancelled", cancelled)
    seed._task(index, "failed", _start(repo, agents, "FAIL on the lint step", "failed"))
    stopped = bd.create("Trim the release notes")
    assert step(project, "start", stopped).done
    assert step(project, "stop", stopped).done
    seed._task(index, "stopped", stopped)
    number = 30 + index
    review = bd.create("Open the seeded board's page")
    assert step(project, "start", review).done
    agents.until(f"{review} is idle", lambda: supervisor.held(project).get(review, {}).get("status") == "idle")
    # The pull is what the review is of; a bead that already carried its ref would refuse Start.
    bd.beads[review]["external_ref"] = f"gh-{number}"
    host.origin.add(f"task/{review}")
    host.pulls.append(
        {
            "number": number,
            "state": "OPEN",
            "isDraft": False,
            "title": "The seeded board's page",
            "url": f"https://github.com/{repo.name}/app/pull/{number}",
            "headRefName": f"task/{review}",
        }
    )
    seed._task(index, "in_review", review)


def _many(repo: Repo, count: int) -> None:
    for i in range(1, count + 1):
        repo.tracker.bd.create(f"Seed task {i}")


def _start(repo: Repo, agents: Agents, title: str, status: str) -> str:
    """Create the task and start its agent; answer its bead once the agent holds `status`. The
    marker word in `title` decides the fake agent's turn, as the act tests' titles do."""
    bead = repo.tracker.bd.create(title)
    assert step(repo.project, "start", bead).done
    agents.until(f"{bead} is {status}", lambda: supervisor.held(repo.project).get(bead, {}).get("status") == status)
    return bead


def _starting(repo: Repo, seed: Seed, agents: Agents, title: str) -> str:
    """Create the task and start an agent whose `session/new` is never answered: it stays Starting,
    as one slow to open does. The press runs on a thread of its own, since it keeps the start's own
    wait while the build goes on."""
    bead = repo.tracker.bd.create(title)
    agents.fakes[bead] = FakeAgent(answers={"session/new": lambda *_args: True})
    thread = threading.Thread(target=step, args=(repo.project, "start", bead), daemon=True)
    seed._threads.append(thread)
    thread.start()
    agents.until(f"{bead} is starting", lambda: supervisor.held(repo.project).get(bead, {}).get("status") == "starting")
    return bead


def _stale_claim(repo: Repo) -> None:
    """A claim gone quiet: the bead is claimed, then every stamp that says so is moved back, so the
    sweep finds it stale and hands `bd reclaim` over. It is seeded after the board file is written:
    a refresh applies the reclaim, which is what the board is for."""
    bd = repo.tracker.bd
    bead = bd.create("Finish the claims audit")
    assert bd.run(["bd", "update", bead, "--claim"]) == 0
    quiet = (bd.now - timedelta(days=3)).isoformat()
    bd.beads[bead].update(
        updated_at=quiet, lease_expires_at=(bd.now - timedelta(hours=1)).isoformat(), heartbeat_at=quiet
    )
