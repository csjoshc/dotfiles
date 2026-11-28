import pytest
from avlib import deliver

pytestmark = pytest.mark.e2e


def test_attention_count_filter_and_task_agree(joined_page):
    # red-first: exempt the change here is a wait for the filtered render; without it the test raced and failed most runs
    page, url, data = joined_page
    north = next(iter(data.values()))
    north["runs"] = {"same": {}}
    north["agents"] = {"same": {"status": "waiting", "request": {"id": "ask", "title": "Read the logs"}}}
    page("open", url + "/joined/")
    page("wait", "--text", "1 pending request")
    page("find", "role", "button", "click", "--name", "Needs attention")
    page("wait", "button[aria-pressed=true]")
    assert "south task" not in page("get", "text", "main")["text"]
    page("find", "role", "button", "click", "--name", "north task")
    page("wait", "--fn", "document.querySelector('dialog h2')?.textContent === 'north task'")
    page("wait", "--text", "Pending request: Read the logs")
    page("press", "Escape")
    north["agents"].clear()
    deliver.publish(url.rsplit("/", 1)[1] + "/joined", "reload", {})
    page("wait", "--text", "0 pending requests")
    page("wait", "--text", "No tasks")
