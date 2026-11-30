import pytest
from avlib import board, deliver, server

pytestmark = pytest.mark.e2e


def test_stream_updates_and_recovers_missed_task_change(joined_page):
    page, url, data = joined_page
    task = next(iter(data.values()))["issues"][0]
    page("open", url + "/joined/")
    page("wait", "--text", "north task")
    signed = url.rsplit("/", 1)[1] + "/joined"
    previous = server._joined_changes({})
    task["title"] = "First revision"
    project = next(iter(data))
    board.snapshot_path(board.page_path(project)).write_text("first revision")
    server._joined_changes(previous)
    page("wait", "--text", "First revision")
    queue, = deliver.SUBSCRIBERS[signed]
    deliver.unsubscribe(signed, queue)
    queue.put(("thread", {}))
    task["title"] = "Missed revision"
    deliver.publish(signed, "reload", {})
    page("wait", "--text", "Missed revision")
    assert page("get", "text", "main")["text"].count("Missed revision") == 1
