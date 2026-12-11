"""Two repos under the one board's filter, in a real Chrome driven by agent-browser: the address a
per-repo `av board` prints, an epic that spans both repos as one lane, the facets' counts, every
view under the repo filter, a search across repos, an unreadable tracker, where a new task lands,
two beads with one short id, a link to a new tab and the Needs you tool counting both repos
while layered on the repo filter.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import re

import board_seed
import pytest
from avlib.acp import supervisor
from avlib.act import hooks
from avlib.routes import board_stream
from board_ui_support import in_page as _there
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_ui_support import (
    text_of as _text,
)
from browser_support import wait_for

# The title of the epic the seed gives both repos (board_seed.EPIC).
EPIC = board_seed.EPIC


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])


def _fragment(page) -> list[str]:
    """The pairs of the address's fragment."""
    return page("get", "url")["url"].partition("#")[2].split("&")


def _shown(page, kind: str, tasks: list[dict]) -> list[str]:
    """The ids of the elements of one kind — card, row or node — the page draws for `tasks`, sorted."""
    known = {f"{kind}-{view['short']}" for view in tasks}
    drawn = _js(
        page,
        f"[...document.querySelectorAll('[id^=\"{kind}-\"]')].filter((el) => el.checkVisibility()).map((el) => el.id)",
    )
    return sorted(found for found in drawn if found in known)


def _all_cards(tasks: list[dict]) -> list[str]:
    return sorted(f"card-{view['short']}" for view in tasks)


def _loaded(page, tasks: list[dict]) -> None:
    """Wait for a card for every task that draws one: Done starts folded — open each folded
    column head — and a column longer than the virtualising count draws only the cards in view,
    so its first card is enough for it."""
    counts: dict[str, int] = {}
    for view in tasks:
        counts[view["column"]] = counts.get(view["column"], 0) + 1
    want = sorted(
        f"card-{v['short']}"
        for v in tasks
        if counts[v["column"]] <= 100 and (v["column"] != "done" or board_seed.recent(v))
    )

    def ready() -> bool:
        for fold in _js(
            page,
            "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
        ):
            _js(page, f"document.getElementById({json.dumps(fold)}).click()")
        return all(card in set(_shown(page, "card", tasks)) for card in want)

    wait_for(ready, "a card for every task")


def _open_folds(page) -> None:
    """Open every folded column, so a count of the shown cards counts Done's too."""
    for fold in _js(
        page,
        "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
    ) or []:
        _js(page, f"document.getElementById({json.dumps(fold)}).click()")


def _choose(page, field: str, value: str) -> None:
    """Pick `value` in facet `field`'s select: the option whose data-value is it ("" is Any)."""
    menu = f"#filter-{field}-menu"
    page("click", f"#filter-{field}")
    option = f"{menu} [data-value={json.dumps(value)}]"
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps(option)})?.checkVisibility()"),
        f"the {field} option {value or 'Any'}",
    )
    page("click", option)
    wait_for(
        lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        f"the {field} menu to close",
    )


def _options(page, field: str) -> list[dict]:
    """`[{value, text}]` of every option facet `field`'s select lists, in the order it lists them."""
    menu = f"#filter-{field}-menu"
    page("click", f"#filter-{field}")
    wait_for(
        lambda: _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        f"the {field} menu",
    )
    options = _js(
        page,
        f"[...document.querySelectorAll({json.dumps(menu + ' [data-value]')})]"
        ".map((el) => ({ value: el.dataset.value, text: el.textContent }))",
    )
    page("press", "Escape")
    wait_for(
        lambda: not _js(page, f"!!document.querySelector({json.dumps(menu)})?.checkVisibility()"),
        f"the {field} menu to close",
    )
    return options


def _cards_of(repo_key: str, tasks: list[dict]) -> list[str]:
    return sorted(f"card-{view['short']}" for view in tasks if view["repo"] == repo_key)


def _badge(page) -> str:
    """What the header's Needs you count reads, "" while it shows none."""
    return _js(page, "document.querySelector('#header-needs-you .tool-count')?.textContent ?? ''")


def _counts(page) -> dict[str, int]:
    """The count each column's head reads."""
    count = "(el) => [el.dataset.col, Number(el.querySelector('.col-count').textContent)]"
    return _js(page, f"Object.fromEntries([...document.querySelectorAll('.col-head')].map({count}))")


def test_av_board_lands_on_its_repo(board_at):
    """The address `av board` prints for a repo names its key: the page opens on that repo alone."""
    page, seed = board_at("repo=south")
    tasks = _tasks()
    south = seed.repos[1]
    _open_folds(page)
    wait_for(lambda: _shown(page, "card", tasks) == _cards_of(south.key, tasks), "only the second repo's cards")
    wait_for(lambda: south.name in _text(page, "filter-repo"), "the repo select to read the repo")
    assert f"repo={south.key}" in _fragment(page)

    _choose(page, "repo", "")
    wait_for(lambda: _shown(page, "card", tasks) == _all_cards(tasks), "every repo's cards back")
    assert _text(page, "filter-repo") == "All repos"


def test_an_epic_spans_both_repos(board_at):
    """By epic, the title both repos' epics share is one lane holding a child of each, each card's
    id showing its repo."""
    page, _ = board_at("group=epic")
    tasks = _tasks()
    in_epic = [view for view in tasks if view["epic"]]
    assert in_epic and {view["repo"] for view in in_epic} == {"north", "south"}
    heads = wait_for(
        lambda: _js(
            page,
            "[...document.querySelectorAll('.lane-head')].map((el) => el.textContent)",
        )
        or None,
        "the lanes to draw",
    )
    shared = [text for text in heads if EPIC in text]
    assert len(shared) == 1, f"the shared epic draws one lane, found {shared!r}"
    # An idle epic starts folded to its band: open every lane, then every Done.
    if _js(page, "document.getElementById('lanes-fold').textContent") == "Expand all":
        page("click", "#lanes-fold")
    _open_folds(page)
    for view in in_epic:
        assert _there(page, f"card-{view['short']}"), view["short"]
        card_id = _js(
            page,
            f"document.getElementById({json.dumps('card-' + view['short'])})"
            ".querySelector('.card-id')?.textContent ?? ''",
        )
        assert view["repo"] in card_id, (view, card_id)



def test_search_finds_across_repos(board_at):
    """`repo:` names a repo and a bare word narrows it again; clearing the text brings all back."""
    page, seed = board_at()
    tasks = _tasks()
    south = seed.repos[1]
    _loaded(page, tasks)

    page("fill", "#filter-input", "repo:south")
    theirs = _cards_of(south.key, tasks)
    wait_for(lambda: _shown(page, "card", tasks) == theirs, "the second repo's cards")

    word = "ship"
    matches = sorted(
        f"card-{view['short']}"
        for view in tasks
        if view["repo"] == south.key and (word in view["id"].lower() or word in view["title"].lower())
    )
    assert 0 < len(matches) < len(theirs)
    page("fill", "#filter-input", f"repo:south {word}")
    wait_for(lambda: _shown(page, "card", tasks) == matches, f"only the cards holding {word!r}")

    page("click", "#filter-clear")
    wait_for(lambda: _shown(page, "card", tasks) == _all_cards(tasks), "every card back")



def test_one_unreadable_repo_hides_nothing_else(board_at, seeded, monkeypatch):
    """A repo whose tracker cannot be read costs the board its cards alone: the other repo's show,
    and the attention tool names the repo it could not read."""
    seed = seeded()
    south = seed.repos[1]
    monkeypatch.setattr(south.tracker, "read", lambda *args: None)
    page, _ = board_at()
    tasks = _tasks()
    assert {view["repo"] for view in tasks} == {"north"}
    _loaded(page, tasks)
    assert _shown(page, "card", tasks) == _all_cards(tasks)

    page("click", "#header-attention")
    wait_for(
        lambda: south.name in _text(page, "attention-panel")
        and "could not be read" in _text(page, "attention-panel"),
        "the panel to name the unreadable repo",
    )



def test_a_new_task_lands_where_the_filter_is(board_at):
    """With the repo filter on the second repo, a task from the header's New task and one from the
    loose Add task button both land in it, each dialog seeded with the filtered repo."""
    page, seed = board_at("repo=south")
    south = seed.repos[1]
    tasks = _tasks()
    _open_folds(page)
    wait_for(lambda: _shown(page, "card", tasks) == _cards_of(south.key, tasks), "only south's cards")

    # From New task: the dialog's repo select already reads the filter's repo.
    page("click", "#header-new-task")
    wait_for(lambda: _there(page, "new-task-dialog"), "the New task dialog")
    assert page("get", "value", "#new-task-repo")["value"] == south.key
    page("fill", "#new-task-title", "Triage the south build")
    page("click", "#new-task-create")
    wait_for(lambda: _there(page, "new-task-landed"), "the landed word")

    made = wait_for(
        lambda: next(
            (view for view in _tasks() if view["title"] == "Triage the south build" and view["repo"] == south.key),
            None,
        ),
        "the new task in the second repo",
    )
    said = _text(page, "new-task-landed")
    assert made["id"] in said or made["short"] in said, said
    assert south.key in said, said
    page("click", "#new-task-done")
    wait_for(lambda: not _there(page, "new-task-dialog"), "the dialog to close")
    wait_for(lambda: _there(page, f"card-{made['short']}"), "its card in view")

    # From the loose Add task button: the dialog opens seeded with the filtered repo.
    wait_for(lambda: _there(page, "col-todo-add"), "the Add task button")
    page("click", "#col-todo-add")
    wait_for(lambda: _there(page, "new-task-title"), "the dialog's title")
    assert page("get", "value", "#new-task-repo")["value"] == south.key
    assert page("get", "value", "#new-task-parent")["value"] == ""
    page("fill", "#new-task-title", "Sweep the south notes")
    page("click", "#new-task-create")
    wait_for(lambda: _there(page, "new-task-landed"), "the landed word")
    added = wait_for(
        lambda: next(
            (view for view in _tasks() if view["title"] == "Sweep the south notes" and view["repo"] == south.key),
            None,
        ),
        "the task added from the board in the second repo",
    )
    said = _text(page, "new-task-landed")
    assert added["id"] in said or added["short"] in said, said
    assert south.key in said, said
    page("click", "#new-task-done")
    wait_for(lambda: not _there(page, "new-task-dialog"), "the dialog to close")
    wait_for(lambda: _there(page, f"card-{added['short']}"), "its card in view")



def test_a_task_made_under_a_hiding_filter_is_not_lost(board_at):
    """With a state filter that hides the new task, the landed word says the task was made and that
    the filter hides it, and its clear-filters press brings the card into view."""
    page, seed = board_at("state=needs_you")
    tasks = _tasks()
    needs = sorted(f"card-{view['short']}" for view in tasks if view["column"] == "needs_you")
    wait_for(lambda: _shown(page, "card", tasks) == needs, "only the Needs you cards")

    page("click", "#header-new-task")
    wait_for(lambda: _there(page, "new-task-dialog"), "the New task dialog")
    page("fill", "#new-task-title", "Hidden by the filter")
    page("click", "#new-task-create")
    wait_for(lambda: _there(page, "new-task-landed"), "the landed word")

    bead = wait_for(
        lambda: next(
            (view for view in _tasks() if view["title"] == "Hidden by the filter"),
            None,
        ),
        "the task to be created",
    )
    # The landed word tells the user: the task exists, and the filter is why it is not seen.
    said = _text(page, "new-task-landed")
    assert bead["id"] in said or bead["short"] in said, said
    assert "hidden" in said.lower() and "filter" in said.lower(), said
    assert _there(page, "new-task-clear-filters")
    page("click", "#new-task-clear-filters")
    wait_for(lambda: _there(page, f"card-{bead['short']}"), "its card once the filter clears")
    if _there(page, "new-task-done"):
        page("click", "#new-task-done")
        wait_for(lambda: not _there(page, "new-task-dialog"), "the dialog to close")



def test_ids_stay_unique_across_repos(board_at):
    """Two beads whose ids share a short both show, each under its full id, and opening one opens
    the right task."""
    page, seed = board_at()
    tasks = _tasks()
    # Bead ids number per repo, so a north-N and a south-N share a short: the board then draws
    # each under its full id.
    suffix = lambda view: view["id"].rsplit("-", 1)[-1]
    shared = [
        view
        for view in tasks
        if sum(other["repo"] != view["repo"] and suffix(other) == suffix(view) for other in tasks) > 0
    ]
    assert {view["repo"] for view in shared} == {"north", "south"}
    _loaded(page, tasks)
    for view in shared:
        assert _there(page, f"card-{view['short']}")
        # A shared short names the full id: no two cards carry one element id.
        assert view["short"].startswith(view["repo"]), view["short"]

    first = shared[0]
    page("scrollintoview", f"#card-{first['short']}")
    page("click", f"#card-{first['short']}")
    drawer = f"drawer-{first['short']}"
    wait_for(lambda: _there(page, f"{drawer}-actions"), "the first card's drawer")
    chip = _js(
        page,
        f"document.querySelector('#{drawer}-head .drawer-chip')?.textContent ?? ''",
    )
    assert first["id"].replace(".", "-") in chip or first["title"] in _text(page, drawer)



def test_a_link_carries_the_filter(board_at):
    """Filters, a view and an open task all ride the address: a new tab on it shows the same."""
    page, seed = board_at()
    tasks = _tasks()
    south = seed.repos[1]
    _loaded(page, tasks)
    _choose(page, "repo", south.key)
    page("fill", "#filter-input", "ship")
    page("click", "#view-switch-list")
    page("set", "viewport", "1600", "1600")  # the list mounts only the rows its window holds
    opened = next(
        view
        for view in tasks
        if view["repo"] == south.key and "ship" in (view["id"] + view["title"]).lower()
    )
    wait_for(lambda: _there(page, f"row-{opened['short']}"), "the second repo's rows")
    page("click", f"#row-{opened['short']}")
    wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer")
    url = page("get", "url")["url"]
    for part in ("repo=south", "q=ship", "view=list", "task="):
        assert part in url, (part, url)

    page("tab", "new", url)
    wait_for(lambda: _js(page, "!!window.__board"), "the second tab to load")
    assert f"repo={south.key}" in _fragment(page) and "view=list" in _fragment(page)
    wait_for(lambda: _there(page, f"drawer-{opened['short']}"), "the drawer in the new tab")
    wait_for(  # rows now: the list view shows the same tasks under the same filter
        lambda: _shown(page, "row", tasks)
        == sorted(
            f"row-{v['short']}"
            for v in tasks
            if v["repo"] == south.key and "ship" in (v["id"] + v["title"]).lower()
        ),
        "the same filter in the new tab",
    )
    page("tab", "t1")



def test_needs_you_counts_every_repo_but_layers_on_the_filter(board_at, seeded):
    """The header counts the waiting task of the repo the filter hides, whichever repo is
    chosen; the tool's press layers its state filter on the chosen repo filter (Restore in
    the filter bar puts that filter back), so the other repo's task stays out of view."""
    seed = seeded()
    north, south = seed.repos[0], seed.repos[1]
    # The second repo's In review task's agent asks a permission: it waits on the owner.
    bead = seed.task("in_review", 1)
    assert supervisor.send(f"sess-{bead}", "ASK to clear the build folder") is None
    seed.until(
        f"{bead} waits on a permission",
        lambda: supervisor.held(south.project).get(bead, {}).get("status") == "waiting",
    )
    asking = wait_for(
        lambda: next((view for view in _tasks() if view["id"] == bead and view["request"]), None),
        "the request to reach the board",
    )

    page, _ = board_at("repo=north")
    tasks = _tasks()
    _open_folds(page)
    wait_for(lambda: _shown(page, "card", tasks) == _cards_of(north.key, tasks), "only the first repo's cards")
    total = len([view for view in tasks if view["column"] == "needs_you" or view["request"]])
    wait_for(lambda: _badge(page) == str(total), "the count to cover both repos")

    north_cards = _shown(page, "card", tasks)
    page("click", "#header-needs-you")
    wait_for(lambda: "state=needs_you" in _fragment(page), "the layered state filter in the address")
    # Layered on repo=north, not cleared over it: the other repo's waiting task is counted
    # by the badge above but stays out of view, and Restore is offered.
    assert "repo=north" in _fragment(page), _fragment(page)
    wait_for(lambda: _there(page, "filter-restore"), "Restore to be offered")
    assert not _there(page, f"card-{asking['short']}"), "the other repo's task in view"
    page("click", "#filter-restore")
    wait_for(lambda: "state=" not in "&".join(_fragment(page)), "Restore to put the repo filter back")
    assert "repo=north" in _fragment(page), _fragment(page)
    wait_for(lambda: _shown(page, "card", tasks) == north_cards, "the first repo's cards again")



def test_facets_and_counts_follow_each_other(board_at, subtests):
    """Under the repo filter, the column counts, the other selects, the totals, the other views and
    the lane progress all agree with it: one subtest per checkpoint."""
    page, seed = board_at()
    tasks = _tasks()
    south = seed.repos[1]
    _loaded(page, tasks)
    _choose(page, "repo", south.key)
    theirs = [view for view in tasks if view["repo"] == south.key]
    _open_folds(page)
    wait_for(lambda: _shown(page, "card", tasks) == _cards_of(south.key, tasks), "the second repo's cards")

    with subtests.test("facets and totals"):
        for field in ("epic", "agent"):
            expected: dict[str, int] = {}
            for view in theirs:
                key = (view["agent"] or {}).get("harness") if field == "agent" else view["epic"]
                key = key or "none"
                expected[key] = expected.get(key, 0) + 1
            options = _options(page, field)
            assert sorted(o["value"] for o in options if o["value"]) == sorted(expected), field
            for option in options:
                if option["value"]:
                    count = re.search(r"\((\d+)\)$", option["text"])
                    assert count and int(count.group(1)) == expected[option["value"]], (field, option)
        assert _text(page, "filter-totals") == f"{len(theirs)} of {len(tasks)} tasks"

    with subtests.test("column counts"):
        want: dict[str, int] = {}
        for view in theirs:
            want[view["column"]] = want.get(view["column"], 0) + 1
        shown = _counts(page)
        assert {col: shown.get(col, 0) for col in want} == want

    with subtests.test("every view"):
        page("set", "viewport", "1600", "1600")  # the list mounts only the rows its window holds
        rows = sorted(f"row-{view['short']}" for view in theirs)
        page("click", "#view-switch-list")
        wait_for(lambda: _shown(page, "row", tasks) == rows, "the list to hold the same tasks")
        # The graph hides the done tasks until asked.
        nodes = sorted(f"node-{view['short']}" for view in theirs if view["column"] != "done")
        page("click", "#view-switch-graph")
        wait_for(lambda: _shown(page, "node", tasks) == nodes, "the graph to hold the same tasks")
        page("click", "#view-switch-board")

    with subtests.test("lane progress"):
        page("click", "#group-switch-epic")
        head = wait_for(
            lambda: next(
                (
                    el
                    for el in _js(
                        page,
                        "[...document.querySelectorAll('.lane-head')].map((el) => el.textContent)",
                    )
                    if EPIC in el
                ),
                None,
            ),
            "the shared epic's lane under the filter",
        )
        # The lane's done/total covers the epic's tasks across both repos: a filter narrows the
        # lane's cards but leaves its progress whole (selectors.lanes).
        epic_tasks = [view for view in tasks if view["epic"]]
        done = len([view for view in epic_tasks if view["column"] == "done"])
        match = re.search(r"(\d+)\s*/\s*(\d+)", head)
        assert match and (int(match.group(1)), int(match.group(2))) == (done, len(epic_tasks)), head

