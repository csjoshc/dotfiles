"""`av board` and `av board --all`: both open the one board's page — filtered to the repo's key or
whole — instead of the per-repo board page or the HTML hub. Pure, against the `surfaces` fixture in
conftest.py: what the command bound, started and sent to the browser is the contract."""

import json
from pathlib import Path

import pytest
from avlib import registry
from cli_support import PAGE_URL
from fake_bd import answer_reads

import av

pytestmark = pytest.mark.pure


TASKS = [
    {"id": "t-1", "title": "One task", "status": "open", "issue_type": "task",
     "created_at": "2026-11-01T00:00:00Z", "updated_at": "2026-11-01T00:00:00Z"},
    {"id": "t-2", "title": "Another task", "status": "open", "issue_type": "task", "description": "details",
     "created_at": "2026-11-02T00:00:00Z", "updated_at": "2026-11-02T00:00:00Z"},
]


def _tasks(surfaces, monkeypatch, issues=TASKS):
    """The CLI over a tracker that answers `issues` (TASKS by default), in this checkout."""
    cli, _record, tmp = surfaces
    monkeypatch.setattr(av, "git_top", lambda: str(tmp))
    exported = "\n".join(json.dumps(issue) for issue in issues)
    answer_reads(monkeypatch, lambda project, *args: exported if args[0] == "export" else "[]")
    return cli


def test_av_task_list_json_shape(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch)

    cli("task", "list", "--json")

    seen = json.loads(capsys.readouterr().out)
    assert seen["ok"] is True
    assert [task["id"] for task in seen["tasks"]] == ["t-1", "t-2"]
    assert seen["filters"] == {"state": "", "epic": "", "search": ""}
    # The shape is the board's own: a task carries the state, column and label it renders with.
    assert set(seen["tasks"][0]) >= {"id", "title", "state", "column", "label", "epic", "harness", "actions"}


EPIC_TASKS = [
    {"id": "dot-5", "title": "Persist State", "status": "open", "issue_type": "epic",
     "created_at": "2026-11-01T00:00:00Z", "updated_at": "2026-11-01T00:00:00Z"},
    {"id": "dot-6", "title": "Child task", "status": "open", "issue_type": "task",
     "dependencies": [{"issue_id": "dot-6", "depends_on_id": "dot-5", "type": "parent-child"}],
     "created_at": "2026-11-02T00:00:00Z", "updated_at": "2026-11-02T00:00:00Z"},
    {"id": "dot-7", "title": "Other task", "status": "open", "issue_type": "task",
     "created_at": "2026-11-03T00:00:00Z", "updated_at": "2026-11-03T00:00:00Z"},
]


def test_av_task_list_epic_by_id_or_title_returns_the_epic_and_its_children(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch, EPIC_TASKS)

    cli("task", "list", "--epic", "dot-5", "--json")
    assert [task["id"] for task in json.loads(capsys.readouterr().out)["tasks"]] == ["dot-5", "dot-6"]

    cli("task", "list", "--epic", "Persist State", "--json")
    assert [task["id"] for task in json.loads(capsys.readouterr().out)["tasks"]] == ["dot-5", "dot-6"]


def test_av_task_list_filters_narrow_the_board(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch)

    cli("task", "list", "--search", "another", "--json")
    assert [task["id"] for task in json.loads(capsys.readouterr().out)["tasks"]] == ["t-2"]

    cli("task", "list", "--state", "done", "--json")
    assert json.loads(capsys.readouterr().out)["tasks"] == []


def test_av_task_show_json_shape(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch)
    cli("task", "list", "--json")
    listed = next(task for task in json.loads(capsys.readouterr().out)["tasks"] if task["id"] == "t-2")

    cli("task", "show", "t-2", "--json")

    assert json.loads(capsys.readouterr().out) == {"ok": True, "task": listed}


def test_av_task_records_carry_the_board_repo_key(surfaces, monkeypatch, capsys):
    """A task's repo and uid are the board's key for the repo, as board.json names it, so the CLI's
    record is the board's; an unregistered repo has no page id and goes by its directory name."""
    cli = _tasks(surfaces, monkeypatch)
    _cli, _record, tmp = surfaces

    cli("task", "list", "--json")
    task = json.loads(capsys.readouterr().out)["tasks"][0]
    assert task["repo"] == tmp.name and task["uid"] == f"{tmp.name}/t-1"

    monkeypatch.setattr(av.board, "registered", lambda: {tmp.resolve(): "board-key"})
    cli("task", "list", "--json")
    task = json.loads(capsys.readouterr().out)["tasks"][0]
    assert task["repo"] == "board-key" and task["uid"] == "board-key/t-1"


def test_av_task_show_a_missing_task_is_refused(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch)

    with pytest.raises(SystemExit) as stopped:
        cli("task", "show", "t-9", "--json")

    assert stopped.value.code == 4
    answer = json.loads(capsys.readouterr().out)
    assert answer["ok"] is False and answer["kind"] == "missing" and "t-9" in answer["said"]


def test_av_task_list_a_non_object_export_line_is_a_failure_object(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch, ["not an object"])

    with pytest.raises(SystemExit) as stopped:
        cli("task", "list", "--json")

    assert stopped.value.code == 1
    shown = capsys.readouterr().out
    answer = json.loads(shown)
    assert answer["ok"] is False and answer["kind"] == "failure" and shown.count("\n") == 1


def test_av_task_list_a_snapshot_failure_is_a_failure_object(surfaces, monkeypatch, capsys):
    cli = _tasks(surfaces, monkeypatch)

    def broken(_repos):
        raise KeyError("id")

    monkeypatch.setattr(av.views, "snapshot", broken)
    with pytest.raises(SystemExit) as stopped:
        cli("task", "list", "--json")

    assert stopped.value.code == 1
    shown = capsys.readouterr().out
    answer = json.loads(shown)
    assert answer["ok"] is False and answer["kind"] == "failure" and shown.count("\n") == 1


def test_av_task_repo_after_the_action(surfaces, monkeypatch, capsys):
    """`--repo` after `list`/`show`, as `--json` already works both sides of the action. git_top
    answers nothing here, so only the flag can name the project."""
    cli = _tasks(surfaces, monkeypatch)
    _cli, _record, tmp = surfaces
    monkeypatch.setattr(av, "git_top", lambda: None)

    cli("task", "list", "--repo", str(tmp), "--json")
    assert [task["id"] for task in json.loads(capsys.readouterr().out)["tasks"]] == ["t-1", "t-2"]

    cli("task", "show", "t-1", "--repo", str(tmp), "--json")
    assert json.loads(capsys.readouterr().out)["task"]["id"] == "t-1"

    cli("task", "--repo", str(tmp), "list", "--json")
    assert [task["id"] for task in json.loads(capsys.readouterr().out)["tasks"]] == ["t-1", "t-2"]


def test_tb_json_contract_unchanged(surfaces, monkeypatch, capsys):
    """The tb one-object stdout contract after the task command joins the parser."""
    cli, _record, tmp = surfaces
    answer = {"ok": True, "tasks": [{"id": "t-1", "state": "stopped"}]}
    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "git_top", lambda: str(tmp))
    monkeypatch.setattr(av, "api_get", lambda path: answer)

    cli("tb", "--json")

    shown = capsys.readouterr().out
    assert json.loads(shown) == answer and shown.count("\n") == 1


def test_av_board_opens_the_one_board_filtered_to_the_repo(surfaces, monkeypatch, capsys):
    """The repo's page row is written and bound as today — the row board.registered() and the one
    board's board.json list it by — and the URL opened is the one board's own address, `#repo=` that
    row's page id. stdout stays the URL alone; both files are named on stderr for `av message respond`."""
    cli, record, tmp = surfaces
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(av, "git_top", lambda: str(tmp))
    answers = {"export": json.dumps({"id": "p-1", "title": "One task", "status": "open"}), "ready": "[]"}
    answer_reads(monkeypatch, lambda project, *args: answers[args[0]])
    monkeypatch.setattr(av.board, "ensure_watcher", lambda top: record["started"].append("watcher"))

    def show(path, agent):
        """The surfaces show stub, with the page row `deliver.show` would write for `path`."""
        record["bound"].append(str(path))
        page_id = f"id-{len(record['bound'])}"
        registry.save_page(page_id, str(Path(path).resolve()))
        return {"url": PAGE_URL, "id": f"{page_id}.signed", "agent": agent}

    monkeypatch.setattr(av, "show", show)
    cli("board")
    assert record == {
        # The watcher and the server start as today; the board page then the one board's subject
        # (the hub's file) are bound; the browser is opened at the one board, filtered to the repo.
        "started": ["watcher", "server"],
        "bound": [str(av.board.page_path(tmp)), str(av.board.hub_path())],
        "browser": [PAGE_URL + "#repo=id-1"],
    }
    shown = capsys.readouterr()
    assert shown.out == PAGE_URL + "#repo=id-1\n"
    assert f"av: board page {av.board.page_path(tmp)}\n" in shown.err
    assert f"av: hub page {av.board.hub_path()}\n" in shown.err
    # The row the API wrote is the record that av knows the repo: what board.json lists it by.
    assert av.board.registered() == {tmp.resolve(): "id-1"}


@pytest.mark.slow
def test_av_board_all_opens_the_one_board(surfaces, monkeypatch, capsys):
    # red-first: exempt; the surfaces stub hands one URL to any subject, and `--all` bound and opened
    # the hub's file before too — what the address serves is board_one_test's to pin.
    """`av board --all` writes the hub's file over the repos av knows — the same subject, the same
    page address `av board` opens — and opens the one board whole: the URL carries no fragment."""
    cli, record, tmp = surfaces
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    exported = json.dumps({"id": "p-1", "title": "One task", "status": "open"}) + "\n"
    answer_reads(monkeypatch, lambda project, *args: exported if args == ("export",) else None)
    for name in ("alpha", "beta"):
        board_file = av.board.page_path(tmp / name)
        board_file.parent.mkdir(parents=True)
        board_file.write_text("<p>board</p>")
        registry.save_page(f"{name}-id", str(board_file))
    cli("board", "--all")
    assert record["started"] == ["server"]
    assert record["bound"] == [str(av.board.hub_path())]
    assert record["browser"] == [PAGE_URL]
    shown = capsys.readouterr()
    assert shown.out == PAGE_URL + "\n"
    assert f"av: hub page {av.board.hub_path()}\n" in shown.err


@pytest.mark.slow
def test_av_board_all_without_a_repo_says_so(surfaces, monkeypatch, capsys):
    # red-first: exempt preservation; the refusal and its message are unchanged.
    """With no repo registered, `av board --all` exits non-zero with the message it has always had,
    and nothing is started or opened."""
    cli, record, _ = surfaces
    monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
    with pytest.raises(SystemExit) as stopped:
        cli("board", "--all")
    assert stopped.value.code == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == "av: no board is registered with av; run av board in a repo first\n"
    assert record == {"started": [], "bound": [], "browser": []}
