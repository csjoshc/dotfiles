"""A doc's page in the shell's one header, at a desktop's 1280 px: the page's kind and its file's name on
the left, the cluster on the right as on every page, the text size that reaches the doc's text, and the
panel under the header. The doc, the server and the page come from this directory's conftest;
agent-browser or the runtime's packages missing skips the file."""

import shutil

import pytest
from browser_support import box_is_open, comment_mode, comment_on, drafts, picking, wait_for
from ui_shell_shots import start

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]


def _js(page, script: str):
    return page("eval", script)["result"]


def _shown(page, selector: str) -> list:
    return _js(page, f"[...document.querySelectorAll('{selector}')].filter((b) => b.checkVisibility()).map((b) => b.id)")


def test_the_doc_is_named_in_the_one_header_with_the_cluster(doc, page):
    page("set", "viewport", "1280", "800")
    shot = start(page, "doc-header")
    assert [_js(page, f"document.querySelector('#av-{part}').textContent") for part in ("kind", "title")] == ["Doc", doc.name]
    assert _js(page, "document.querySelectorAll('header').length") == 1
    assert _shown(page, "#av-cluster button") == ["av-theme", "av-help", "zoom-out", "zoom-reset", "zoom-in", "av-fold"]
    # The panel stands under the header and fills the window below it.
    bar = _js(page, "Math.round(document.querySelector('#av-bar').getBoundingClientRect().bottom)")
    panel = _js(page, "(() => { const r = document.querySelector('#av-panel').getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)] })()")
    assert panel == [bar, 800]
    # The doc's column fills what the panel leaves, up to its measure: never shrunk to its text.
    left = _js(page, "document.querySelector('#av-panel').getBoundingClientRect().left")
    assert abs(_js(page, "document.querySelector('.av-doc').getBoundingClientRect().width") - min(980, left)) < 1
    shot("doc")


def test_the_text_size_reaches_the_docs_text_and_is_kept(doc, page):
    size = "parseFloat(getComputedStyle(document.querySelector('.av-doc p')).fontSize)"
    before = _js(page, size)
    page("click", "#zoom-in")
    page("click", "#zoom-in")
    wait_for(lambda: _js(page, "document.querySelector('#zoom-reset').textContent") == "120%", "the text at 120%")
    assert abs(_js(page, size) - before * 1.2) < 0.1
    page("reload")
    wait_for(lambda: _js(page, "document.querySelector('#zoom-reset')?.textContent") == "120%", "the size kept on reload")
    page("click", "#zoom-reset")
    wait_for(lambda: abs(_js(page, size) - before) < 0.1, "the text at its own size")
    assert _js(page, "localStorage.getItem('av-text-size')") is None


def test_the_panel_folds_away_and_the_header_brings_it_back(doc, page):
    page("set", "viewport", "1280", "800")
    page("click", "#av-fold")
    wait_for(lambda: not _js(page, "document.querySelector('#av-panel').checkVisibility()"), "the panel to fold away")
    # No rail is left: the doc's column is the window's width, its text in the middle of it.
    middle = "(() => { const r = document.querySelector('.av-doc').getBoundingClientRect(); return (r.left + r.right) / 2 })()"
    assert abs(_js(page, middle) - _js(page, "document.documentElement.clientWidth") / 2) < 2
    page("click", "#av-fold")
    wait_for(lambda: _js(page, "document.querySelector('#av-panel').checkVisibility()"), "the panel back")


def test_the_help_is_the_one_modal_with_the_pages_keys(doc, page):
    page("set", "viewport", "1280", "800")
    shot = start(page, "doc-help")
    page("click", "#av-help")
    wait_for(lambda: _js(page, "document.querySelector('#av-help-dialog').open"), "the help to open")
    assert _js(page, "document.querySelector('#av-help-title').textContent") == "Keyboard shortcuts"
    keys = _js(page, "[...document.querySelectorAll('#av-help-body .av-keys kbd')].map((k) => k.textContent)")
    assert {"c", "Esc", "Enter"} <= set(keys)
    # A scrim behind it, its Close the shared button, and the whole of it in the window.
    assert _js(page, "getComputedStyle(document.querySelector('#av-help-dialog'), '::backdrop').backgroundColor") != "rgba(0, 0, 0, 0)"
    assert _js(page, "document.querySelector('#av-help-dialog .av-help-close').classList.contains('av-button')")
    assert _js(page, "document.querySelector('#av-help-dialog').getBoundingClientRect().bottom") <= 800
    shot("help")
    page("press", "Escape")
    wait_for(lambda: not _js(page, "document.querySelector('#av-help-dialog').open"), "Esc to close the help")
    assert _js(page, "document.activeElement.id") == "av-help"


# Each part of the panel's head, as [left, top] of its box.
HEAD = """Object.fromEntries(["av-pick", "av-edit", "av-status"].map((id) => {
  const box = document.getElementById(id)?.getBoundingClientRect(); return [id, box && [Math.round(box.left), Math.round(box.top)]] }))"""


def test_the_panels_head_keeps_a_place_for_each_part_and_says_the_agents_state_as_a_pill(doc, page):
    page("set", "viewport", "1280", "800")
    shot = start(page, "doc-panel")
    wait_for(lambda: _js(page, "document.querySelectorAll('#av-head #av-edit').length") == 1, "the Edit toggle")
    wait_for(lambda: _js(page, "document.querySelector('#av-status').textContent") != "connecting…", "the agent's state")
    places = _js(page, HEAD)
    # Comment, then Edit, then the state at the row's end: one row, in that order.
    tops = [top for _, top in places.values()]
    assert max(tops) - min(tops) < 8, places
    assert places["av-pick"][0] < places["av-edit"][0] < places["av-status"][0]
    # The state is a pill with a tooltip that says what it means for what is sent.
    assert _js(page, "getComputedStyle(document.querySelector('#av-status')).borderTopLeftRadius") != "0px"
    assert "What you send waits here" in _js(page, "document.querySelector('#av-status').title")
    # Edit turned on and off moves none of them.
    page("click", "#av-edit")
    assert _js(page, HEAD) == places
    page("click", "#av-edit")
    # The empty panel says how to begin.
    assert _js(page, "document.querySelector('#av-guide').checkVisibility()") is True
    assert "press Edit to change a block" in _js(page, "document.querySelector('#av-guide').textContent")
    shot("panel-empty")


def test_one_send_is_filled_while_comments_wait(doc, page):
    page("set", "viewport", "1280", "800")
    shot = start(page, "doc-drafts")
    filled = "document.querySelector('#av-form .av-button').dataset.variant ?? null"
    assert _js(page, filled) == "primary"
    comment_mode(page)
    comment_on(page, ".av-doc p code", "which step?")
    wait_for(lambda: len(drafts(page)) == 1, "the comment to be drafted")
    # Send N comments is the panel's one filled button now; the message's Send is outlined.
    wait_for(lambda: _js(page, filled) is None, "the message's Send to be outlined")
    assert _js(page, "document.querySelector('#av-drafts .av-send-all').checkVisibility()") is True
    # The panel is not empty now: the guide to beginning goes.
    assert _js(page, "document.querySelector('#av-guide').checkVisibility()") is False
    shot("drafts")
    page("click", "#av-drafts .av-drop")
    wait_for(lambda: _js(page, filled) == "primary", "the message's Send filled again")


def test_keys_pressed_in_the_help_close_it_alone_and_keep_the_typed_comment(doc, page):
    comment_mode(page)
    page("dblclick", ".av-doc strong")
    wait_for(lambda: box_is_open(page), "the comment box to open")
    page("fill", "#av-comment textarea", "say why")
    page("click", "#av-help")
    wait_for(lambda: _js(page, "document.querySelector('#av-help-dialog').open"), "the help to open")
    # The shell's own keys are no shortcuts while the help is open: `c` leaves Comment on, Esc closes the help alone.
    page("press", "c")
    page("press", "Escape")
    wait_for(lambda: not _js(page, "document.querySelector('#av-help-dialog').open"), "Esc to close the help")
    assert picking(page)
    assert box_is_open(page)
    assert _js(page, "document.querySelector('#av-comment textarea').value") == "say why"
