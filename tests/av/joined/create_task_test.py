import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_create_task_in_chosen_repo(joined_page, monkeypatch):
    # red-first: exempt the fix is to this test's own select call; the code it tests is unchanged
    page, url, data = joined_page
    calls = []

    def create(project, title, details, harness):
        calls.append((project, title, details))
        return {"done": True, "said": "Created task", "bead": "new"}

    monkeypatch.setattr(act, "create", create)
    page("open", url + "/joined/")
    page("select", "select", "south")
    page("fill", "input[name=title]", "New task")
    page("fill", "textarea[name=details]", "Details")
    page("find", "role", "button", "click", "--name", "Create task")
    page("wait", "--text", "Created task")
    assert calls == [(list(data)[1], "New task", "Details")]
