import pytest

pytestmark = pytest.mark.e2e


def test_joined_board_keeps_both_tasks_and_existing_hub(joined_page):
    page, url, _ = joined_page
    page("open", url)
    page("wait", "iframe")
    page("find", "role", "link", "click", "--name", "Open joined board")
    page("wait", "--text", "south task")
    text = page("get", "text", "main")["text"]
    assert "north · north task" in text
    assert "south · south task" in text
