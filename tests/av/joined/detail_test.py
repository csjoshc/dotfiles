import pytest

pytestmark = pytest.mark.e2e


def test_keyboard_detail_and_reload_restore_focus(joined_page):
    page, url, data = joined_page
    next(iter(data.values()))["issues"][0]["description"] = "North details"
    page("open", url + "/joined/")
    page("wait", "--text", "north task")
    page("eval", "Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('north task')).focus()")
    page("press", "Enter")
    page("wait", "--text", "North details")
    page("reload")
    page("wait", "--text", "North details")
    page("press", "Escape")
    page("wait", "--fn", "document.activeElement.textContent.includes('north task') && document.activeElement.tagName === 'BUTTON'")


def test_description_keeps_its_line_breaks(joined_page):
    page, url, data = joined_page
    next(iter(data.values()))["issues"][0]["description"] = "First line\nSecond line"
    page("open", url + "/joined/")
    page("wait", "--text", "north task")
    page("eval", "Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('north task')).click()")
    page("wait", "--text", "Second line")
    assert "First line\nSecond line" in page("get", "text", "dialog")["text"]


def test_task_details_are_scoped_to_registered_repository(joined_page):
    page, url, data = joined_page
    for project, seed in data.items():
        seed["issues"][0]["description"] = project.name
    page("open", url + "/joined/")
    result = page("eval", """(async () => {
      const {repos} = await (await fetch("board.json")).json();
      const details = await Promise.all(repos.map(async repo => {
        const response = await fetch("task.json?" + new URLSearchParams({repo: repo.key, bead: "same"}));
        return (await response.json()).description;
      }));
      const missing = await fetch("task.json?repo=unknown&bead=same");
      return [details.sort(), missing.status];
    })()""")
    assert result["result"] == [["north", "south"], 404]
