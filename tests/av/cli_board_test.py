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


# def test_av_board_all_opens_the_one_board(surfaces, monkeypatch, capsys):
#     # red-first: exempt; the surfaces stub hands one URL to any subject, and `--all` bound and opened
#     # the hub's file before too — what the address serves is board_one_test's to pin.
#     """`av board --all` writes the hub's file over the repos av knows — the same subject, the same
#     page address `av board` opens — and opens the one board whole: the URL carries no fragment."""
#     cli, record, tmp = surfaces
#     monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
#     exported = json.dumps({"id": "p-1", "title": "One task", "status": "open"}) + "\n"
#     answer_reads(monkeypatch, lambda project, *args: exported if args == ("export",) else None)
#     for name in ("alpha", "beta"):
#         board_file = av.board.page_path(tmp / name)
#         board_file.parent.mkdir(parents=True)
#         board_file.write_text("<p>board</p>")
#         registry.save_page(f"{name}-id", str(board_file))
#     cli("board", "--all")
#     assert record["started"] == ["server"]
#     assert record["bound"] == [str(av.board.hub_path())]
#     assert record["browser"] == [PAGE_URL]
#     shown = capsys.readouterr()
#     assert shown.out == PAGE_URL + "\n"
#     assert f"av: hub page {av.board.hub_path()}\n" in shown.err


# def test_av_board_all_without_a_repo_says_so(surfaces, monkeypatch, capsys):
#     # red-first: exempt preservation; the refusal and its message are unchanged.
#     """With no repo registered, `av board --all` exits non-zero with the message it has always had,
#     and nothing is started or opened."""
#     cli, record, _ = surfaces
#     monkeypatch.setattr(av.shutil, "which", lambda name: f"/bin/{name}")
#     with pytest.raises(SystemExit) as stopped:
#         cli("board", "--all")
#     assert stopped.value.code == 1
#     shown = capsys.readouterr()
#     assert shown.out == ""
#     assert shown.err == "av: no board is registered with av; run av board in a repo first\n"
#     assert record == {"started": [], "bound": [], "browser": []}
