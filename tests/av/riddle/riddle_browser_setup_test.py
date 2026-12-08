"""The setup bar of a riddle note's page in a real Chrome: the header shows what the note's riddle block
sets and who answers, Export copies the note or saves it, the header's one theme switch turns the page, and
the header's help button opens the note's help in a dialog that holds the keyboard."""

import json

import pytest
from riddle_browser_support import AGENT_BROWSER, api_show, wait_for

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

GOAL = "Decide by Friday whether to ship the new search"
NO_SETUP = "No setup. Add keys under riddle: in the note's front matter."
ITEMS = ["Copy as Markdown", "Copy as Markdown, with thoughts", "Download .md", "Download .md, with thoughts"]
COPIED = "Copied."
NOT_COPIED = "Could not copy: the browser refused the clipboard."
NOT_ANSWERED = "No answer came, so nothing was copied. Try again."
HELP_TITLE = "How to use this page"
NO_AGENT = "Answers: no agent has this note open"
NEXT_TURN = "Answers: at the agent's next turn"
BODY = "\n# Search rewrite\n\nThe new search is faster because p50 latency dropped.\n"
THOUGHT = "Is the beta's traffic like production's?"

MENU = 'document.querySelector("[role=menu]")'
DIALOG = 'document.querySelector("dialog[open]")'
THEME = 'document.documentElement.getAttribute("data-av-theme")'
STATUS = 'document.querySelector("#rd-setup [role=status]").textContent'
# What the page's own handlers would hear: every key that reaches the document.
HEAR_KEYS = 'window.heardKeys = []; document.addEventListener("keydown", (e) => { window.heardKeys.push(e.key); }); 1'
# Every box of these ends inside the window.
INSIDE = "every((box) => { const at = box.getBoundingClientRect(); return at.left >= 0 && at.right <= innerWidth + 0.5; })"


def quoted(text):
    """A text as JavaScript writes it."""
    return json.dumps(text)


def button(label):
    """The header's button with that text on it, as an expression of the page."""
    return f'[...document.querySelectorAll("#rd-setup button")].find((b) => b.textContent.trim() === {quoted(label)})'


def shows(text):
    """Whether the page shows that text now: what is hidden is not counted."""
    return f"document.body.innerText.includes({quoted(text)})"


def press(riddle, role, name):
    """A click on the one thing with that role and that accessible name."""
    riddle.page("find", "role", role, "click", "--name", name, "--exact")


def open_menu(riddle):
    """Export pressed, and its menu drawn."""
    press(riddle, "button", "Export")
    riddle.wait('document.querySelectorAll("[role=menu] [role=menuitem]").length === 4', "the menu's four items")


def opened(riddle, width=1280, height=900, media="light"):
    """The note's page, with its setup read and the bar drawn."""
    riddle.page("set", "media", media)
    riddle.open(width, height)
    riddle.wait('!!riddlePage.store.get().setup && !!document.querySelector("#rd-setup button")', "the setup bar to be drawn")


def with_front_matter(riddle, block):
    """The fixture's note written again with this riddle block, before its page is opened."""
    riddle.note.write_text(f"---\n{block}---\n{BODY}")


def test_the_setup_header_reads_the_note_and_fits_when_opened(riddle):
    opened(riddle, 375, 800, "dark")
    assert riddle.js(
        """(() => {
            const setup = document.querySelector("#rd-setup");
            return {
                values: [...setup.querySelectorAll("dt")].map((dt) => [dt.textContent, dt.nextElementSibling.textContent]),
                fields: setup.querySelectorAll("input, select, textarea").length,
                buttons: [...setup.querySelectorAll("button")].map((b) => b.textContent.trim()),
            };
        })()"""
    ) == {
        "values": [["Goal", GOAL], ["Persona", "engineer"], ["Speaks up", "when it matters"]],
        "fields": 0,
        "buttons": ["Export"],
    }

    riddle.wait("riddlePage.store.get().agentConnected !== null", "the shell to report the connection")
    riddle.js('riddlePage.store.send({type: "thread", agentConnected: false})')
    riddle.wait(f"{STATUS} === {quoted(NO_AGENT)}", "the header to say no agent has the note open")
    for width in (375, 1280):
        riddle.page("set", "viewport", str(width), "800")
        for media in ("dark", "light"):
            riddle.page("set", "media", media)
            layout = riddle.js(
                f"""(() => {{
                    const setup = document.querySelector("#rd-setup");
                    const controls = [...setup.querySelectorAll("button")].map((b) => b.getBoundingClientRect());
                    const values = setup.querySelector("dl").getBoundingClientRect();
                    const exportAt = {button('Export')}.getBoundingClientRect();
                    return {{
                        width: innerWidth,
                        theme: getComputedStyle(document.documentElement).colorScheme,
                        pageFits: document.documentElement.scrollWidth <= innerWidth,
                        boxesFit: [...setup.querySelectorAll("*")].{INSIDE},
                        controlsFit: controls.every((at) => at.width >= 24 && at.height >= 24),
                        oneRow: new Set(controls.map((at) => Math.round(at.top))).size === 1,
                        valuesFit: innerWidth === 1280
                            ? values.right <= exportAt.left && values.top < exportAt.bottom
                            : values.top >= exportAt.bottom,
                    }};
                }})()"""
            )
            assert layout == {
                "width": width, "theme": media, "pageFits": True, "boxesFit": True,
                "controlsFit": True, "oneRow": True, "valuesFit": True,
            }, f"{width} px, {media}"
            open_menu(riddle)
            assert riddle.js(
                f"""(() => {{
                    const menu = {MENU};
                    const items = [...menu.querySelectorAll("[role=menuitem]")];
                    return [ [menu, ...items].{INSIDE},
                        items.every((item) => item.getBoundingClientRect().height >= 24),
                        document.documentElement.scrollWidth <= innerWidth ];
                }})()"""
            ) == [True, True, True], f"Export menu at {width} px, {media}"
            riddle.page("press", "Escape")
            riddle.wait(f"!{MENU}", "Escape to close Export")

    riddle.page("set", "viewport", "375", "800")
    riddle.page("click", "#av-help")
    riddle.wait(f"!!{DIALOG}", "the help dialog to open")
    assert riddle.js(
        f"""(() => {{
            const dialog = {DIALOG};
            const close = dialog.querySelector("button");
            return [[dialog, close].{INSIDE}, close.getBoundingClientRect().top < innerHeight / 2];
        }})()"""
    ) == [True, True]
    press(riddle, "button", "Close")
    riddle.wait(f'!{DIALOG} && document.activeElement.id === "av-help"', "Close to return focus to Help")


@pytest.mark.slow
def test_discovery_refuses_changed_file(riddle, tmp_path):
    # A plain doc's page has the header action; it is not a riddle note's page.
    note = tmp_path / "plain.md"
    note.write_text("# Search rewrite\n\nText.\n")
    riddle.page("open", api_show(path=str(note)))
    riddle.wait('!!document.querySelector("#av-riddle-this")', "the Riddle this note action")
    drawn = riddle.js('document.querySelector(".av-doc").dataset.rev')

    # The file changes after the page drew it, as an agent's edit would.
    changed = "# Search rewrite\n\nChanged since the page drew it.\n"
    note.write_text(changed)
    # The page as the owner still has it: the tab shows the file it drew, which is no longer on disk.
    # The press reads the revision and clicks in one turn, so a draw that arrives meanwhile cannot
    # hand it the changed file's revision first.
    riddle.js(
        f'document.querySelector(".av-doc").dataset.rev = {quoted(drawn)}; '
        'document.querySelector("#av-riddle-this").click(); true'
    )

    wait_for(
        lambda: "Not riddled" in riddle.js('document.querySelector("#av-failed").textContent'),
        "the save to be refused on the drawn revision",
    )
    # A refusal writes nothing: the file is the changed one, with no riddle block.
    assert note.read_text() == changed


@pytest.mark.slow
def test_a_riddle_block_with_no_key_says_where_its_keys_go(riddle):
    with_front_matter(riddle, "riddle:\n")
    opened(riddle)
    riddle.wait(shows(NO_SETUP), "the line that says the note has no setup")
    assert riddle.js('document.querySelectorAll("#rd-setup dt").length') == 0


@pytest.mark.slow
def test_a_setup_av_cannot_read_says_why_in_place_of_the_values(riddle):
    with_front_matter(riddle, "riddle:\n  persona: engineer\n  goal:\n    - a list\n")
    opened(riddle)
    why = riddle.js("riddlePage.store.get().setup.why")
    assert why  # the server's sentence: the block is not the shape av reads
    riddle.wait(f'document.querySelector("#rd-setup").innerText.includes({quoted(why)})', "why the setup is not shown")
    assert riddle.js('document.querySelectorAll("#rd-setup dt").length') == 0


@pytest.mark.slow
def test_a_long_value_is_cut_and_keeps_the_whole_of_it_as_its_title(riddle):
    long = f"{GOAL}, and if we do, to whom first, how the rollout is staged and who is told when it goes wrong"
    with_front_matter(riddle, f"riddle:\n  goal: {long}\n  tell: {long}\n  voice: plain\n")
    for width in (375, 1280):
        opened(riddle, width)
        goal = 'document.querySelector("#rd-setup dd")'
        assert riddle.js(f"{goal}.title") == long
        assert riddle.js(f"{goal}.textContent") == long  # the whole of it is in the page; the box cuts what is seen
        assert riddle.js(f"{goal}.scrollWidth > {goal}.clientWidth && getComputedStyle({goal}).textOverflow") == "ellipsis"
        assert riddle.js("document.documentElement.scrollWidth <= innerWidth") is True, width
        assert riddle.js(f'[...document.querySelectorAll("#rd-setup *")].{INSIDE}') is True, width


@pytest.mark.slow
def test_export_opens_a_menu_of_two_copies_and_two_downloads(riddle):
    opened(riddle)
    open_menu(riddle)
    items = riddle.js(
        '[...document.querySelectorAll("[role=menu] [role=menuitem]")].map((item) => '
        '[item.textContent, item.tagName === "A" && item.hasAttribute("download"), item.getAttribute("href")])'
    )
    assert [item[0] for item in items] == ITEMS
    assert [item[1:] for item in items[:2]] == [[False, None]] * 2  # a copy is an act of the page, and no link
    plain, with_thoughts = items[2:]
    assert plain[1] is True and with_thoughts[1] is True  # a download is a link the browser saves
    assert plain[2].endswith("export?thoughts=0") and with_thoughts[2].endswith("export?thoughts=1")
    for address in (plain[2], with_thoughts[2]):
        assert riddle.js(f"fetch({quoted(address)}).then((answer) => answer.status)") == 200


@pytest.mark.slow
def test_a_copy_with_thoughts_fetches_the_export_and_says_how_the_clipboard_took_it(riddle):
    opened(riddle)
    riddle.say({"text": THOUGHT, "quote": "p50 latency dropped"})
    open_menu(riddle)
    press(riddle, "menuitem", "Copy as Markdown, with thoughts")
    riddle.wait("riddlePage.store.get().status !== ''", "the copy to say how it went")
    # A browser with no window may refuse the clipboard. Either sentence says the export itself was read.
    assert riddle.js("riddlePage.store.get().status") in (COPIED, NOT_COPIED)
    assert riddle.js("riddlePage.store.get().alert") == ""
    assert riddle.js('performance.getEntriesByType("resource").some((read) => read.name.endsWith("export?thoughts=1"))') is True
    assert riddle.js(MENU) is None  # the menu closed behind the press


@pytest.mark.slow
def test_a_copy_writes_the_export_to_the_clipboard_or_says_what_was_in_the_way(riddle):
    opened(riddle)
    riddle.say({"text": THOUGHT, "quote": "p50 latency dropped"})

    def copy(item):
        # What the last copy said is taken away, so that what this one says is seen to arrive.
        riddle.js('riddlePage.store.send({type: "say", status: ""}); riddlePage.store.send({type: "press-refused", said: ""}); 1')
        open_menu(riddle)
        press(riddle, "menuitem", item)
        riddle.wait("riddlePage.store.get().status + riddlePage.store.get().alert !== ''", f"{item} to say how it went")
        return riddle.js("[riddlePage.store.get().status, riddlePage.store.get().alert]")

    # The clipboard takes what it is given: an item whose text is still to come. It notes how many exports
    # the server had answered when it was handed the item.
    riddle.js(
        "window.copied = []; window.answered = []; "
        "Clipboard.prototype.write = async ([item]) => { "
        'window.answered.push(performance.getEntriesByType("resource").filter((read) => read.name.includes("/export?")).length); '
        'window.copied.push(await (await item.getType("text/plain")).text()) }; 1'
    )
    assert copy("Copy as Markdown") == [COPIED, ""]
    assert copy("Copy as Markdown, with thoughts") == [COPIED, ""]
    plain, with_thoughts = riddle.js("window.copied")
    assert "# Search rewrite" in plain and THOUGHT not in plain
    assert "# Search rewrite" in with_thoughts and THOUGHT in with_thoughts
    # Each write was begun inside its press, before the server answered: Safari takes none made later.
    assert riddle.js("window.answered") == [0, 1]

    # The clipboard refuses: that is said as a status, since the export was read.
    riddle.js('Clipboard.prototype.write = () => Promise.reject(new DOMException("no", "NotAllowedError")); 1')
    assert copy("Copy as Markdown") == [NOT_COPIED, ""]

    # The server refuses the export, then does not answer: each is an alert, the second in a copy's own words.
    riddle.js('riddlePage.api.exported = async () => ({ok: false, kind: "invalid", said: "The note is gone."}); 1')
    assert copy("Copy as Markdown") == ["", "The note is gone."]
    riddle.js('riddlePage.api.exported = async () => ({ok: false, kind: "unanswered"}); 1')
    assert copy("Copy as Markdown") == ["", NOT_ANSWERED]


@pytest.mark.slow
def test_the_menu_works_from_the_keyboard_and_keeps_its_keys_from_the_page(riddle):
    opened(riddle)
    riddle.js(HEAR_KEYS)
    riddle.page("press", "x")  # a key no menu has: the document hears it
    riddle.js(f"{button('Export')}.focus()")
    riddle.page("press", "Enter")
    riddle.wait('document.activeElement.getAttribute("role") === "menuitem"', "the menu's first item to take the keyboard")
    assert riddle.js("document.activeElement.textContent") == ITEMS[0]
    riddle.page("press", "ArrowDown")
    riddle.wait(f"document.activeElement.textContent === {quoted(ITEMS[1])}", "Arrow Down to move to the second item")
    riddle.page("press", "Escape")
    riddle.wait(f"!{MENU}", "Esc to close the menu")
    riddle.wait(f"document.activeElement === {button('Export')}", "the keyboard to be back on Export")
    # The menu took its keys: neither reached the document, where the page and the shell listen.
    heard = riddle.js("window.heardKeys")
    assert heard[0] == "x" and "ArrowDown" not in heard and "Escape" not in heard, heard

    # Enter on a download follows its link. The test stands in for the browser's save, and keeps no file.
    riddle.page("press", "Enter")
    riddle.wait('document.activeElement.getAttribute("role") === "menuitem"', "the menu to open again")
    riddle.page("press", "ArrowDown")
    riddle.page("press", "ArrowDown")
    riddle.wait(f"document.activeElement.textContent === {quoted(ITEMS[2])}", "Arrow Down to reach the first download")
    riddle.js(
        'document.activeElement.addEventListener("click", (followed) => '
        '{ window.saved = followed.currentTarget.getAttribute("href"); followed.preventDefault(); }); 1'
    )
    riddle.page("press", "Enter")
    riddle.wait("!!window.saved", "Enter to follow the download's link")
    assert riddle.js("window.saved").endswith("export?thoughts=0")
    riddle.wait(f"!{MENU}", "the menu to close behind the download")


@pytest.mark.slow
def test_the_headers_theme_switch_turns_the_page_and_a_second_press_takes_it_back(riddle):
    opened(riddle)
    before = riddle.js(THEME)
    assert before is None  # no choice yet: the page follows the system, which the test set to light
    riddle.page("click", "#av-theme")
    riddle.wait(f'{THEME} === "dark"', "the press to choose the dark theme")
    assert riddle.js("getComputedStyle(document.documentElement).colorScheme") == "dark"
    # The button's name says what the next press does.
    assert riddle.js('document.querySelector("#av-theme").getAttribute("aria-label")') == "Switch to light theme"
    riddle.page("click", "#av-theme")
    riddle.wait(f"{THEME} === null", "the second press to take the choice back")
    assert riddle.js("getComputedStyle(document.documentElement).colorScheme") == "light"


@pytest.mark.slow
def test_the_headers_help_opens_a_dialog_that_holds_the_keyboard(riddle):
    opened(riddle)
    riddle.js(HEAR_KEYS)
    riddle.js('document.querySelector("#av-help").focus()')
    riddle.page("press", "Enter")
    riddle.wait(f"!!{DIALOG}", "the dialog to open")
    assert riddle.js(f'document.getElementById({DIALOG}.getAttribute("aria-labelledby")).textContent') == HELP_TITLE
    # Each section a short list, a sentence an item, and the keys a table.
    sections = riddle.js(
        f'[...{DIALOG}.querySelectorAll("section")].map((part) => '
        '[part.querySelector("h3").textContent, part.querySelectorAll("li").length > 1 || part.querySelectorAll(".av-keys kbd").length > 4])'
    )
    assert sections == [[title, True] for title in ("Calls", "Thoughts", "Answers", "Setup", "Drawings", "Export", "Keys")]
    # The page behind the modal is inert: the keyboard stays in the dialog or goes to the browser's own controls.
    kept = f"{DIALOG}.contains(document.activeElement) || document.activeElement === document.body"
    for key in ["Tab"] * 6 + ["Shift+Tab"] * 3:
        riddle.page("press", key)
        riddle.wait(kept, f"{key} to leave the keyboard in the dialog")

    riddle.js('(document.querySelector("#av-help-dialog .av-help-close").focus(), true)')
    riddle.page("press", "Escape")
    riddle.wait(f"!{DIALOG}", "Esc to close the dialog")
    riddle.wait('document.activeElement.id === "av-help"', "the keyboard to be back on the help button")
    # The dialog took its keys: Esc did not reach the document, where the page and the shell listen.
    heard = riddle.js("window.heardKeys")
    assert "Escape" not in heard, heard


@pytest.mark.slow
def test_the_help_fits_a_narrow_window_and_close_hands_the_keyboard_back(riddle):
    opened(riddle, 375, 800)
    riddle.page("click", "#av-help")
    riddle.wait(f"!!{DIALOG}", "the dialog to open")
    # In a narrow window the dialog is inside it, with Close where the dialog starts.
    assert riddle.js(f'[{DIALOG}, {DIALOG}.querySelector("button")].{INSIDE}') is True
    assert riddle.js(f'{DIALOG}.querySelector("button").getBoundingClientRect().top < innerHeight / 2') is True
    press(riddle, "button", "Close")
    riddle.wait(f"!{DIALOG}", "Close to close the dialog")
    riddle.wait('document.activeElement.id === "av-help"', "the keyboard to be back on the help button")


@pytest.mark.slow
def test_the_header_says_who_answers_once_it_is_known(riddle):
    opened(riddle)
    # The shell's own word comes first, so it cannot arrive after one the test sends.
    riddle.wait("riddlePage.store.get().agentConnected !== null", "the shell to say whether an agent is connected")
    riddle.js('riddlePage.store.send({type: "thread", agentConnected: false})')
    riddle.wait(f"{STATUS} === {quoted(NO_AGENT)}", "the header to say no agent has the note open")
    riddle.js('riddlePage.store.send({type: "thread", agentConnected: true})')
    riddle.wait(f"{STATUS} === {quoted(NEXT_TURN)}", "the header to say the agent answers at its next turn")
    riddle.js('riddlePage.store.send({type: "thread", agentConnected: null})')
    riddle.wait(f'{STATUS} === ""', "the header to say nothing while it is not known")


@pytest.mark.slow
@pytest.mark.parametrize("width", [375, 1280])
def test_nothing_is_wider_than_the_window_in_light_or_dark(riddle, width):
    tops = '[...document.querySelectorAll("#rd-setup button")].map((b) => Math.round(b.getBoundingClientRect().top))'
    for media in ("light", "dark"):
        opened(riddle, width, 800, media)
        said = f"{width} px, {media}"
        riddle.js('riddlePage.store.send({type: "thread", agentConnected: false})')  # the bar at its fullest
        riddle.wait(f"{STATUS} === {quoted(NO_AGENT)}", "the header to say who answers")
        assert riddle.js("getComputedStyle(document.documentElement).colorScheme") == media
        assert riddle.js("document.documentElement.scrollWidth <= innerWidth") is True, said
        assert riddle.js(f'[...document.querySelectorAll("#rd-setup *")].{INSIDE}') is True, said
        # The bar's controls share a row, and each is big enough to press.
        assert len(set(riddle.js(tops))) == 1, said
        sizes = '[...document.querySelectorAll("#rd-setup button")].map((b) => b.getBoundingClientRect())'
        assert riddle.js(f"{sizes}.every((at) => at.width >= 24 && at.height >= 24)") is True, said
        # Wide, the values are left of the controls on their row; narrow, they are under it.
        values = 'document.querySelector("#rd-setup dl").getBoundingClientRect()'
        export = f"{button('Export')}.getBoundingClientRect()"
        beside, under = f"{values}.right <= {export}.left && {values}.top < {export}.bottom", f"{values}.top >= {export}.bottom"
        assert riddle.js(beside if width == 1280 else under) is True, said

        open_menu(riddle)
        items = f'[{MENU}, ...{MENU}.querySelectorAll("[role=menuitem]")]'
        assert riddle.js(f"{items}.{INSIDE}") is True, said
        assert riddle.js(f"{items}.slice(1).every((item) => item.getBoundingClientRect().height >= 24)") is True, said
        assert riddle.js("document.documentElement.scrollWidth <= innerWidth") is True, said
        riddle.page("press", "Escape")
        riddle.wait(f"!{MENU}", "the menu to close")
