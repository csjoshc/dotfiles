"""One task's whole way through the real seams, in a real Chrome driven by agent-browser: written
through the task service into a real temp `bd` repo, drawn Ready on the board, listed and taken by
`av tb`, swept by a board refresh, then read again after the server's listeners stop and start on
the same state directory. Unlike the owner-gate journey, nothing here stands in for bd or git: the
tracker is the installed `bd` in a scratch git repo with a bare origin, and the writes are
`avlib.tasks` and the real `av tb` command run as a subprocess against the test's server. The board and page fixtures come from this directory's
and `tests/av`'s conftest (temp AV_STATE, held ports, the reused browser); missing agent-browser,
`bd` or the runtime's packages skip the file.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import board_seed
import pytest
from avlib import pulls, registry, tasks, views
from avlib.board import inputs, joined, live, paths
from avlib.routes import board_stream
from board_ui_support import js as _js
from browser_support import wait_for
from opened import open_page
from server_support import own_host

TITLE = "Write the release notes by hand"
SESSION = "sess-cumulative-journey"
KEY = "journey"
AV = Path(__file__).resolve().parents[3] / "av" / "av.py"


def _run(env: dict, cwd: Path, *argv: str) -> subprocess.CompletedProcess:
    done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, f"{' '.join(argv[:3])} failed: {done.stderr or done.stdout}"
    return done


def _tb(env: dict, project: Path, *args: str) -> dict:
    """`av tb` as a process against this test's server, in the temp repo: its JSON answer."""
    done = subprocess.run(
        [sys.executable, str(AV), "tb", *args], cwd=project, env=env, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, f"av tb {' '.join(args)} failed: {done.stderr or done.stdout}"
    return json.loads(done.stdout)


def _exported(project: Path) -> dict[str, dict]:
    """What the real tracker exports now, by bead id, read straight from `bd` - not through av."""
    done = subprocess.run(["bd", "export"], cwd=project, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr or done.stdout
    return {
        row["id"]: row
        for row in (json.loads(line) for line in done.stdout.splitlines() if line.strip())
        if row.get("_type", "issue") == "issue"
    }


def _view(bead: str) -> dict:
    """The task's view as the board's API answers it now."""
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _stored(page, uid: str) -> dict | None:
    """The task's state, label and column as the page's store holds them, or None while undrawn."""
    return _js(
        page,
        f"(() => {{ const t = window.__board.getState().tasks.find((t) => t.uid === {json.dumps(uid)});"
        " return t ? { state: t.state, label: t.label, column: t.column } : null; })()",
    )


def _label_is(page, uid: str, label: str) -> bool:
    shown = _stored(page, uid)
    return shown is not None and shown["label"] == label


@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
@pytest.mark.slow
def test_cumulative_journey_write_take_sweep_restart(page, listeners, web_dist, tmp_path, monkeypatch, subtests):
    # red-first: exempt test-only: this pins existing real-bd behavior and changes no code under test.
    for name in list(os.environ):
        if name.startswith(("BEADS_", "BD_", "DOLT_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    assert Path(os.environ["AV_STATE"]).is_relative_to(tmp_path), "AV_STATE must stay in the temp root"

    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "av journey",
        "GIT_AUTHOR_EMAIL": "av-journey@example.com",
        "GIT_COMMITTER_NAME": "av journey",
        "GIT_COMMITTER_EMAIL": "av-journey@example.com",
    }
    # The session `av tb take` binds, as a Codex session exports it to the commands it spawns; a
    # Claude or opencode id inherited from the caller would bind that session instead.
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    env.pop("OPENCODE_SESSION_ID", None)
    env["CODEX_THREAD_ID"] = SESSION
    project, origin = tmp_path / "project", tmp_path / "origin.git"
    project.mkdir()
    (project / "README.md").write_text("A scratch project for the cumulative journey.\n")
    _run(env, project, "git", "init", "-q", "-b", "main", ".")
    _run(env, project, "git", "add", "README.md")
    _run(env, project, "git", "commit", "-q", "-m", "start")
    _run(env, tmp_path, "git", "clone", "-q", "--bare", str(project), str(origin))
    _run(env, project, "git", "remote", "add", "origin", str(origin))
    _run(env, project, "git", "fetch", "-q", "origin")
    _run(env, project, "bd", "init", "--skip-agents", "--skip-hooks", "--prefix", KEY)
    # A fresh empty pulls cache beside the board page: once the take gives the task a run, collect
    # asks after its pulls, and the cache answers "none" with no `gh` call into the developer home.
    cache = paths.page_path(project).with_name(pulls.CACHE)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("[]")

    start, stop = listeners
    board_seed.drop_kept_boards()
    start()
    live.refresh(project)
    registry.save_page(KEY, str(paths.page_path(project)))
    hub = paths.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html><body><p>The one board.</p></body></html>")
    signed = open_page(hub)
    url = f"http://{own_host(signed)}/p/{signed}/#group=none&test=1"

    def open_board() -> None:
        page("set", "viewport", "1600", "900")
        page("open", url)

    def refresh_and_tell() -> None:
        """One board refresh (the sweep's fixes first, then the snapshot) told to any open page."""
        live.refresh(project)
        board_stream.watched(project)

    with subtests.test("written through the task service and drawn Ready"):
        made = tasks.create(project, TITLE, "As a maintainer, I want the notes written by hand.")
        assert made["ok"], made
        bead = made["bead"]
        assert _exported(project)[bead]["status"] == "open"
        refresh_and_tell()
        view = _view(bead)
        assert view["repo"] == KEY and view["title"] == TITLE
        uid, short = view["uid"], view["short"]
        open_board()
        shown = wait_for(lambda: _stored(page, uid), "the new task in the page store")
        assert (shown["state"], shown["label"], shown["column"]) == ("ready", "Ready", "todo")
        card = wait_for(
            lambda: _js(page, f"document.getElementById({json.dumps('card-' + short)})?.textContent ?? ''"),
            "the new task's card",
        )
        assert TITLE in card

    with subtests.test("listed and taken by av tb"):
        listed = _tb(env, project, "--json")
        assert listed["ok"], listed
        [row] = [r for r in listed["tasks"] if r["id"] == bead]
        assert (row["title"], row["state"], row["take"]) == (TITLE, "ready", "")
        taken = _tb(env, project, "--json", "take", bead)
        assert taken["ok"], taken
        worktree, branch = Path(taken["worktree"]), taken["branch"]
        assert branch == f"task/{bead}" and worktree.is_dir()
        record = _exported(project)[bead]
        meta = record.get("metadata") or {}
        assert record["status"] == "in_progress"
        assert (meta.get("av_branch"), meta.get("av_worktree"), meta.get("av_session")) == (
            branch,
            str(worktree),
            SESSION,
        )
        assert meta.get("av_terminal") == "taken"
        refresh_and_tell()
        wait_for(lambda: _label_is(page, uid, "Handed to a terminal"), "the board to show the take")
        shown = _stored(page, uid)
        assert shown is not None
        assert (shown["state"], shown["column"]) == ("stopped", "working")  # handed: still Working, in a terminal

    with subtests.test("swept by a board refresh and still intact"):
        # The sweep itself changes nothing here, so make a page-visible change for it to publish:
        # a title edited outside the page reaches the card only through refresh_and_tell's publish,
        # where the label the take leg established would pass on the stale store without it.
        edited = TITLE + " (edited)"
        assert tasks.edit(project, bead, title=edited)["ok"]
        refresh_and_tell()
        got = inputs.collect(project)
        assert got is not None
        assert [f for f in got[1]["findings"] if f.get("bead") == bead] == []
        card_text = f"document.getElementById({json.dumps('card-' + short)})?.textContent ?? ''"
        wait_for(lambda: edited in _js(page, card_text), "the board to show the sweep's publish")
        assert tasks.edit(project, bead, title=TITLE)["ok"]
        refresh_and_tell()
        wait_for(lambda: _label_is(page, uid, "Handed to a terminal"), "the board to show the task after the sweep")
        wait_for(lambda: edited not in _js(page, card_text), "the board to show the restored title")
        assert _exported(project)[bead]["status"] == "in_progress"

    with subtests.test("the server restarts and the task and its state are intact"):
        stop()
        board_seed.drop_kept_boards()
        start()
        refresh_and_tell()
        open_board()
        wait_for(lambda: _label_is(page, uid, "Handed to a terminal"), "the task after the restart")
        card = wait_for(
            lambda: _js(page, f"document.getElementById({json.dumps('card-' + short)})?.textContent ?? ''"),
            "the task's card after the restart",
        )
        assert TITLE in card
        listed = _tb(env, project, "--json")
        assert listed["ok"], listed
        [row] = [r for r in listed["tasks"] if r["id"] == bead]
        assert (row["label"], row["worktree"], row["branch"]) == ("Handed to a terminal", str(worktree), branch)
        record = _exported(project)[bead]
        assert record["status"] == "in_progress"
        assert (record.get("metadata") or {}).get("av_session") == SESSION
