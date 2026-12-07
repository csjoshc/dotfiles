"""The activity feed distinguishes a task's agent from its reviewer."""

from avlib.routes import board_stream
from board_ui_support import js as _js
from board_ui_support import open_activity_drawer as _open
from board_ui_support import repo_of as _repo
from board_ui_support import task_view as _view
from browser_support import wait_for


def test_reviewer_activity_names_its_author_in_the_drawer(board_at, seeded):
    view = _view(seeded, "in_review")
    page, root = _open(board_at, view)
    project = str(_repo(seeded, view).project)
    entry = {"kind": "said", "text": "Checked the change", "at": "2026-11-16T12:00:00Z"}
    wait_for(lambda: _js(page, "window.__board.getState().detail !== null"), "the drawer activity to load")
    board_stream.activity(project, view["id"], {**entry, "id": "author-line"})
    board_stream.activity(project, view["id"] + ":review", {**entry, "id": "review-line"})
    labels = f"""[...document.querySelectorAll("#{root}-activity .feed-line")]
      .filter(line => line.querySelector(".feed-text")?.textContent === {entry['text']!r})
      .map(line => line.querySelector(".feed-who").textContent).sort()"""
    wait_for(lambda: _js(page, labels) == ["Reviewer", "agent"], "the agent and reviewer labels")
