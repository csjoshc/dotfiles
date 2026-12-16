"""The drawer's look at a desktop's size (1280 by 800) in a real Chrome driven by agent-browser: its
action bar (no marks beside the buttons, a tip that waits for the focus and goes at Esc, Cancel and Stop
on a line of their own), its fields (plain values, links only where a press opens something, a worktree's
path on one line), the brief that folds, the reason no agent can start shown whole, and the filter's menus.
The seeded board and the page come from this directory's conftest.
"""


import json

from board_ui_support import DRAWER_SCROLL as _DRAWER_SCROLL
from board_ui_support import box as _box
from board_ui_support import contrast as _contrast
from board_ui_support import css_contrast as _ratio
from board_ui_support import dispatch as _dispatch
from board_ui_support import ground_pair as _ground
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import store_state as _state
from board_ui_support import task_view as _task_view
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for

WIDE, HIGH = "1280", "800"


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _open(board_at, bead: str):
    """The board at 1280 by 800 with `bead`'s drawer open: the page, the task's view, the drawer's id."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}")
    page("set", "viewport", WIDE, HIGH)
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    return page, view, drawer


# Each button of the bar and the row it sits in, by its top: a row is the buttons that share one.
ROWS = """(() => {
  const rows = {};
  for (const el of document.querySelectorAll('#BAR .action-line:not(.action-undoes) .action-button')) {
    const top = Math.round(el.getBoundingClientRect().top);
    (rows[top] ??= []).push(el.id);
  }
  return Object.values(rows);
})()"""


def test_the_bar_marks_nothing_beside_its_buttons_and_each_is_large_enough(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    wait_for(lambda: _in_page(page, f"{drawer}-action-cancel"), "the bar")
    assert _js(page, f"document.querySelectorAll('#{drawer}-actions .action-info').length") == 0
    small = _js(page, f"""[...document.querySelectorAll('#{drawer}-actions button, #{drawer}-head button')]
      .map((el) => [el.id || el.className, el.getBoundingClientRect()])
      .filter(([, r]) => r.width < 24 || r.height < 24).map(([name]) => name)""")
    assert small == []


def test_cancel_has_a_line_of_its_own_and_no_row_holds_one_button_alone(board_at, seeded):
    seed = seeded()
    for state in ("working", "in_review", "stopped"):
        page, view, drawer = _open(board_at, seed.task(state))
        bar, cancel_id = f"{drawer}-actions", f"{drawer}-action-cancel"
        wait_for(lambda p=page, c=cancel_id: _in_page(p, c), f"the bar of {state}")
        rows = _js(page, ROWS.replace("BAR", bar))
        verbs = [action["verb"] for action in view["actions"]]
        moving = [action for action in view["actions"] if action["verb"] not in ("cancel", "stop", "allow", "deny")]
        assert sum(len(row) for row in rows) == len(moving), (state, rows)
        assert len(moving) < 2 or all(len(row) > 1 for row in rows), (state, rows)
        cancel, line = _box(page, f"#{drawer}-action-cancel"), _box(page, f"#{bar} .action-undoes")
        others = _js(page, f"document.querySelectorAll('#{bar} .action-undoes .action-button').length")
        # Cancel and Stop share the undoes line where the state offers Stop (Working), else Cancel alone.
        assert others == (2 if "stop" in verbs else 1), state
        assert abs(cancel["right"] - line["right"]) < 1, (state, cancel, line)
        assert cancel["top"] >= max(_box(page, f"#{drawer}-action-{moving[0]['verb']}")["bottom"], 0), state



def test_a_tip_waits_for_the_focus_and_esc_closes_it_in_place(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    button = f"{drawer}-action-stop"
    wait_for(lambda: _in_page(page, button), "Stop")
    page("focus", f"#{button}")
    # Passing through on its way along the bar, the focus opens no tip over the part under it.
    assert not _in_page(page, f"{button}-tip")
    wait_for(lambda: _in_page(page, f"{button}-tip"), "the tip once the focus rests")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, f"{button}-tip"), "the tip to close at Esc")
    assert _in_page(page, f"{drawer}-head"), "the Esc closed the drawer"
    assert _js(page, "document.activeElement.id") == button
    # With no tip open, Esc is the drawer's again.
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, f"{drawer}-head"), "the drawer to close")



def test_field_values_are_plain_and_a_worktree_path_holds_one_line(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    path = f"#{drawer}-fields .path-text"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(path)})"), "the worktree field")
    page("click", f"#{drawer}-more > summary")
    for theme in ("dark", "light"):
        page("set", "media", theme)
        # Each value that opens nothing is in the text's own colour, with no line under it.
        looks = _js(page, f"""(() => {{
          const fg = getComputedStyle(document.getElementById('{drawer}')).color;
          return [...document.querySelectorAll('#{drawer}-fields dd')]
            .filter((dd) => !dd.querySelector('a, .drawer-link'))
            .map((dd) => [dd.textContent, getComputedStyle(dd).color === fg, getComputedStyle(dd).textDecorationLine]);
        }})()""")
        assert looks and all(same and line == "none" for _, same, line in looks), (theme, looks)
        links = _js(page, f"""[...document.querySelectorAll('#{drawer}-fields :is(a, .drawer-link)')]
          .map((el) => getComputedStyle(el).textDecorationLine)""")
        assert all(line == "underline" for line in links), (theme, links)
    whole = _js(page, f"document.querySelector({json.dumps(path)}).title.split('\\n')[0]")
    assert whole.startswith("/") and whole.count("/") > 3
    # One line, cut in its middle: its start gives way and its last two names stay whole.
    head, tail = f"{path} .path-text-head", f"{path} .path-text-tail"
    assert _box(page, path)["height"] < 30
    assert _js(page, f"(() => {{ const el = document.querySelector({json.dumps(head)}); return el.scrollWidth > el.clientWidth; }})()")
    assert _js(page, f"document.querySelector({json.dumps(tail)}).textContent") == "/" + "/".join(whole.split("/")[-2:])
    assert _box(page, path)["right"] <= _box(page, f"#{drawer}-fields")["right"] + 0.5
    # The two halves meet: no gap between where the start gives way and the end begins.
    assert _box(page, tail)["left"] - _box(page, head)["right"] < 1, (_box(page, head), _box(page, tail))
    # A press copies the whole path.
    _js(page, "window.avCopied = []; navigator.clipboard.writeText = (text) => (window.avCopied.push(text), Promise.resolve()); 1")
    page("click", path)
    wait_for(lambda: _js(page, "window.avCopied") == [whole], "the path to be copied")
    assert _js(page, f"document.querySelector({json.dumps(path)}).textContent") == "Copied"



def test_the_brief_folds_to_one_line(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("ready"))
    feed = f"#{drawer}-activity .feed-lines"
    wait_for(lambda: _js(page, f"!!document.querySelector('#{drawer}-activity .feed-empty')"), "the empty feed")
    brief = "Task x: SHIP it\n\nWork in the worktree /tmp/x, on the branch task/x.\nChange nothing outside it."
    for entry in ({"id": "b1", "kind": "you", "text": brief}, {"id": "b2", "kind": "you", "text": "one more\nthing"}):
        _js(page, f"window.__board.dispatch({json.dumps({'type': 'activity', 'payload': {'uid': view['uid'], 'entry': entry}})}); 1")
    toggle = f"{feed} .feed-brief-toggle"
    wait_for(lambda: _js(page, f"document.querySelector({json.dumps(toggle)})?.textContent") == "Brief sent · show", "the folded brief")
    assert brief not in _js(page, f"document.querySelector({json.dumps(feed)}).textContent")
    # Only the first entry is the brief: a later message of the owner's is shown as it came.
    assert _js(page, f"document.querySelectorAll('{feed} .feed-brief-toggle').length") == 1
    page("click", toggle)
    wait_for(lambda: brief in _js(page, f"document.querySelector({json.dumps(feed)}).textContent"), "the brief, whole")
    assert _js(page, f"document.querySelector({json.dumps(toggle)}).getAttribute('aria-expanded')") == "true"



def test_why_no_agent_can_start_is_shown_whole_under_start(board_at, seeded):
    seed = seeded()
    for name, row in seed.host.rows.items():
        row.why = f"{name} is not installed"
    page, _, drawer = _open(board_at, seed.task("ready"))
    why = f"{drawer}-start-why"
    said = wait_for(lambda: _js(page, f"document.getElementById('{why}')?.textContent"), "the reason under Start")
    assert said.startswith("No agent is installed") and all(f"{name} is not installed" in said for name in seed.host.rows)
    shown = _js(page, f"""(() => {{ const el = document.getElementById('{why}'), r = el.getBoundingClientRect();
      return [el.scrollHeight <= el.clientHeight + 1, el.scrollWidth <= el.clientWidth + 1, r.right <= innerWidth, r.bottom > r.top]; }})()""")
    assert shown == [True, True, True, True]
    assert _box(page, f"#{why}")["top"] >= _box(page, f"#{drawer}-action-start")["bottom"]



# The text and the ground under each option of the open menu, as computed colours.
OPTION_INKS = """[...document.querySelectorAll('.filter-option')].map((el) => {
  let ground = el, bg = 'rgba(0, 0, 0, 0)';
  while (ground && (bg = getComputedStyle(ground).backgroundColor) === 'rgba(0, 0, 0, 0)') ground = ground.parentElement;
  return [el.textContent, el.hasAttribute('data-highlighted'), el.hasAttribute('data-selected'),
          getComputedStyle(el).color, bg, el.getBoundingClientRect().height];
})"""


def _highlighted(page) -> list | None:
    """The open menu's options once one of them is highlighted, else None."""
    options = _js(page, OPTION_INKS)
    return options if any(lit for _, lit, *_ in options) else None


def test_a_filter_menu_reads_on_its_highlight_and_its_rows_are_large_enough(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    page("set", "viewport", WIDE, HIGH)
    wait_for(lambda: _in_page(page, "filter-repo"), "the filter bar")
    page("click", "#filter-repo")
    wait_for(lambda: _in_page(page, "filter-repo-menu"), "the repo menu")
    page("press", "ArrowDown")
    low = []
    for theme in ("dark", "light"):
        page("set", "media", theme)
        options = wait_for(lambda: _highlighted(page), "a highlighted option")
        assert any(selected for _, _, selected, *_ in options), options
        for text, _, _, fg, bg, height in options:
            if height < 24:
                low.append(f"{theme} {text} {height}px")
            if _ratio(fg, bg) < 4.5:
                low.append(f"{theme} {text} {_ratio(fg, bg):.2f}")
    assert low == [], low
    assert seed.repos



def test_a_task_that_takes_no_reply_says_so_in_one_sentence(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("failed"))
    assert ":" in view["label"] and not any(action["verb"] == "reply" for action in view["actions"]), view["label"]
    said = wait_for(lambda: _js(page, f"document.querySelector('#{drawer}-reply .reply-none')?.textContent"), "the line")
    assert said == f"{view['label'].split(':')[0]}: this task offers no reply."



def test_the_head_stays_while_the_drawer_scrolls(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("working"))
    wait_for(lambda: _in_page(page, f"{drawer}-history"), "the drawer's parts")
    scroller = _DRAWER_SCROLL
    top = _box(page, scroller)["top"]
    _js(page, f"document.querySelector('{scroller}').scrollTop = 1e6; 1")
    assert _js(page, f"document.querySelector('{scroller}').scrollTop") > 0, "the drawer does not scroll"
    head, close = _box(page, f"#{drawer}-head"), _box(page, f"#{drawer}-close")
    assert abs(head["top"] - top) < 1 and close["bottom"] <= head["bottom"], (top, head, close)
    # And it is what is on top there: a press at the close button lands on it.
    hit = _js(page, f"""(() => {{ const r = document.getElementById('{drawer}-close').getBoundingClientRect();
      return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)?.id; }})()""")
    assert hit == f"{drawer}-close"



def test_plumbing_folds_under_more(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("working"))
    more = f"#{drawer}-more"
    wait_for(lambda: _js(page, f"!!document.querySelector('{more}')"), "the More fold")
    names = "[...document.querySelectorAll('SEL dt')].map((dt) => dt.textContent)"
    folded = _js(page, names.replace("SEL", more))
    plain = _js(page, names.replace("SEL", f"#{drawer}-fields > .drawer-fields"))
    assert {"Worktree", "Created", "Session"} <= set(folded), folded
    assert not {"Worktree", "Created", "Session"} & set(plain), plain
    assert {"Repo", "Priority", "Branch"} <= set(plain), plain
    # The harness the Agent line names is said once, where the Agent is.
    assert view["agent"]["label"].startswith(view["harness"]) and "Harness" in folded
    assert _js(page, f"document.querySelector('{more}').open") is False



def test_a_draft_pull_request_says_why_there_is_no_merge(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("in_review"))
    wait_for(lambda: _in_page(page, f"{drawer}-action-merge"), "Merge")
    assert not _in_page(page, f"{drawer}-draft")
    actions = [action for action in view["actions"] if action["verb"] != "merge"]
    task = view | {"pr": view["pr"] | {"state": "draft"}, "actions": actions}
    _js(page, f"window.__board.dispatch({json.dumps({'type': 'task', 'payload': {'task': task}})}); 1")
    wait_for(lambda: _in_page(page, f"{drawer}-draft"), "the draft badge in the head")
    badge = _js(page, f"document.getElementById('{drawer}-draft').getAttribute('aria-description')")
    assert "Merge" in badge, badge
    field = _js(page, f"""[...document.querySelectorAll('#{drawer}-fields dt')].find((dt) => dt.textContent === 'Pull request')
      .nextElementSibling.textContent""")
    assert field == f"#{view['pr']['number']}Draft", field



def test_a_waiting_task_names_its_blocker_whole(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("waiting"))
    needs = _js(page, f"""[...document.querySelectorAll('#{drawer}-fields dt')].find((dt) => dt.textContent === 'Needs')
      ?.nextElementSibling.querySelectorAll('.drawer-link').length""")
    blockers = [uid.split("/")[-1] for uid in view["needs"]]
    assert needs == len(blockers)
    assert view["label"].startswith(f"Waiting on {blockers[0]}"), view["label"]
    chip = _js(page, f"document.querySelector('#{drawer}-head .drawer-chip').textContent")
    assert chip == view["label"]

    # A blocker that is over blocks nothing, and says so beside its name.
    done = _view(view["needs"][0].split("/")[-1]) | {"column": "done", "state": "done", "label": "Done"}
    _js(page, f"window.__board.dispatch({json.dumps({'type': 'task', 'payload': {'task': done}})}); 1")
    dd = f"[...document.querySelectorAll('#{drawer}-fields dt')].find((dt) => dt.textContent === 'Needs').nextElementSibling"
    sel = json.dumps(f'.drawer-link[data-uid="{done["uid"]}"]')
    wait_for(
        lambda: _js(page, f"{dd}.querySelector({sel})?.closest('.drawer-rel')?.querySelector('.drawer-rel-state')?.textContent") == "Done",
        "the finished blocker to read Done",
    )



def test_the_chip_reads_and_close_is_large_enough(board_at, seeded, held_task_json):
    seed = seeded()
    # While the detail is held, the loading lines say they are a status.
    ticketed = next(view for view in _tasks() if view["ticket"])
    page, _, drawer = _open(board_at, ticketed["id"])
    assert _js(page, f"document.getElementById({drawer!r}).querySelectorAll('p[role=status]').length") == 3, (
        "the description, ticket and history loading lines are status lines"
    )
    held_task_json()
    wait_for(lambda: _state(page, "state.detail !== null"), "the detail to land")

    # Every state's label reads at 4.5:1 against the page's ground, in each theme.
    states = [
        *(_task_view(seed, name, 0) for name in ("ready", "waiting", "held", "working", "needs_you", "starting")),
        *(_task_view(seed, name, 1) for name in ("done", "cancelled", "failed", "stopped", "in_review")),
    ]
    for media in ("dark", "light"):
        page("set", "media", media)
        for view in states:
            _dispatch(page, {"type": "openDrawer", "uid": view["uid"]})
            root = f"drawer-{view['short']}"
            wait_for(lambda root=root: _in_page(page, root), "the drawer")
            fg, bg = _ground(page, f"#{root}-head .drawer-chip")
            ratio = _contrast(fg, bg)
            assert ratio >= 4.5, f"{view['state']}'s chip label is {ratio:.2f}:1 in {media}"

    # Close is a full touch target on a phone.
    page("set", "viewport", "375", "700")
    view = _task_view(seed, "ready")
    _dispatch(page, {"type": "openDrawer", "uid": view["uid"]})
    drawer = f"drawer-{view['short']}"
    wait_for(lambda: _in_page(page, drawer), "the drawer")
    size = _js(
        page, f"(r => [r.width, r.height])(document.getElementById({drawer + '-close'!r}).getBoundingClientRect())"
    )
    assert size[0] >= 44 and size[1] >= 44, f"Close is {size[0]}x{size[1]}px at 375px"

    # A reload with the drawer open puts focus inside it again.
    page("reload")
    wait_for(lambda: _js(page, "!!window.__board"), "the board to load")
    wait_for(
        lambda: _js(page, f"document.getElementById({drawer!r})?.contains(document.activeElement)"),
        "focus inside the drawer",
    )
