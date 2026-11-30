import pytest

pytestmark = pytest.mark.e2e


def test_filter_and_epic_group_survive_reload(joined_page):
    page, url, data = joined_page
    north = next(iter(data.values()))
    north["issues"].append({"id": "parent", "title": "Release"})
    north["parents"] = {"same": "parent"}
    page("open", url + "/joined/")
    page("wait", "select")
    page("select", "select", "--by", "label", "north")
    page("check", "input[type=checkbox]")
    page("wait", "--fn", "location.hash.includes('group=epic')")
    page("reload")
    page("wait", "--text", "Release")
    assert page("eval", "Array.from(document.querySelectorAll('h2'), h => h.textContent).includes('Release')")["result"]
    text = page("get", "text", "main")["text"]
    assert "north task" in text and "south task" not in text
