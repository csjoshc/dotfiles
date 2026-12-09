"""Comments on a real diff page in a real Chrome: the row a click or a selection points at, carried
as path:line, the generation the page was made at, and a refresh in place of the same page that
keeps where the reader was and refuses a comment made against the older generation. Every test
names with `# browser reason:` the assertion a component or route test cannot make."""

import re
import subprocess
import time
from pathlib import Path

import pytest
from avlib import deliver, diff, threads
from browser_support import wait_for
from page_support import add_comment, comment_mode, drafts, drag, send_drafts
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

# The generation stamp diff.py writes in a diff page's subtitle.
STAMP = re.compile(r"generated \d{4}-\d\d-\d\d \d\d:\d\d · HEAD (?:[0-9a-f]+|none) · base (?:[0-9a-f]+|none)")


class Repo:
    """A git repository under a temporary directory, with its own author and nothing of the caller's."""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")

    def git(self, *args: str) -> subprocess.CompletedProcess:
        done = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return done

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, said: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", said)


LINES = 100  # changed lines, so the diff page is long enough to scroll


class Diff:
    """A real diff page of a fixture repo on disk, and the builder that regenerates it in place."""

    def __init__(self, repo: Repo, page: Path):
        self.repo, self.page = repo, page

    def build(self) -> diff.Built:
        request = diff.Request(
            worktree=self.repo.root, root=self.repo.root, page=self.page, title="git diff", subject="repo on main"
        )
        return diff.build(request)

    def generation(self) -> str:
        found = STAMP.search(self.page.read_text())
        assert found, "the diff page carries its generation stamp"
        return found.group(0)


@pytest.fixture()
def diff_page(tmp_path) -> Diff:
    """An open diff page of one file whose lines all changed, built from a real repo."""
    repo = Repo(tmp_path / "repo")
    repo.write("plan.md", "".join(f"old line {n}\n" for n in range(1, LINES + 1)))
    repo.commit("base")
    repo.write("plan.md", "".join(f"new line {n}\n" for n in range(1, LINES + 1)))
    page = Diff(repo, tmp_path / "out" / "diff.html")
    page.build()
    return page


def diff_frame(page):
    """The frame the diff page runs in: the shell's one frame, on another origin than the shell."""
    return wait_for(lambda: next((f for f in page.frames if f != page.main_frame), None), "the diff frame to load")


def test_click_line_files_anchored_comment(show, page, diff_page):
    # browser reason: a real click on a diff row, through the bridge in the frame
    subject = deliver.canonical(str(diff_page.page))
    page.goto(show(diff_page.page))
    comment_mode(page)
    page.frame_locator(".av-frame").locator("tr.add td.c").first.click()
    add_comment(page, "this line")
    [filed] = send_drafts(page, subject)
    assert filed.args["at"] == "plan.md:1"
    assert filed.args["generation"] == diff_page.generation()


def test_selection_files_anchored_comment(show, page, diff_page):
    # browser reason: a real drag over a diff row selects its text, and the anchor is that row's
    subject = deliver.canonical(str(diff_page.page))
    page.goto(show(diff_page.page))
    comment_mode(page)
    cell = page.frame_locator(".av-frame").locator("tr.add td.c").first
    cell.scroll_into_view_if_needed()
    box = cell.bounding_box()
    drag(page, (box["x"] + 40, box["y"] + box["height"] / 2), (box["x"] + box["width"] - 2, box["y"] + box["height"] / 2))
    add_comment(page, "this text")
    [filed] = send_drafts(page, subject)
    assert filed.args["at"] == "plan.md:1"
    assert filed.args["generation"] == diff_page.generation()


def test_stale_generation_guarded_same_page_refresh(show, page, diff_page):
    # browser reason: the watch reloads the frame in place, keeping the scroll, and the send is refused
    subject = deliver.canonical(str(diff_page.page))
    url = show(diff_page.page)
    page.goto(url)
    frame = diff_frame(page)
    opened = frame.url
    expect(page.frame_locator(".av-frame").locator("tr.add td.c").first).to_be_visible()
    # The watch reads a page on its first sight; a rebuild before that would only record the new file.
    time.sleep(2.5)
    frame.evaluate("window.scrollTo(0, 400)")
    wait_for(lambda: frame.evaluate("window.scrollY") == 400, "the frame to scroll")
    # A comment made on this generation of the page.
    comment_mode(page)
    page.frame_locator(".av-frame").locator("tr.add td.c").first.click()
    add_comment(page, "before the refresh")
    older = diff_page.generation()
    kept = frame.evaluate("window.scrollY")

    # A file beside the page changes: a diff page is watched file by file, so nothing reloads.
    frame.evaluate("window.avKept = 1")
    (diff_page.page.parent / "beside.txt").write_text("not the page\n")
    time.sleep(1.5)
    assert frame.evaluate("window.avKept") == 1

    # The diff is generated again into the same page: the frame refreshes in place, at the same page.
    diff_page.repo.write("plan.md", "".join(f"newer line {n}\n" for n in range(1, LINES + 1)))
    diff_page.repo.commit("next")
    diff_page.repo.write("plan.md", "".join(f"newest line {n}\n" for n in range(1, LINES + 1)))
    diff_page.build()
    newer = diff_page.generation()
    assert newer != older
    expect(page.frame_locator(".av-frame").locator("tr.add td.c").first).to_have_text("newest line 1")
    wait_for(lambda: frame.evaluate("window.scrollY") == kept, "the refresh to keep the scroll")
    assert page.url == url and frame.url == opened

    # The comment is for the older generation: it is refused, both generations named, and kept.
    page.locator("#av-drafts .av-send-all").click()
    wait_for(lambda: page.locator("#av-failed").is_visible(), "the refusal to show")
    refused = page.locator("#av-failed").inner_text()
    assert older in refused and newer in refused
    assert len(drafts(page)) == 1
    assert threads.Thread(subject).requests == {}
