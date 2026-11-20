"""tests/av/board_seed.py: the seeded board the board tests share — two repos among av's pages, a task
in every state, built from the fakes the act and board tests use. The ticket file's spec page renders
with cmark, so these are not pure."""

from pathlib import Path

import pytest
from avlib import acp, act, board
from board_seed import build


@pytest.fixture(autouse=True)
def _end_agents():
    yield
    acp.end_all(0.5)


def _collect(repo) -> dict:
    got = board.collect(repo.project, now=repo.tracker.bd.now)
    assert got is not None
    return got[1]


def _states(repo) -> dict[str, str]:
    data = _collect(repo)
    return {i["id"]: board.task_state(i, data) for i in data["issues"]}


def test_two_repos_each_read_their_own_tracker(tmp_path: Path, monkeypatch):
    seed = build(tmp_path, monkeypatch)

    assert board.registered() == {repo.project: repo.key for repo in seed.repos}
    north, south = (_collect(repo)["issues"] for repo in seed.repos)
    assert {i["id"] for i in north} == set(seed.repos[0].tracker.bd.beads)
    assert {i["id"] for i in south} == set(seed.repos[1].tracker.bd.beads)
    assert not ({i["id"] for i in north} & {i["id"] for i in south})


def test_every_state_has_a_task(tmp_path: Path, monkeypatch):
    seed = build(tmp_path, monkeypatch)

    shown = {bead: state for repo in seed.repos for bead, state in _states(repo).items()}
    for state in board.state._STATES:
        bead = seed.task(state)
        assert shown.get(bead) == state, f"{state}: {bead} shows {shown.get(bead)}"


def test_the_default_seed_holds_what_the_board_tests_need(tmp_path: Path, monkeypatch):
    seed = build(tmp_path, monkeypatch)

    north, south = (_collect(repo) for repo in seed.repos)
    # One epic title has a child in each repo.
    titles = [{i["title"] for i in data["issues"] if i["issue_type"] == "epic"} for data in (north, south)]
    [title] = titles[0] & titles[1]
    for data in (north, south):
        epic = next(i for i in data["issues"] if i["issue_type"] == "epic" and i["title"] == title)
        assert epic["id"] in data["parents"].values(), f"no child under {epic['id']}"

    # One task names a ticket file that is there.
    [spec] = north["specs"].values()
    assert spec.is_file() and spec.is_relative_to(seed.repos[0].project.resolve())
    assert any(i.get("spec_id") in north["specs"] for i in north["issues"])

    # One task's agent waits on a permission request it has not been answered.
    asking = acp.held(seed.repos[0].project)[seed.task("needs_you")]
    assert asking["status"] == "waiting" and isinstance(asking["request"], dict)

    # One repo has a stale-claim finding.
    assert any(found["rule"] == "stale-claim" for found in north["findings"])
    assert not any(found["rule"] == "stale-claim" for found in south["findings"])

    # A done task has a dependent that is not done.
    done = seed.task("done")
    dependents = [
        i
        for i in south["issues"]
        if i["status"] in board.state._LIVE and any(d["depends_on_id"] == done for d in i.get("dependencies") or [])
    ]
    assert dependents


def test_a_thousand_tasks_on_request(tmp_path: Path, monkeypatch):
    seed = build(tmp_path, monkeypatch, repos=1, tasks=1000)

    assert len(_collect(seed.repos[0])["issues"]) == 1000


def test_a_step_reaches_the_tracker_of_its_repo(tmp_path: Path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    north, south = seed.repos

    before = north.tracker.bd.export()
    bead = south.tracker.bd.create("Scratch the routing check")
    assert act.step(south.project, "cancel", bead).done
    assert south.tracker.bd.beads[bead]["status"] == "closed"
    assert north.tracker.bd.export() == before


def test_an_empty_repo_on_request(tmp_path: Path, monkeypatch):
    seed = build(tmp_path, monkeypatch, repos=1, tasks=0)

    assert list(board.registered()) == [seed.repos[0].project]
    assert _collect(seed.repos[0])["issues"] == []
