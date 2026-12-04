"""The browser and the pages the Playwright tests of this directory share.

The server (`av_server`, `show`) and the session (`inbox`) come from `tests/av/conftest.py`. The
`page` here is Playwright's, and replaces the agent-browser `page` of that file for the tests under
this directory; `chromium` is one browser per pytest session, so a worker launches Chrome once.
"""

import os
import sys
from pathlib import Path
from pwd import getpwuid

import pytest
from browser_support import html_page, line
from page_support import APRIL, MARCH, comment_mode


@pytest.fixture(scope="session")
def chromium():
    from playwright.sync_api import sync_playwright

    # pytest isolates HOME, but the installed browser is a tool shared with the caller.
    with pytest.MonkeyPatch.context() as patch:
        if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
            cache = Path(getpwuid(os.getuid()).pw_dir)
            if sys.platform == "darwin":
                cache = cache / "Library/Caches"
            else:
                cache = cache / ".cache"
            patch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch()
            yield browser
            browser.close()


@pytest.fixture()
def page(chromium):
    with chromium.new_context(viewport={"width": 1280, "height": 800}) as context:
        context.set_default_timeout(5000)
        yield context.new_page()


@pytest.fixture()
def opened(show, page, tmp_path):
    """opened(*blocks) writes an HTML page of those blocks as site/report.html, opens it, turns comment mode
    on, and returns the file."""

    def write_and_open(*blocks):
        site = tmp_path / "site"
        site.mkdir()
        (site / "report.html").write_text(html_page(*blocks))
        page.goto(show(site / "report.html"))
        comment_mode(page)
        return site / "report.html"

    return write_and_open


@pytest.fixture()
def report_page(show, page, tmp_path):
    """An open HTML page with a month on each of two rows, in comment mode: the file it was opened from."""
    # Its own directory: the watcher follows everything beside the page, and tmp_path holds the server's state.
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text(html_page(line(0, "Sales by month"), line(MARCH, "March"), line(APRIL, "April")))
    page.goto(show(site / "report.html"))
    comment_mode(page)
    return site / "report.html"
