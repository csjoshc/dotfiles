"""The drawer and the attention panel read at a desktop's size (1280 by 800) in a real Chrome driven
by agent-browser: the empty parts on one quiet line after the ones that say something, part names in
sentence case, a related task's line (short id, title, state) inside the drawer, Copy as an icon apart
from the state pill, and findings of one rule folded into one row with short ids and paths cut to fit.
The seeded board and the page come from this directory's conftest.
"""

import json

import pytest
from board_ui_support import js as _js
from board_ui_support import tasks as _tasks
from browser_support import wait_for

WIDE, HIGH = "1280", "800"


@pytest.fixture()
def seeded(read_only_seeded):
    """The module's board: these tests only read it, so one build serves them all."""
    return read_only_seeded


def _view(bead: str) -> dict:
    return next(view for view in _tasks() if view["id"] == bead)


def _open(board_at, bead: str):
    """The board at 1280 by 800 with `bead`'s drawer open and its detail in: the page, the view, the
    drawer's id."""
    view = _view(bead)
    page, _ = board_at(f"task={view['uid']}")
    page("set", "viewport", WIDE, HIGH)
    drawer = f"drawer-{view['short']}"
    wait_for(
        lambda: _js(page, f"(document.getElementById('{drawer}')?.textContent ?? 'Loading the').includes('Loading the') === false"),
        f"{drawer} to load",
    )
    return page, view, drawer


def _short(page, view: dict) -> str:
    """The id the board shows `view` by: the bead id less the repo's prefix while one repo is shown."""
    repos = _js(page, "(({repos, filters}) => filters.repo ? 1 : repos.length)(window.__board.getState())")
    return view["id"] if repos > 1 else view["id"][len(view["id"]) - len(view["short"]):]


def test_empty_parts_share_one_quiet_line_after_the_rest(board_at, seeded):
    seed = seeded()
    page, _, drawer = _open(board_at, seed.task("ready"))
    # The line's copy is fixed, so its width is too: at 1280 a wider platform font wraps it where
    # macOS's fits, and the one-line reading is the point. Read it where every font leaves the room.
    page("set", "viewport", "1600", "900")
    for theme in ("dark", "light"):
        page("set", "media", theme)
        got = _js(page, f"""(() => {{
          const box = document.getElementById('{drawer}');
          const line = box.querySelector('.drawer-empties');
          const fields = document.getElementById('{drawer}-fields');
          const style = getComputedStyle(line);
          const names = [...box.querySelectorAll('.drawer-name')].map((h) => {{
            const s = getComputedStyle(h);
            return [h.textContent, s.textTransform, s.color === getComputedStyle(box).color];
          }});
          return {{
            parts: [...line.querySelectorAll(':scope > section')].map((part) => part.id),
            after: Boolean(fields.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING),
            lines: line.getBoundingClientRect().height / parseFloat(style.lineHeight),
            names,
          }};
        }})()""")
        # The seeded ready task has had no agent: its feed is empty at the least.
        assert f"{drawer}-activity" in got["parts"], got
        assert got["after"] and got["lines"] < 1.5, (theme, got)
        assert got["names"] and all(case == "none" and not same for _, case, same in got["names"]), (theme, got)


def test_a_related_task_reads_its_short_id_title_and_state_inside_the_drawer(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("waiting"))
    blocker = next(task for task in _tasks() if task["uid"] == view["needs"][0])
    got = _js(page, f"""(() => {{
      const box = document.getElementById('{drawer}');
      const pad = parseFloat(getComputedStyle(box).paddingRight);
      const right = box.getBoundingClientRect().right - pad;
      return [...box.querySelectorAll('.drawer-rel')].map((rel) => {{
        const id = rel.querySelector('.drawer-rel-id');
        const r = rel.getBoundingClientRect();
        return {{
          uid: rel.querySelector('.drawer-link').dataset.uid,
          id: id.textContent, idWhole: id.scrollWidth <= id.clientWidth + 1,
          title: rel.querySelector('.drawer-rel-title')?.textContent,
          state: rel.querySelector('.drawer-rel-state')?.textContent,
          height: r.height, inside: r.right <= right + 0.5,
          line: parseFloat(getComputedStyle(rel).lineHeight),
        }};
      }});
    }})()""")
    first = next(rel for rel in got if rel["uid"] == blocker["uid"])
    assert first["id"] == _short(page, blocker) and first["idWhole"], first
    assert first["title"] == blocker["title"] and first["state"] == blocker["label"], first
    assert all(rel["inside"] and rel["height"] < 1.5 * rel["line"] for rel in got), got



def test_copy_is_an_icon_button_apart_from_the_state_pill(board_at, seeded):
    seed = seeded()
    page, view, drawer = _open(board_at, seed.task("ready"))
    copy, chip = f"#{drawer}-head .drawer-mini", f"#{drawer}-head .drawer-chip"
    for theme in ("dark", "light"):
        page("set", "media", theme)
        got = _js(page, f"""(() => {{
          const copy = document.querySelector({json.dumps(copy)}), chip = document.querySelector({json.dumps(chip)});
          const a = getComputedStyle(copy), b = getComputedStyle(chip), r = copy.getBoundingClientRect();
          return {{
            width: r.width, height: r.height, label: copy.getAttribute('aria-label'), text: copy.textContent,
            icon: copy.querySelector('svg') !== null,
            same: a.borderTopColor === b.borderTopColor && a.borderRadius === b.borderRadius,
          }};
        }})()""")
        assert got["width"] >= 24 and got["height"] >= 24, (theme, got)
        assert got["label"] == f"Copy id {view['id']}" and got["text"] == "" and got["icon"], (theme, got)
        assert not got["same"], (theme, got)
    page("hover", copy)
    wait_for(lambda: _js(page, "[...document.querySelectorAll('.tool-tip')].some((t) => t.textContent === 'Copy id')"), "the tip")



def test_findings_of_one_rule_fold_into_one_row(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    page("set", "viewport", WIDE, HIGH)
    tasks = [task for task in _tasks() if task["repo"] == seed.repos[0].key][:4]
    path = ".agent-local/tickets/board-ux-2/R-41-dt-remote-checks-the-one-board-and-still-proves-both-ports.md"
    findings = [
        {"uid": task["uid"], "rule": "missing-ticket", "what": f"Its ticket, {path}, names no file in the project.", "command": "", "verb": ""}
        for task in tasks
    ]
    repo = {"key": seed.repos[0].key, "name": seed.repos[0].name, "error": "", "findings": findings}
    _js(page, f"window.__board.dispatch({json.dumps({'type': 'repo', 'payload': {'repo': repo}})}); 1")
    page("click", "#header-attention")
    wait_for(lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"), "the panel")
    group = "#attention-panel .attention-group[data-rule='missing-ticket']"
    summary = _js(page, f"document.querySelector({json.dumps(group)} + ' > summary').textContent")
    assert summary == "4 tasks: ticket names no file in the project — Needs a decision", summary
    assert _js(page, f"document.querySelectorAll({json.dumps(group)}).length") == 1
    assert _js(page, f"document.querySelector({json.dumps(group)}).open") is False
    page("click", f"{group} > summary")
    got = _js(page, f"""[...document.querySelectorAll({json.dumps(group)} + ' .attention-row')].map((row) => {{
      const id = row.querySelector('.attention-id'), cut = row.querySelector('.attention-path');
      const head = cut.querySelector('.attention-path-head');
      const one = (el) => el.getBoundingClientRect().height < 1.5 * parseFloat(getComputedStyle(el).lineHeight);
      const panel = document.getElementById('attention-panel').getBoundingClientRect();
      return {{
        id: id.textContent, idLine: one(id), visible: row.checkVisibility(),
        tip: cut.title, pathLine: one(cut), cut: head.scrollWidth > head.clientWidth,
        inside: cut.getBoundingClientRect().right <= panel.right,
      }};
    }})""")
    assert [row["id"] for row in got] == [_short(page, task) for task in tasks], got
    assert all(row["visible"] and row["idLine"] for row in got), got
    assert all(row["tip"] == path and row["pathLine"] and row["cut"] and row["inside"] for row in got), got



def _panel_of(board_at, seed, findings: list[dict], at: int = 0):
    """The board at 1280 by 800 with the attention panel open, the seeded repo `at` holding `findings`."""
    page, _ = board_at()
    page("set", "viewport", WIDE, HIGH)
    repo = {"key": seed.repos[at].key, "name": seed.repos[at].name, "error": "", "findings": findings}
    _js(page, f"window.__board.dispatch({json.dumps({'type': 'repo', 'payload': {'repo': repo}})}); 1")
    page("click", "#header-attention")
    wait_for(lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"), "the panel")
    return page


def test_tab_reaches_a_closed_fold_after_the_last_row(board_at, seeded):
    seed = seeded()
    # The panel's last repo: its closed fold is the panel's last stop.
    tasks = [task for task in _tasks() if task["repo"] == seed.repos[-1].key][:5]
    stale = {"uid": tasks[4]["uid"], "rule": "stale-claim", "what": "Claimed, with no update for 3 days.", "command": "bd reclaim --id x", "verb": "reclaim"}
    missing = [
        {"uid": task["uid"], "rule": "missing-ticket", "what": "Its ticket, a/b.md, names no file in the project.", "command": "", "verb": ""}
        for task in tasks[:4]
    ]
    page = _panel_of(board_at, seed, [stale, *missing], at=-1)
    _js(page, "[...document.querySelectorAll('#attention-panel button')].filter((b) => b.checkVisibility()).at(-1).focus()")
    page("press", "Tab")
    assert _js(page, "document.activeElement.matches('#attention-panel .attention-group > summary')"), "the closed fold's summary"
    # From the panel's last stop, Tab still leaves to the header's next control.
    expected = _js(page, """(() => {
      const anchor = document.getElementById('header-attention');
      const stops = [...anchor.closest('header').querySelectorAll('a[href],button,input,select,textarea,[tabindex]')]
        .filter((el) => el.tabIndex >= 0 && !el.disabled && el.checkVisibility());
      return stops[stops.indexOf(anchor) + 1]?.id ?? null;
    })()""")
    assert expected, "a visible focusable control follows #header-attention in the header"
    page("press", "Tab")
    assert not _js(page, "Boolean(document.getElementById('attention-panel')?.contains(document.activeElement))")
    assert _js(page, "document.activeElement?.id") == expected



def test_a_fold_of_mixed_findings_keeps_the_decision_on_the_row_that_needs_one(board_at, seeded):
    seed = seeded()
    held, free = [task for task in _tasks() if task["repo"] == seed.repos[0].key][:2]
    findings = [
        {"uid": held["uid"], "rule": "merged", "what": "PR #1 is merged, and x-2 still keeps the task open.", "command": "", "verb": ""},
        {"uid": free["uid"], "rule": "merged", "what": "PR #9 is merged and the task is not closed.", "command": "bd close x --reason m", "verb": "close"},
    ]
    page = _panel_of(board_at, seed, findings)
    got = _js(page, """(() => {
      const fold = document.querySelector('#attention-panel .attention-group');
      return {summary: fold.querySelector('summary').textContent,
              sides: [...fold.querySelectorAll('.attention-side')].map((side) => side.innerText.trim())};
    })()""")
    assert got == {"summary": "2 tasks: pull request merged, task not closed", "sides": ["Needs a decision.", "Finish"]}, got


def test_the_read_only_seed_refuses_seed_arguments(read_only_seeded, board_at_readonly):
    # Silently serving the default board for seeded(repos=...) would run the wrong board while looking right.
    with pytest.raises(TypeError, match="repos"):
        read_only_seeded(repos=1)
    with pytest.raises(TypeError, match="tasks"):
        board_at_readonly(tasks=1)

