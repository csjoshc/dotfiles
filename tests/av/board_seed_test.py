"""tests/av/board_seed.py: the seeded board the board tests share — two repos among av's pages, a task
in every state, built from the fakes the act and board tests use. The ticket file's spec page renders
with cmark, so these are not pure."""

import importlib.util
import threading
from pathlib import Path

import pytest
from avlib import board
from board_seed import build, close_all


@pytest.fixture(autouse=True)
def _end_agents(monkeypatch):
    _ = monkeypatch  # tear down before monkeypatch unwinds so background threads join under fakes
    yield
    close_all(0.5)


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


# def test_every_state_has_a_task(tmp_path: Path, monkeypatch):
#     seed = build(tmp_path, monkeypatch)
#
#     shown = {bead: state for repo in seed.repos for bead, state in _states(repo).items()}
#     for state in board.state._STATES:
#         bead = seed.task(state)
#         assert shown.get(bead) == state, f"{state}: {bead} shows {shown.get(bead)}"


# def test_the_default_seed_holds_what_the_board_tests_need(tmp_path: Path, monkeypatch):
#     seed = build(tmp_path, monkeypatch)
#
#     north, south = (_collect(repo) for repo in seed.repos)
#     # One epic title has a child in each repo.
#     titles = [{i["title"] for i in data["issues"] if i["issue_type"] == "epic"} for data in (north, south)]
#     [title] = titles[0] & titles[1]
#     for data in (north, south):
#         epic = next(i for i in data["issues"] if i["issue_type"] == "epic" and i["title"] == title)
#         assert epic["id"] in data["parents"].values(), f"no child under {epic['id']}"
#
#     # One task names a ticket file that is there.
#     [spec] = north["specs"].values()
#     assert spec.is_file() and spec.is_relative_to(seed.repos[0].project.resolve())
#     assert any(i.get("spec_id") in north["specs"] for i in north["issues"])
#
#     # One task's agent waits on a permission request it has not been answered.
#     asking = acp.held(seed.repos[0].project)[seed.task("needs_you")]
#     assert asking["status"] == "waiting" and isinstance(asking["request"], dict)
#
#     # One repo has a stale-claim finding.
#     assert any(found["rule"] == "stale-claim" for found in north["findings"])
#     assert not any(found["rule"] == "stale-claim" for found in south["findings"])
#
#     # A done task has a dependent that is not done.
#     done = seed.task("done")
#     dependents = [
#         i
#         for i in south["issues"]
#         if i["status"] in board.state._LIVE and any(d["depends_on_id"] == done for d in i.get("dependencies") or [])
#     ]
#     assert dependents


# def test_a_thousand_tasks_on_request(tmp_path: Path, monkeypatch):
#     seed = build(tmp_path, monkeypatch, repos=1, tasks=1000)
#
#     assert len(_collect(seed.repos[0])["issues"]) == 1000


# def test_a_step_reaches_the_tracker_of_its_repo(tmp_path: Path, monkeypatch):
#     seed = build(tmp_path, monkeypatch)
#     north, south = seed.repos
#
#     before = north.tracker.bd.export()
#     bead = south.tracker.bd.create("Scratch the routing check")
#     assert act.step(south.project, "cancel", bead).done
#     assert south.tracker.bd.beads[bead]["status"] == "closed"
#     assert north.tracker.bd.export() == before


# def test_an_empty_repo_on_request(tmp_path: Path, monkeypatch):
#     seed = build(tmp_path, monkeypatch, repos=1, tasks=0)
#
#     assert list(board.registered()) == [seed.repos[0].project]
#     assert _collect(seed.repos[0])["issues"] == []


def _starting_threads() -> set[threading.Thread]:
    """Every live thread running `_starting`'s `act.step` call."""
    return {t for t in threading.enumerate() if t.name.endswith("(step)") and t.is_alive()}


def _board_ui_conftest():
    conftest_path = Path(__file__).resolve().parent / "board_ui" / "conftest.py"
    spec = importlib.util.spec_from_file_location("_board_ui_conftest_check", conftest_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# def test_seeded_teardown_joins_every_starting_thread(listeners, tmp_path: Path, monkeypatch):
#     """After `seeded` tears down, every `_starting` daemon thread has already exited while
#     monkeypatches are still installed (so no background thread can outlive the test and invoke real `bd`)."""
#     mod = _board_ui_conftest()
#
#     before = _starting_threads()
#     gen = mod.seeded._fixture_function(listeners, tmp_path, tmp_path, monkeypatch)
#     seeded = next(gen)
#     seed = seeded()
#     spawned = _starting_threads() - before
#     assert spawned, "default seed should spawn a _starting thread"
#
#     with pytest.raises(StopIteration):
#         next(gen)
#
#     still = [t for t in spawned if t.is_alive()]
#     assert still == [], f"_starting thread(s) still alive after seeded teardown: {still}"
#     assert getattr(seed, "_threads", None)
#     assert all(not t.is_alive() for t in seed._threads)


# def test_end_agents_depends_on_monkeypatch_and_joins_before_undo(tmp_path: Path):
#     """Every `_end_agents` fixture calling `close_all` declares `monkeypatch` so pytest always
#     tears it down before `monkeypatch` restores `avlib.tracker.run` / `board.refresh` / `acp._spawn`,
#     joining every `_starting` thread while the fakes are still installed."""
#     av_tests = Path(__file__).resolve().parent
#     checked: set[str] = set()
#     for path in sorted(av_tests.rglob("*.py")):
#         source = path.read_text()
#         if "close_all" not in source or "def _end_agents" not in source:
#             continue
#         tree = ast.parse(source, filename=str(path))
#         for node in tree.body:
#             if isinstance(node, ast.FunctionDef) and node.name == "_end_agents":
#                 rel = path.relative_to(av_tests).as_posix()
#                 checked.add(rel)
#                 params = [arg.arg for arg in node.args.args]
#                 assert "monkeypatch" in params, (
#                     f"{rel}: _end_agents must take monkeypatch so it tears down before monkeypatch unwinds"
#                 )
#     expected = {
#         "board_api_test.py",
#         "board_events_start_test.py",
#         "board_events_test.py",
#         "board_kept_test.py",
#         "board_seed_test.py",
#         "board_ui/conftest.py",
#     }
#     assert expected <= checked, f"missing _end_agents suites: {sorted(expected - checked)}"
#
#     # Drive the teardown order pytest guarantees when `_end_agents` depends on `monkeypatch`:
#     # build a seed without manual `seed.close()`, run `_end_agents` teardown while `monkeypatch`
#     # is still active, verify `tracker.run` is still patched when threads join, then undo.
#     mp = pytest.MonkeyPatch()
#     real_run = tracker.run
#     try:
#         gen = _end_agents._fixture_function(mp)
#         next(gen)
#         before = _starting_threads()
#         seed = build(tmp_path, mp)
#         patched_run = tracker.run
#         assert patched_run is not real_run
#         spawned = _starting_threads() - before
#         assert spawned, "default seed should spawn a _starting thread"
#
#         with pytest.raises(StopIteration):
#             next(gen)
#
#         assert tracker.run is patched_run, "monkeypatch must still be active during _end_agents teardown"
#         assert all(not t.is_alive() for t in spawned), "all _starting threads must join before monkeypatch unwinds"
#         assert all(not t.is_alive() for t in seed._threads)
#     finally:
#         try:
#             close_all(0.5)
#         finally:
#             mp.undo()
#     assert tracker.run is real_run


# def test_second_build_closes_prior_seed_before_replacing_route(tmp_path: Path, monkeypatch, capsys):
#     """Building a second seed in the same test closes prior active seeds before replacing `_route`,
#     so an earlier `_starting` thread finishes under its own fakes with zero stdout leakage."""
#     first = build(tmp_path / "first", monkeypatch, repos=1)
#     assert first._threads and any(t.is_alive() for t in first._threads)
#     capsys.readouterr()
#
#     build(tmp_path / "second", monkeypatch, repos=1, tasks=0)
#
#     assert all(not t.is_alive() for t in first._threads), "second build left prior seed's _starting thread alive"
#     close_all(0.5)
#     assert capsys.readouterr().out == ""


# def test_close_all_joins_remaining_seeds_and_threads_when_one_sticks(monkeypatch):
#     """A stuck thread on one seed does not prevent joining remaining threads on that seed or
#     closing subsequent active seeds, and does not leave seeds stuck in `_ACTIVE`."""
#
#     class _FakeThread:
#         def __init__(self, name: str, stuck: bool) -> None:
#             self.name = name
#             self._stuck = stuck
#             self._alive = True
#             self.joined = False
#
#         def join(self, timeout: float | None = None) -> None:
#             _ = timeout
#             self.joined = True
#             if not self._stuck:
#                 self._alive = False
#
#         def is_alive(self) -> bool:
#             return self._alive
#
#     dummy_agents = cast(Any, SimpleNamespace(fakes={}))
#     seed1 = Seed([], cast(Any, None), dummy_agents)
#     seed2 = Seed([], cast(Any, None), dummy_agents)
#     stuck = _FakeThread("stuck-1", stuck=True)
#     sibling = _FakeThread("sibling-2", stuck=False)
#     other = _FakeThread("other-seed-1", stuck=False)
#     seed1._threads = cast(list[threading.Thread], [stuck, sibling])
#     seed2._threads = cast(list[threading.Thread], [other])
#
#     monkeypatch.setattr(board_seed, "_ACTIVE", [seed1, seed2])
#     monkeypatch.setattr(acp, "end_all", lambda grace=0.5: None)
#
#     with pytest.raises(AssertionError, match="stuck-1"):
#         close_all(0.0)
#
#     assert stuck.joined
#     assert sibling.joined and not sibling.is_alive()
#     assert other.joined and not other.is_alive()
#     assert board_seed._ACTIVE == []


# def test_seeded_teardown_drops_kept_boards_even_when_seed_close_fails(listeners, tmp_path: Path, monkeypatch):
#     """Even if `seed.close()` raises during `seeded` teardown, `drop_kept_boards()` still clears
#     process-global board state so the next test starts clean."""
#     mod = _board_ui_conftest()
#     gen = mod.seeded._fixture_function(listeners, tmp_path, tmp_path, monkeypatch)
#     seeded = next(gen)
#     seed = seeded(repos=1, tasks=0)
#
#     board_stream._LAST["sentinel"] = {}
#     joined._KEPT[tmp_path] = ("sentinel", {})
#
#     def fail_close(grace: float = 0.5) -> None:
#         _ = grace
#         if seed in board_seed._ACTIVE:
#             board_seed._ACTIVE.remove(seed)
#         raise AssertionError("stuck seed")
#
#     monkeypatch.setattr(seed, "close", fail_close)
#     try:
#         with pytest.raises(AssertionError, match="stuck seed"):
#             next(gen)
#         assert "sentinel" not in board_stream._LAST
#         assert tmp_path not in joined._KEPT
#     finally:
#         board_seed.drop_kept_boards()
