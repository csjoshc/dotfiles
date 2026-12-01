"""The activity feed distinguishes a task's agent from its reviewer."""

import pytest
from avlib.routes import board_events
from board_ui_activity_test import _js, _open, _view
from board_ui_drawer_test import _repo
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def test_reviewer_activity_names_its_author_in_the_drawer(board_at, seeded):
    view = _view(seeded, "in_review")
    page, root = _open(board_at, view)
    project = str(_repo(seeded, view).project)
    entry = {"kind": "said", "text": "Checked the change", "at": "2026-11-16T12:00:00Z"}
    wait_for(lambda: _js(page, "window.__board.getState().detail !== null"), "the drawer activity to load")
    board_events.activity(project, view["id"], {**entry, "id": "author-line"})
    board_events.activity(project, view["id"] + ":review", {**entry, "id": "review-line"})
    labels = f"""[...document.querySelectorAll("#{root}-activity .feed-line")]
      .filter(line => line.querySelector(".feed-text")?.textContent === {entry['text']!r})
      .map(line => line.querySelector(".feed-who").textContent).sort()"""
    wait_for(lambda: _js(page, labels) == ["Reviewer", "agent"], "the agent and reviewer labels")
