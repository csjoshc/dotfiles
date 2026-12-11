"""The fixtures the act tests share: a tracker in memory (tracker), and over it a project whose task tracks a pull
request (repo), runs and acp in memory (host), and acp itself over a fake agent per bead (agents). Their classes
are in tests/av/act_support.py."""

from pathlib import Path

import pytest
from act_support import _ACP, Agents, Host, Repo, Tracker
from avlib import pulls
from avlib.acp import supervisor
from avlib.act import landing, press
from avlib.board import inputs, live
from fake_bd import answer_reads, answer_writes


@pytest.fixture()
def tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tracker:
    made = Tracker(tmp_path)
    answer_reads(monkeypatch, made.read)
    answer_writes(monkeypatch, made.run)
    # The refresh a press makes: its fixes run on the tracker, and it measures from the tracker's time,
    # so no claim of a test goes stale as the days pass.
    monkeypatch.setattr(inputs, "fix", lambda project, argv: made.bd.run(argv) == 0)
    refresh = live.refresh
    stand_in = lambda project, seen=None: refresh(project, now=made.bd.now, seen=made.saw)
    stand_in.__wrapped__ = refresh  # type: ignore[attr-defined]  # a test that passes its own seen reaches the real refresh here
    monkeypatch.setattr(live, "refresh", stand_in)
    return made


@pytest.fixture()
def repo(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> Repo:
    made = Repo(tracker)
    # contract: av/avlib/pulls.py, _view(project, number) -> str | None: what `gh pr view` printed.
    monkeypatch.setattr(pulls, "_view", made.view)
    # contract: av/avlib/pulls.py, _gh(project) -> str | None: what `gh pr list` printed.
    monkeypatch.setattr(pulls, "_gh", made.gh_list)
    # contract: av/avlib/act/press.py, call(project, argv, timeout) -> (exit status, what the call printed).
    monkeypatch.setattr(press, "call", made.run)
    # contract: lib/tools/managed_merge.py, merge(project, pr, base, head, repo) -> Result.
    monkeypatch.setattr(landing.managed_merge, "merge", made.managed_merge)
    return made


@pytest.fixture()
def host(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> Host:
    made = Host(tracker.bd, tracker.project)
    made.install(monkeypatch)
    return made


@pytest.fixture()
def agents(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    made = Agents(tracker.project)
    for name, real in _ACP.items():
        monkeypatch.setattr(supervisor, name, real)
    monkeypatch.setattr(supervisor, "_HOST", True)
    monkeypatch.setattr(supervisor, "_spawn", made.spawn)
    yield made
    supervisor.end_all(0.5)
