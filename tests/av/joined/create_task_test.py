import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_create_task_in_chosen_repo(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []

    def create(project, title, details, harness):
        calls.append((project, title, details))
        return {"done": True, "said": "Created task", "bead": "new"}

    monkeypatch.setattr(act, "create", create)
    monkeypatch.setattr(act, "create_plan", lambda: {"harnesses": [{"name": "codex", "available": ""}],
                                                   "default": "codex", "caps": {"title": 200, "details": 4000}})
    page("open", url + "/joined/")
    page("select", "select", "--by", "label", "south")
    page("wait", "select[name=harness]")
    page("fill", "input[name=title]", "New task")
    page("fill", "textarea[name=details]", "Details")
    page("find", "role", "button", "click", "--name", "Create task")
    page("wait", "--text", "Created task")
    assert calls == [(list(data)[1], "New task", "Details")]
