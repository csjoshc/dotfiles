"""The board's task drawer in a real Chrome, over in-memory tracker, worktrees, agents and pulls. Every
test names with `# browser reason:` the one assertion a component or route test cannot make."""

import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import passkey, registry
from avlib.board import inputs, live, paths
from browser_support import (
    make_fixtures,
    wait_for,
)
from fake_bd import answer_reads, answer_writes
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.fixture()
def tasks(listeners, web_dist, tmp_path, monkeypatch):
    """A project whose tracker, worktrees, agents and pulls are in memory, among the one board's repos, and
    an av server in this process that reads them: (the tracker, the host, a function that opens the one
    board in `page` with a task's drawer open and answers that task's view)."""
    import board_seed
    from act_support import Host
    from avlib import act, views
    from avlib.act import landing
    from avlib.board import joined
    from avlib.routes import board_stream
    from fake_bd import FakeBd
    from opened import open_page
    from server_support import own_host

    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    # The look listener `serve` appends: these listeners never call it, and a press's refresh would reach no page.
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])

    # The shared managed merge runs test-impact evidence these seeds have none of (board_seed._managed_merge);
    # its one gh call is what the test asserts around.
    def merge(
        where: Path, pr: str, base: str | None = None, head: str | None = None, repo: str | None = None
    ) -> SimpleNamespace:
        code, said = host.run(where, ["gh", "pr", "merge", pr, "--merge", "--match-head-commit", head or ""], 60)
        return SimpleNamespace(merged=code == 0, said=said.strip())

    monkeypatch.setattr(landing.managed_merge, "merge", merge)
    project = tmp_path / "proj"
    project.mkdir()
    tracker = FakeBd(datetime(2026, 11, 16, 12, 0, tzinfo=UTC), root=project)
    host = Host(tracker, project)
    host.install(monkeypatch)
    answer_reads(monkeypatch, tracker.answer)
    answer_writes(monkeypatch, lambda where, argv: (tracker.run(argv), tracker.printed))
    monkeypatch.setattr(inputs, "fix", lambda where, argv: tracker.run(argv) == 0)
    board_seed.drop_kept_boards()
    start, _ = listeners
    start()

    def opened(page, bead: str) -> dict:
        live.refresh(project)
        registry.save_page("proj", str(paths.page_path(project)))
        hub = paths.hub_path()
        hub.parent.mkdir(parents=True, exist_ok=True)
        hub.write_text("<html><body><p>The one board.</p></body></html>")
        signed = open_page(hub)
        view = next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)
        page.goto(f"http://{own_host(signed)}/p/{signed}/#group=none&test=1&task={view['uid']}")
        expect(page.locator(f"#drawer-{view['short']}-actions")).to_be_visible()
        return view

    def refreshed() -> None:
        live.refresh(project)
        board_stream.watched(project)

    yield SimpleNamespace(tracker=tracker, host=host, opened=opened, refreshed=refreshed)
    board_seed.drop_kept_boards()


# How long a dialog's Confirm takes no press after it shows, with a margin (board_ui_confirm_test.py).
GUARD = 0.8


def state_of(page, uid: str):
    """The state the board page's store holds for the task `uid`."""
    return page.evaluate(
        "(uid) => window.__board.getState().tasks.find((each) => each.uid === uid)?.state ?? null", uid
    )


@pytest.mark.parametrize("dirty", [False, True], ids=["clean-worktree", "dirty-worktree"])
def test_task_started_from_board_can_be_handed_off_and_merged(page, tasks, monkeypatch, dirty):
    # browser reason: a live card starts an agent, the drawer turns from the stream, and the merge dialogs open as real tabs
    from act_support import HEAD, publish_pull

    tracker, host = tasks.tracker, tasks.host
    bead = tracker.create("Ship the parser")
    # A Start runs only for an owner with a passkey: register the fixtures' test key first.
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    page.context.credentials.install()
    page.set_viewport_size({"width": 1800, "height": 1000})
    view = tasks.opened(page, bead)
    drawer, uid = f"#drawer-{view['short']}", view["uid"]
    page.locator(f"{drawer}-action-start").click()
    wait_for(lambda: state_of(page, uid) not in (None, "ready"), "the task to leave Ready")
    assert len(host.agents) == 1
    worktree = tracker.root / ".worktrees" / bead
    session = host.agent(bead)["session"]
    # Handed off: the attach command is copied, and the board's agent lets the conversation go.
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=page.evaluate("location.origin"))
    page.locator(f"{drawer}-action-terminal").click()
    expect(page.locator(f"{drawer}-actions")).to_contain_text("Copied")
    assert session in page.evaluate("navigator.clipboard.readText()")
    wait_for(lambda: host.agents == {}, "the board's agent to let the conversation go")
    assert worktree.is_dir()
    publish_pull(host, bead, monkeypatch)
    if dirty:
        host.dirty[str(worktree)] = ["parser.py"]
    tasks.refreshed()
    wait_for(lambda: state_of(page, uid) == "in_review", "the task to show its pull request")
    # The Start above needed a passkey; the merge here covers the first one being registered, so
    # remove it as an owner would, and let the dialog register the browser's own.
    passkey.remove()
    page.locator(f"{drawer}-action-merge").click()
    expect(page.locator("#confirm-merge-said")).to_contain_text("none is registered")
    expect(page.locator("#confirm-merge-register")).to_be_visible()
    time.sleep(GUARD)
    with page.context.expect_page() as registration:
        page.locator("#confirm-merge-register").click()
    expect(registration.value.get_by_role("heading")).to_contain_text("Register a passkey for av")
    expect(page.locator("#confirm-merge-said")).to_have_text("Passkey registered.")
    assert host.ran == []
    registration.value.close()
    expect(page.locator("#confirm-merge-go")).to_be_visible()
    time.sleep(GUARD)
    with page.context.expect_page() as confirmation:
        page.locator("#confirm-merge-go").click()
    expect(confirmation.value.get_by_role("heading")).to_have_text(f"Merge pull request #7 of o/r at {HEAD[:7]}")
    expect(page.locator("#confirm-merge-said")).to_contain_text("Merged pull request #7")
    assert [argv for argv in host.ran if argv[:2] == ["gh", "pr"]] == [
        ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", HEAD]
    ]
    assert tracker.beads[bead]["status"] == "closed"
    if dirty:
        expect(page.locator("#confirm-merge-said")).to_contain_text("parser.py")
    assert worktree.exists() == dirty
    wait_for(lambda: state_of(page, uid) == "done", "the task to show Done")
