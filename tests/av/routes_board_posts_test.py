"""routes/board_posts.py: what a board's shell posts (a step, the plan before a Cancel, the pull request and its
merge, a Reply, View changes, New task), each taken from the board's own shell alone and on the one board alone (a
repo's own board page refuses them and redirects its GET), and the refresh of a board after an agent's change
(act/refresher.py). In-process servers (the `servers` fixture
in conftest.py), no subprocess; the request helpers are in server_support.py, and Bd, Gh and board_page are in
server_doubles_support.py."""

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import core, deliver, kinds, passkey, threads, views
from avlib.acp import supervisor
from avlib.act import press, refresher
from avlib.act.landing import step
from avlib.board import inputs, joined, live, paths, repos, state
from avlib.routes import board_posts
from board_seed import build, close_all
from fake_bd import answer_reads, answer_writes
from opened import open_page
from server_doubles_support import CONFIRM, HEAD, STEP, Bd, Gh, board_page
from server_support import call, comment, own_host, page, refused

pytestmark = pytest.mark.pure


def test_an_agents_change_refreshes_its_board_once_more_however_often_it_changes(tmp_path, monkeypatch):
    refreshing, done = threading.Event(), threading.Event()
    refreshed: list[Path] = []

    def refresh(project, seen=None):
        refreshed.append(project)
        refreshing.set()
        done.wait(5)

    monkeypatch.setattr(live, "refresh", refresh)
    monkeypatch.setattr(live, "watch_running", lambda project: False)
    refresher.changed(tmp_path)
    assert refreshing.wait(5)
    for _ in range(3):
        refresher.changed(tmp_path)
    done.set()
    end = time.monotonic() + 5
    while tmp_path in refresher._REFRESHING and time.monotonic() < end:
        time.sleep(0.005)
    assert refreshed == [tmp_path, tmp_path]


@pytest.fixture()
def seeded(monkeypatch, tmp_path):
    """The seeded board, its agents ended before monkeypatch unwinds so their threads join under the fakes."""
    seed = build(tmp_path, monkeypatch)
    yield seed
    close_all(0.5)


def _the_board() -> str:
    """The signed id of the one board's page, opened over the hub file."""
    path = paths.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(path)


def _hub_for(project) -> tuple[str, str]:
    """The one board's signed id and the key its posts name `project` by (its own board page's)."""
    return _the_board(), open_page(board_page(project)).partition(".")[0]


def test_a_review_press_hands_act_the_verb_the_bead_and_the_repo(servers, seeded, monkeypatch):
    """A panel's Request review press is one step: the route reads the verb, the bead and the repo's
    project and hands them to act. What the review action does behind that handoff has its own test."""
    # red-first: exempt preservation; the browser test this replaces posted the same verb, and no route changed.
    bead = seeded.task("in_review", 1)
    view = next(task for task in views.snapshot(joined.gather())["tasks"] if task["id"] == bead)
    repo = next(repo for repo in seeded.repos if view["id"].startswith(f"{repo.name}-"))
    asked: list[tuple[Path, str, str]] = []

    def step(project, verb, pressed, harness=None, folder=None, changed=None, request=None, pid=None, confirm=None):
        asked.append((project, verb, pressed))
        return SimpleNamespace(done=True, said="asked a reviewer to start")

    monkeypatch.setattr(board_posts, "step", step)
    signed = _the_board()

    status, content_type, body = page(
        "POST", f"/p/{signed}/act", {"repo": repo.key, "verb": "review", "bead": bead}, own_host(signed)
    )

    assert (status, content_type, json.loads(body)) == (
        200, "application/json", {"done": True, "said": "asked a reviewer to start"}
    )
    assert asked == [(repo.project, "review", bead)]


def test_repo_board_redirects_and_refuses_board_posts(servers, tmp_path, monkeypatch):
    monkeypatch.setattr(board_posts, "create_plan", lambda: {"harnesses": []})
    signed = open_page(board_page(tmp_path / "proj"))
    route = f"/p/{signed}"
    host = own_host(signed)

    assert page("GET", f"{route}/", host=host)[0] == 302
    body = {"repo": signed.partition(".")[0]}
    assert refused(page("POST", f"{route}/create-plan", body, host))["said"] == "only a board page creates a task"

    hub = repos.hub_page()
    assert hub is not None
    hub_signed = core.sign(hub)
    assert page("POST", f"/p/{hub_signed}/create-plan", body, own_host(hub_signed))[0] == 200


def test_a_step_posted_by_a_boards_shell_runs_in_its_project(servers, tmp_path, monkeypatch):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    bd = Bd(monkeypatch)
    project = tmp_path / "proj"
    path = board_page(project)
    signed = open_page(path)
    hub, key = _the_board(), signed.partition(".")[0]
    status, content_type, body = page("POST", f"/p/{hub}/act", {**STEP, "repo": key}, own_host(hub))
    assert (status, content_type, json.loads(body)) == (200, "application/json", {"done": True, "said": "claimed p-1"})
    assert bd.calls == [(project, ["bd", "reclaim", "--id", "p-1"])]
    # What bd refuses is an answer too, in bd's words; whatever else the post held is no part of the call.
    bd.answer = (1, "cannot close p-1: <b>1 open child</b>\n")
    more = {"verb": "close", "bead": "p-1", "detail": "bd close p-1 --reason x --force", "text": "close them all", "repo": key}
    status, _, body = page("POST", f"/p/{hub}/act", more, own_host(hub))
    assert (status, json.loads(body)) == (200, {"done": False, "said": "cannot close p-1: <b>1 open child</b>"})
    assert bd.calls[1:] == [(project, ["bd", "close", "p-1", "--reason", "Closed from the board"])]
    # A step files no request, and the board's own page redirects to the one board its client runs on.
    assert not threads.Thread(deliver.canonical(str(path))).requests
    status, _, _ = page("GET", f"/p/{signed}/", host=own_host(signed))
    assert status == 302
    # No route of the API runs one.
    for route in ("/api/act", f"/p/{signed}/act", "/act"):
        assert call(servers, route, {"path": str(path), **STEP})[0] in (403, 404), route
    assert len(bd.calls) == 2



def test_a_step_is_refused_on_a_page_that_is_not_a_board(servers, tmp_path, monkeypatch):
    bd = Bd(monkeypatch)
    report = tmp_path / "report.html"
    report.write_text("<html><body><p>Sales rose.</p></body></html>")
    named_alike = tmp_path / "site" / "board" / "index.html"
    beside = paths.page_path(tmp_path / "proj").with_name("spec-x.html")
    for other in (named_alike, beside):
        other.parent.mkdir(parents=True)
        other.write_text("<html><body><p>Not a board.</p></body></html>")
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    for subject in (report, named_alike, beside, doc):
        signed = open_page(subject)
        host = None if subject == doc else own_host(signed)
        # The page is there and takes what any page may: the refusal below is of the step.
        assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"), host)[0] == 200
        assert refused(page("POST", f"/p/{signed}/act", STEP, host))["said"] == "only a board page runs a step", subject
    assert bd.calls == []



def test_a_step_not_posted_by_the_pages_own_shell_runs_nothing(servers, tmp_path, monkeypatch):
    bd = Bd(monkeypatch)
    signed = open_page(board_page(tmp_path / "proj"))
    host = own_host(signed)
    name = host.partition(":")[0]
    not_from_the_shell = {
        "no Origin": {"Origin": None},
        "the origin of another site": {"Origin": "http://evil.example"},
        # Where the board's own frame is, and what a browser says of a post from it.
        "the origin of its frame": {"Origin": f"http://{name}:{core.content_port()}"},
        "a same-site post": {"Sec-Fetch-Site": "same-site"},
        "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
        "plain text": {"Content-Type": "text/plain"},
        "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
        "no content type": {"Content-Type": None},
    }
    for what, header in not_from_the_shell.items():
        assert page("POST", f"/p/{signed}/act", STEP, host, header)[0] == 403, what
    # Under another host than the page's own, the shell's headers open nothing either.
    assert page("POST", f"/p/{signed}/act", STEP)[0] == 403
    assert bd.calls == []
    hub, key = _the_board(), signed.partition(".")[0]
    assert page("POST", f"/p/{hub}/act", {**STEP, "repo": key}, own_host(hub))[0] == 200 and len(bd.calls) == 1



def test_a_cancel_not_posted_by_the_pages_own_shell_cancels_nothing(servers, tmp_path, monkeypatch):
    bd = Bd(monkeypatch)
    # A tracker a press can read the task's state from: p-1, Ready, which a Cancel closes.
    task = json.dumps({"_type": "issue", "id": "p-1", "title": "One task", "status": "open", "dependencies": []}) + "\n"
    reads = {("export",): task, ("ready", "--json"): '[{"id": "p-1"}]'}
    answer_reads(monkeypatch, lambda project, *args: reads.get(args))
    monkeypatch.setattr(supervisor, "offers", lambda project: {})
    project = tmp_path / "proj"
    signed = open_page(board_page(project))
    host = own_host(signed)
    name = host.partition(":")[0]
    cancel = {"verb": "cancel", "bead": "p-1"}
    not_from_the_shell = {
        "no Origin": {"Origin": None},
        "the origin of another page": {"Origin": f"http://other.localhost:{core.page_port()}"},
        "the origin of its frame": {"Origin": f"http://{name}:{core.content_port()}"},
        "a same-site post": {"Sec-Fetch-Site": "same-site"},
        "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
        "plain text": {"Content-Type": "text/plain"},
        "no content type": {"Content-Type": None},
    }
    for what, header in not_from_the_shell.items():
        for route, body in (("act", cancel), ("cancel-plan", {"bead": "p-1"})):
            assert page("POST", f"/p/{signed}/{route}", body, host, header)[0] == 403, (what, route)
    assert page("POST", f"/p/{signed}/act", cancel)[0] == 403
    assert bd.calls == []
    # The panel's own posts: the plan reads and closes nothing, and its Confirm cancels the task.
    hub, key = _the_board(), signed.partition(".")[0]
    status, _, plan = page("POST", f"/p/{hub}/cancel-plan", {"bead": "p-1", "repo": key}, own_host(hub))
    assert (status, json.loads(plan)) == (200, {"agent": False, "pull": None, "worktree": "", "kept": [], "branch": "", "origin": False})
    assert bd.calls == []
    assert page("POST", f"/p/{hub}/act", {**cancel, "repo": key}, own_host(hub))[0] == 200
    assert bd.calls == [(project, ["bd", "close", "p-1", "--reason", state.CANCEL_REASON])]



@pytest.mark.parametrize(
    "body",
    [
        {"bead": "p-1"},
        {"verb": "reclaim"},
        {"verb": ["reclaim"], "bead": "p-1"},
        {"verb": "reclaim", "bead": 1},
        {"verb": "reclaim", "bead": ["p-1"]},
        {"verb": "reclaim", "bead": {"id": "p-1"}},
        ["reclaim", "p-1"],
        {},
        # Well formed, and refused by act: a verb outside the table, one that is gone, a bead the tracker does not hold.
        {"verb": "merge", "bead": "p-1"},
        {"verb": "claim", "bead": "p-1"},
        {"verb": "reclaim", "bead": "p"},
        {"verb": "reclaim", "bead": "p-1 --force"},
    ],
)
def test_a_step_with_a_malformed_body_is_answered_400(servers, tmp_path, monkeypatch, body):
    bd = Bd(monkeypatch)
    signed = open_page(board_page(tmp_path / "proj"))
    assert page("POST", f"/p/{signed}/act", body, own_host(signed))[0] == 400
    assert bd.calls == []



MERGE_CALL = ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", HEAD]
SHOWN = {"repo": "o/r", "base": "main", "number": 7, "title": "Add <b>the</b> thing", "state": "open",
         "mergeable": "MERGEABLE", "head": HEAD, "checks": [], "blocked": ""}


def test_the_pull_of_a_bead_is_read_for_a_boards_shell_and_merges_nothing(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    signed = open_page(board_page(tmp_path / "proj"))
    hub, key = _the_board(), signed.partition(".")[0]
    # Whatever else the post holds, the bead alone decides which pull is read.
    asked = {"bead": "p-1", "number": 8, "detail": "https://github.com/o/r/pull/8", "repo": key}
    status, content_type, body = page("POST", f"/p/{hub}/pull", asked, own_host(hub))
    answered = json.loads(body)
    step = answered.pop("passkey")
    assert (status, content_type, answered) == (200, "application/json", SHOWN)
    assert gh.reads == [7] and gh.calls == []
    # With it, the passkey step of its Confirm: a merge's challenge bound to the pull's repo, number and head.
    assert {**step, "ticket": ""} == {"ready": "", "registered": True, "ticket": "", "register": ""}
    assert passkey.bound(step["ticket"]) == ("merge", ("o/r", 7, HEAD))
    # A draft is shown as one: the panel says what the server read, and Confirm is where it is checked.
    gh.pull["isDraft"] = True
    assert json.loads(page("POST", f"/p/{hub}/pull", {"bead": "p-1", "repo": key}, own_host(hub))[2])["state"] == "draft"
    # A bead the tracker does not hold, and a body that names none, read nothing from gh.
    for body in ({"bead": "p"}, {"bead": ["p-1"]}, {}, ["p-1"]):
        assert page("POST", f"/p/{signed}/pull", body, own_host(signed))[0] == 400
    assert gh.reads == [7, 7] and gh.calls == []



def test_a_merge_posted_by_a_boards_shell_runs_once_in_its_project(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    project = tmp_path / "proj"
    path = board_page(project)
    signed = open_page(path)
    hub, key = _the_board(), signed.partition(".")[0]
    # Whatever else the post holds is no part of the call.
    more = {**gh.confirm(hub, repo=key), "detail": "--admin", "base": "release"}
    status, content_type, body = page("POST", f"/p/{hub}/merge", more, own_host(hub))
    left = "The checkout was left alone: git could not name the project's primary checkout: not a git repository."
    assert (status, content_type, json.loads(body)) == (200, "application/json", {"done": True, "said": f"merged it. {left}"})
    assert gh.merges() == [(project, MERGE_CALL)]
    # Each call ran in the board's project: the merge call after its two checks, then the one question of
    # where the primary checkout is.
    assert [project_of for project_of, _ in gh.calls] == [project] * 4 and gh.calls[2][1] == MERGE_CALL
    assert gh.calls[3][1] == ["git", "worktree", "list", "--porcelain"]
    assert not threads.Thread(deliver.canonical(str(path))).requests
    # A check that fails is an answer too, and merges nothing more.
    confirmed = gh.confirm(hub, repo=key)
    gh.pull["isDraft"] = True
    status, _, body = page("POST", f"/p/{hub}/merge", confirmed, own_host(hub))
    assert (status, json.loads(body)) == (200, {"done": False, "said": "Nothing merged: pull request #7 is a draft."})
    # So is a number the task does not track; a body of the wrong shape is refused.
    status, _, body = page("POST", f"/p/{hub}/merge", {"bead": "p-1", "number": 8, "repo": key}, own_host(hub))
    assert status == 200 and "now tracks another pull request, #7" in json.loads(body)["said"]
    for body in ({"bead": "p-1"}, {"number": 7}, {"bead": "p-1", "number": "7"}, {"bead": "p", "number": 7}, [7], {}):
        assert page("POST", f"/p/{signed}/merge", body, own_host(signed))[0] == 400
    assert len(gh.merges()) == 1



def test_a_merge_from_the_shell_says_what_it_cleaned_up(servers, tmp_path, monkeypatch):
    project = tmp_path / "proj"
    worktree = project / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    gh = Gh(monkeypatch, run={"av_worktree": str(worktree), "av_branch": "task/p-1", "av_base": "main"})
    signed = open_page(board_page(project))
    hub, key = _the_board(), signed.partition(".")[0]

    status, _, body = page("POST", f"/p/{hub}/merge", gh.confirm(hub, repo=key), own_host(hub))

    answer = json.loads(body)
    assert status == 200 and answer["done"] and gh.merges() == [(project, MERGE_CALL)]
    said = answer["said"]
    assert said.startswith("merged it. No agent was running on it. ")
    assert f"The worktree at {worktree} was removed and its branch task/p-1 deleted." in said
    assert "The branch task/p-1 was deleted on origin." in said
    pushes = [argv for _, argv in gh.calls if argv[:2] == ["git", "push"]]
    assert pushes == [["git", "push", f"--force-with-lease=refs/heads/task/p-1:{HEAD}", "origin", "--delete", "refs/heads/task/p-1"]]



def test_a_merge_not_posted_by_the_pages_own_shell_merges_nothing(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    signed = open_page(board_page(tmp_path / "proj"))
    host = own_host(signed)
    name = host.partition(":")[0]
    not_from_the_shell = {
        "no Origin": {"Origin": None},
        "the origin of another page": {"Origin": f"http://other.localhost:{core.page_port()}"},
        "the origin of another site": {"Origin": "http://evil.example"},
        # Where the board's own frame is, and what a browser says of a post from it.
        "the origin of its frame": {"Origin": f"http://{name}:{core.content_port()}"},
        "a same-site post": {"Sec-Fetch-Site": "same-site"},
        "a cross-site post": {"Sec-Fetch-Site": "cross-site"},
        "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
        "plain text": {"Content-Type": "text/plain"},
        "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
        "no content type": {"Content-Type": None},
    }
    for what, header in not_from_the_shell.items():
        for route, body in (("merge", CONFIRM), ("pull", {"bead": "p-1"})):
            assert page("POST", f"/p/{signed}/{route}", body, host, header)[0] == 403, (what, route)
    # Under another host than the page's own, the shell's headers open nothing either.
    assert page("POST", f"/p/{signed}/merge", CONFIRM)[0] == 403
    # Nothing was read and nothing ran: the sender is checked first.
    assert gh.reads == [] and gh.calls == []
    hub, key = _the_board(), signed.partition(".")[0]
    assert page("POST", f"/p/{hub}/merge", gh.confirm(hub, repo=key), own_host(hub))[0] == 200 and len(gh.merges()) == 1



def test_a_merge_is_refused_on_a_page_that_is_not_a_board(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    report = tmp_path / "report.html"
    report.write_text("<html><body><p>Sales rose.</p></body></html>")
    named_alike = tmp_path / "site" / "board" / "index.html"
    beside = paths.page_path(tmp_path / "proj").with_name("spec-x.html")
    for other in (named_alike, beside):
        other.parent.mkdir(parents=True)
        other.write_text("<html><body><p>Not a board.</p></body></html>")
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    for subject in (report, named_alike, beside, doc):
        signed = open_page(subject)
        host = None if subject == doc else own_host(signed)
        # The page is there and takes what any page may: the refusals below are of the merge.
        assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"), host)[0] == 200
        for route, body in (("merge", CONFIRM), ("pull", {"bead": "p-1"})):
            assert (
                refused(page("POST", f"/p/{signed}/{route}", body, host))["said"]
                == "only a board page merges a pull request"
            ), (subject, route)
    assert gh.reads == [] and gh.calls == []



def test_merge_is_disabled_without_avs_runtime(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    signed = open_page(board_page(tmp_path / "proj"))
    hub, key = _the_board(), signed.partition(".")[0]
    confirmed = gh.confirm(hub, repo=key)

    def missing() -> None:
        raise ImportError("No module named 'cryptography'")

    # contract: av/avlib/passkey.py, _crypto() -> the cryptography parts a check uses; raises ImportError without it.
    monkeypatch.setattr(passkey, "_crypto", missing)
    reason = "Merge needs av's runtime: run dt up av-runtime."
    # The panel is told why, and offers no Confirm (shell.js); a merge posted anyway is refused with it.
    assert json.loads(page("POST", f"/p/{hub}/pull", {"bead": "p-1", "repo": key}, own_host(hub))[2])["passkey"]["ready"] == reason
    status, _, body = page("POST", f"/p/{hub}/merge", confirmed, own_host(hub))
    assert (status, json.loads(body)) == (200, {"done": False, "said": f"Nothing merged: {reason}"})
    assert gh.merges() == []
    # The board's own Merge action is disabled with it: collect puts passkey.available() in the data.
    action = views._action({"id": "p-1"}, {"merge": passkey.available()}, "in_review", "merge", "merge")
    assert action["disabled"] == reason



# Reply and View changes, posted by a board's shell: its tracker, worktrees and agents are in memory (act_support's
# Host), and each started task's subject is bound to its agent's session.


class TaskBoard:
    def __init__(self, servers, tmp_path, monkeypatch) -> None:
        from datetime import UTC, datetime

        from act_support import Host
        from fake_bd import FakeBd

        self.project = tmp_path / "proj"
        self.project.mkdir()
        self.bd = FakeBd(datetime(2026, 11, 16, 12, 0, tzinfo=UTC), root=self.project)
        self.host = Host(self.bd, self.project)
        self.host.install(monkeypatch)
        answer_reads(monkeypatch, self.bd.answer)
        answer_writes(monkeypatch, lambda where, argv: (self.bd.run(argv), self.bd.printed))
        monkeypatch.setattr(inputs, "fix", lambda where, argv: False)
        self.repo = open_page(board_page(self.project)).partition(".")[0]
        hub = paths.hub_path()
        hub.parent.mkdir(parents=True, exist_ok=True)
        hub.write_text("<html><body><p>The one board.</p></body></html>")
        self.signed = open_page(hub)
        self.at = own_host(self.signed)

    def started(self, title: str = "one task", harness: str = "codex") -> str:
        bead = self.bd.create(title)
        assert step(self.project, "start", bead, harness=harness).done
        return bead

    def filed(self, bead: str) -> list:
        return list(threads.Thread(paths.task_subject(self.project, bead)).requests.values())

    def post(self, route: str, body: dict, headers=None, host=None):
        return page("POST", f"/p/{self.signed}/{route}", {"repo": self.repo, **body}, host or self.at, headers)


@pytest.fixture()
def task_board(servers, tmp_path, monkeypatch) -> TaskBoard:
    return TaskBoard(servers, tmp_path, monkeypatch)


def test_a_stale_cancel_confirmation_does_not_repeat_board_side_effects(task_board):
    bead = task_board.started()
    host = task_board.host
    pull_url = "https://example.test/pull/7"
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": pull_url, "headRefName": f"task/{bead}"})
    worktree = task_board.project / ".worktrees" / bead

    for _ in range(2):
        status, _, body = task_board.post("cancel-plan", {"bead": bead})
        assert status == 200, body
        plan = json.loads(body)
        assert plan["pull"] == {"number": 7, "url": pull_url}
        assert plan["agent"] is True and plan["worktree"] == str(worktree)
    assert host.ran == [] and worktree.is_dir()
    assert task_board.bd.beads[bead]["status"] == "in_progress"

    cancel = {"verb": "cancel", "bead": bead}
    status, _, body = task_board.post("act", cancel)
    assert status == 200 and json.loads(body)["done"] is True, body

    status, _, body = task_board.post("act", cancel)
    assert status == 400 and "is Cancelled now" in json.loads(body)["said"]
    assert host.ran == [["gh", "pr", "close", "7"]]
    assert host.agents == {} and not worktree.exists()
    assert task_board.bd.beads[bead]["close_reason"] == state.CANCEL_REASON



def test_a_reply_not_posted_by_the_pages_own_shell_files_nothing(task_board):
    bead = task_board.started()
    sent = list(task_board.host.agent(bead)["texts"])
    name = task_board.at.partition(":")[0]
    not_from_the_shell = {
        "no Origin": {"Origin": None},
        "the origin of another page": {"Origin": f"http://other.localhost:{core.page_port()}"},
        # Where the board's own frame is: a script of the page cannot type or send a reply.
        "the origin of its frame": {"Origin": f"http://{name}:{core.content_port()}"},
        "a same-site post": {"Sec-Fetch-Site": "same-site"},
        "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
        "plain text": {"Content-Type": "text/plain"},
        "no content type": {"Content-Type": None},
    }
    reply = {"bead": bead, "text": "Delete the build folder."}
    for what, header in not_from_the_shell.items():
        for route, body in (("reply", reply), ("diff", {"bead": bead})):
            assert task_board.post(route, body, header)[0] == 403, (what, route)
    assert page("POST", f"/p/{task_board.signed}/reply", reply)[0] == 403
    assert task_board.filed(bead) == [] and task_board.host.agent(bead)["texts"] == sent
    # The panel's own post files it, once.
    status, _, body = task_board.post("reply", reply)
    assert status == 200 and json.loads(body)["agentConnected"] is True
    assert [r.text for r in task_board.filed(bead)] == ["Delete the build folder."]



def test_a_reply_over_the_cap_is_refused(task_board):
    bead = task_board.started()
    sent = list(task_board.host.agent(bead)["texts"])

    status, _, reason = task_board.post("reply", {"bead": bead, "text": "x" * (kinds.TEXT_CAP + 1)})

    assert status == 400 and json.loads(reason)["said"] == f"a request's text holds at most {kinds.TEXT_CAP} characters"
    assert task_board.filed(bead) == [] and task_board.host.agent(bead)["texts"] == sent
    # A text of the cap exactly is filed.
    assert task_board.post("reply", {"bead": bead, "text": "x" * kinds.TEXT_CAP})[0] == 200
    assert len(task_board.filed(bead)) == 1



def test_a_create_not_posted_by_the_pages_own_shell_creates_nothing(task_board):
    name = task_board.at.partition(":")[0]
    not_from_the_shell = {
        "no Origin": {"Origin": None},
        "the origin of another page": {"Origin": f"http://other.localhost:{core.page_port()}"},
        # Where the board's own frame is: a script of the page cannot type or press Create.
        "the origin of its frame": {"Origin": f"http://{name}:{core.content_port()}"},
        "a same-site post": {"Sec-Fetch-Site": "same-site"},
        "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
        "plain text": {"Content-Type": "text/plain"},
        "no content type": {"Content-Type": None},
    }
    create = {"title": "Rename the parser", "details": "Call it parse_tree.", "harness": ""}
    for what, header in not_from_the_shell.items():
        for route, body in (("create", create), ("create-plan", {})):
            assert task_board.post(route, body, header)[0] == 403, (what, route)
    assert page("POST", f"/p/{task_board.signed}/create", create)[0] == 403
    assert task_board.bd.beads == {}
    # The panel's own post creates it, once.
    status, _, body = task_board.post("create", create)
    [bead] = task_board.bd.beads.values()
    assert status == 200 and json.loads(body)["bead"] == bead["id"]
    assert (bead["title"], bead["description"], bead["status"]) == ("Rename the parser", "Call it parse_tree.", "open")



def test_the_create_post_carries_the_parent(task_board):
    epic = task_board.bd.create("the epic", "epic")
    create = {"title": "Rename the parser", "parent": epic}
    # From outside the page's shell it is refused, and nothing is created.
    assert page("POST", f"/p/{task_board.signed}/create", create)[0] == 403
    assert list(task_board.bd.beads) == [epic]

    status, _, body = task_board.post("create", create)

    bead = json.loads(body)["bead"]
    assert status == 200 and bead.startswith(f"{epic}.")
    assert {"issue_id": bead, "depends_on_id": epic, "type": "parent-child"} in task_board.bd.beads[bead]["dependencies"]



DIFF = """diff --git a/parser.py b/parser.py
index 1111111..2222222 100644
--- a/parser.py
+++ b/parser.py
@@ -1,2 +1,2 @@
 def parse():
-    return 'old parser'
+    return 'committed parser'
"""


def test_a_comment_on_a_tasks_diff_reaches_its_agent(task_board, monkeypatch):
    # git answers as for a worktree with one change (act_messages_test reads a real repository's diff).
    def git(cwd, argv, timeout):
        assert argv[0] == "git", argv
        return (0, "abc1234\n") if "merge-base" in argv else (0, DIFF)

    monkeypatch.setattr(press, "call", git)
    # Devin takes requests at its turn boundaries in a terminal; held by this server over ACP it takes a
    # comment as a prompt, as Codex does.
    for harness in ("codex", "devin"):
        bead = task_board.started(f"a {harness} task", harness)
        status, _, body = task_board.post("diff", {"bead": bead})
        answer = json.loads(body)
        assert status == 200 and answer["done"], answer
        signed = answer["url"].split("/p/", 1)[1].rstrip("/")

        status, _, body = page("POST", f"/p/{signed}/request", comment("Name it parse_tree", selection="committed parser"),
                               own_host(signed))

        assert status == 200 and json.loads(body)["agentConnected"] is True, harness
        assert "comment: Name it parse_tree" in task_board.host.agent(bead)["texts"][-1], harness
        diff_page = paths.task_subject(task_board.project, bead).removesuffix(".md") + "-diff.html"
        [request] = threads.Thread(diff_page).requests.values()
        assert request.delivered, harness
        # The task's own thread and the board's are not where it went.
        assert task_board.filed(bead) == []

