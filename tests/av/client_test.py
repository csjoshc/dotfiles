"""The client's plain functions, run by a real node: a short driver imports the file the page
loads, calls the function with the arguments the test passes and prints what it returned."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

CAPTURE = Path(__file__).resolve().parents[2] / "av/client/capture.js"
# The board's Start, Cancel and Merge contract, a plain module of the board client.
CONFIRM = Path(__file__).resolve().parents[2] / "av/web/src/confirm.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="missing: node")

DRIVER = """
import * as capture from %s
const [name, calls] = JSON.parse(process.argv[2])
// JSON carries no function. An argument {counts, otherwise} stands for one: how many elements a selector matches.
const given = (arg) => (arg && arg.counts ? (selector) => arg.counts[selector] ?? arg.otherwise : arg)
console.log(JSON.stringify(calls.map((args) => capture[name](...args.map(given)) ?? null)))
"""
# The caps a page carries for a comment and for an element today.
CAPS = {"selection": 500, "prefix": 60, "suffix": 60}
ELEMENT_CAPS = {
    "selector": 1024,
    "tag": 64,
    "text": 200,
    "role": 32,
    "name": 120,
    "path": 512,
    "heading": 130,
    "inside": 80,
    "route": 2048,
}


def _runner(tmp_path_factory, module: Path):
    """run(name, calls) -> what the function of that name in `module` returns for each call's arguments, in
    one node process; None for a call it returns nothing for."""
    assert NODE
    driver = tmp_path_factory.mktemp("client") / "driver.mjs"
    driver.write_text(DRIVER % json.dumps(str(module)))

    def run(name, calls):
        done = subprocess.run([NODE, str(driver), json.dumps([name, calls])], capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    """answers(name, calls) -> what capture.js's function of that name returns for each call."""
    return _runner(tmp_path_factory, CAPTURE)


@pytest.fixture(scope="module")
def confirmed(tmp_path_factory):
    """confirmed(name, calls) -> what confirm.js's function of that name returns for each call."""
    return _runner(tmp_path_factory, CONFIRM)


@pytest.fixture(scope="module")
def cut(answers):
    """cut(text, start, end, caps) -> the passage cutPassage returns for them."""
    return lambda *args: answers("cutPassage", [args])[0]


def test_a_passage_is_cut_at_its_offsets_and_caps(answers, subtests):
    # Each side is exactly as long as its cap and no two of its four-character groups are alike, so
    # a context that starts or stops one character off does not equal it.
    before = "".join(f"<{n:02}>" for n in range(15))
    after = "".join(f"[{n:02}]" for n in range(15))
    assert (len(before), len(after)) == (60, 60)
    lead, passage = "Text the context must leave out. ", "the passage itself"
    text = lead + before + passage + after + " More text it must leave out."
    start = len(lead + before)
    edge = "Opening words" + after + before + "final close."
    repeated = "First the marker is set. Later the marker is moved."
    second = repeated.rindex("marker")
    cases = [
        ("context caps", [text, start, start + len(passage), CAPS],
         {"exact": passage, "prefix": before, "suffix": after}),
        ("near the start", [edge, 8, 13, CAPS], {"exact": "words", "prefix": "Opening ", "suffix": after}),
        ("at the start", [edge, 0, 7, CAPS], {"prefix": ""}),
        ("near the end", [edge, len(edge) - 12, len(edge) - 7, CAPS],
         {"exact": "final", "prefix": before, "suffix": " close."}),
        ("at the end", [edge, len(edge) - 6, len(edge), CAPS], {"suffix": ""}),
        ("selection cap", ["aaaa bbbb cccc dddd eeee ffff gggg hhhh", 5, 29,
                           {"selection": 10, "prefix": 4, "suffix": 6}],
         {"exact": "bbbb cccc ", "prefix": "aaa ", "suffix": " gggg "}),
        ("second occurrence", [repeated, second, second + len("marker"), CAPS],
         {"exact": "marker", "prefix": "First the marker is set. Later the ", "suffix": " is moved."}),
    ]
    results = answers("cutPassage", [args for _, args, _ in cases])
    for (name, _, expected), result in zip(cases, results, strict=True):
        with subtests.test(case=name):
            if len(expected) == 3:
                assert result == expected
            else:
                assert {part: result[part] for part in expected} == expected


def test_context_stops_at_the_ends_of_the_document(cut):
    # "words" has 8 characters before it and "final" has 7 after it: fewer than the cap. The text is
    # longer than the two caps together, so context read from the other end would not be empty.
    after_words = "".join(f"<{n:02}>" for n in range(15))
    before_final = "".join(f"[{n:02}]" for n in range(15))
    text = "Opening " + "words" + after_words + before_final + "final" + " close."
    end = len(text)
    assert cut(text, 8, 13, CAPS) == {"exact": "words", "prefix": "Opening ", "suffix": after_words}
    assert cut(text, end - 12, end - 7, CAPS) == {"exact": "final", "prefix": before_final, "suffix": " close."}
    # At the very edge there is nothing on that side.
    assert cut(text, 0, 7, CAPS)["prefix"] == ""
    assert cut(text, end - 6, end, CAPS)["suffix"] == ""


def test_a_passage_over_the_cap_is_cut_and_the_text_after_starts_at_its_end(cut):
    # Three different caps, so a cap applied to the wrong part gives a different length.
    caps = {"selection": 10, "prefix": 4, "suffix": 6}
    text = "aaaa bbbb cccc dddd eeee ffff gggg hhhh"
    # From the first b to the last f is 24 characters. Text after the cut would be "dddd e".
    assert cut(text, 5, 29, caps) == {"exact": "bbbb cccc ", "prefix": "aaa ", "suffix": " gggg "}


def test_a_repeated_passage_is_cut_at_its_own_offsets(cut):
    # red-first: exempt preservation; the cut has gone by offsets since it became a plain function. This pins
    # it while the offsets change where they come from: a cut that looked for the words would answer with
    # the first appearance's context.
    text = "First the marker is set. Later the marker is moved."
    second = text.rindex("marker")
    assert second > text.index("marker")
    assert cut(text, second, second + len("marker"), CAPS) == {
        "exact": "marker",
        "prefix": "First the marker is set. Later the ",
        "suffix": " is moved.",
    }


def element(tag, id="", classes=(), position=0, **attributes) -> dict:
    """One element as the adapter reads it for the selector choice. `position` is its place among the children
    of its parent that have its tag, from 1, and 0 when it is the only one. An attribute is given with `_`
    for each `-` of its name."""
    named = {name.replace("_", "-"): value for name, value in attributes.items()}
    return {"tag": tag, "id": id, "attributes": named, "classes": list(classes), "position": position}


def matching(counts=None, otherwise=1) -> dict:
    """The page's answer to "how many elements does this selector match": `counts` for the selectors it names,
    `otherwise` for every other."""
    return {"counts": counts or {}, "otherwise": otherwise}


@pytest.fixture(scope="module")
def chosen(answers):
    """chosen(chain, matches) -> the selector chooseSelector returns for an element, its ancestors after it."""
    return lambda chain, matches: answers("chooseSelector", [[chain, matches, ELEMENT_CAPS["selector"]]])[0]


PAGE = [element("main"), element("body"), element("html")]  # what is above every element below


@pytest.mark.slow
def test_a_capture_uses_the_first_unique_usable_selector(answers, subtests):
    button = element("button", id="save", classes=["primary", "wide"], position=2, data_testid="save-profile")
    chain = [button, element("form", id="profile"), *PAGE]
    order = [
        "#save", 'button[data-testid="save-profile"]', "button.primary", "button.primary.wide",
        "#profile > button:nth-of-type(2)", "html > body > main > form > button:nth-of-type(2)",
    ]
    cases: list[tuple[str, list[dict], dict, str | None]] = [
        (f"fallback to {wanted}", chain, matching(dict.fromkeys(order[:index], 2)), wanted)
        for index, wanted in enumerate(order)
    ]
    cell = [element("td", position=3), element("tr", position=2), element("tbody")]
    field = [element("input", name="email", data_cy="email-field", title="Your address", type="email"), *PAGE]
    card = [element("div", classes=["css-1q2w3e", "sc-bdVaJa", "card", "Card_root__3xK2a", "summary"], position=4), *PAGE]
    hashed = [element("div", classes=["css-1q2w3e", "sc-bdVaJa", "jsx-2871293"], position=4), *PAGE]
    cases.extend([
        ("shared ancestor id", chain, matching(dict.fromkeys([*order[:4], "#profile"], 2)), order[-1]),
        ("ancestor identity", [*cell, element("table", data_testid="totals"), element("section", id="sales"), *PAGE],
         matching(), 'table[data-testid="totals"] > tbody > tr:nth-of-type(2) > td:nth-of-type(3)'),
        ("ancestor class", [*cell, element("table", classes=["totals"]), element("section", id="sales"), *PAGE],
         matching(), "table.totals > tbody > tr:nth-of-type(2) > td:nth-of-type(3)"),
        ("test identity", field, matching(), 'input[data-cy="email-field"]'),
        ("field name", field, matching({'input[data-cy="email-field"]': 2}), 'input[name="email"]'),
        ("ambiguous field identities", field, matching({'input[data-cy="email-field"]': 2, 'input[name="email"]': 2}),
         "html > body > main > input"),
        ("CSS id escape", [element("h2", id="2024.q1 totals"), *PAGE], matching(), r"#\32 024\.q1\ totals"),
        ("CSS string escape", [element("a", data_testid='say "hi"\\now'), *PAGE],
         matching(), r'a[data-testid="say \"hi\"\\now"]'),
        ("selector over cap", [element("p", id="x" * 1024, classes=["note"]), *PAGE], matching(), "p.note"),
        ("skip generated classes", card, matching(), "div.card"),
        ("qualify a shared class", card, matching({"div.card": 2}), "div.card.summary"),
        ("generated classes only", hashed, matching(), "html > body > main > div:nth-of-type(4)"),
        ("no unique candidate", chain, matching(otherwise=2), None),
        ("no matching candidate", chain, matching(otherwise=0), None),
        ("only the root matches", chain, matching({"html": 1}, otherwise=2), None),
        ("path over cap", [element("p", position=2), *[element("div", position=n + 2) for n in range(60)], *PAGE],
         matching(), None),
    ])
    cases.extend(
        (f"keep authored class {name}", [element("div", classes=["css-1q2w3e", name]), *PAGE], matching(), f"div.{name}")
        for name in ("btn-primary", "nav__item--active", "navItem", "Sidebar")
    )
    results = answers("chooseSelector", [
        [nodes, matches, ELEMENT_CAPS["selector"]] for _, nodes, matches, _ in cases
    ])
    for (name, _, _, expected), result in zip(cases, results, strict=True):
        with subtests.test(case=name):
            assert result == expected


# def test_a_selector_is_chosen_in_order_id_identity_attribute_classes_position(chosen):
#     button = element("button", id="save", classes=["primary", "wide"], position=2, data_testid="save-profile")
#     chain = [button, element("form", id="profile"), *PAGE]
#     # Each row rules out one more candidate: the page holds two elements it matches.
#     in_order = [
#         "#save",
#         'button[data-testid="save-profile"]',
#         "button.primary",
#         "button.primary.wide",
#         "#profile > button:nth-of-type(2)",
#         # No ancestor names itself: the path starts at the page's root.
#         "html > body > main > form > button:nth-of-type(2)",
#     ]
#     ruled_out: dict[str, int] = {}
#     for selector in in_order:
#         assert chosen(chain, matching(ruled_out)) == selector, f"with two elements for each of {list(ruled_out)}"
#         ruled_out[selector] = 2
#     # An ancestor whose own name is not its alone starts no path: the form's id is on two elements.
#     shared = dict.fromkeys([*in_order[:4], "#profile"], 2)
#     assert chosen(chain, matching(shared)) == in_order[-1]
#
#     # The nearest ancestor that names itself starts the path, by its identity attribute or its classes too.
#     cell = [element("td", position=3), element("tr", position=2), element("tbody")]
#     by_attribute = [*cell, element("table", data_testid="totals"), element("section", id="sales"), *PAGE]
#     assert chosen(by_attribute, matching()) == 'table[data-testid="totals"] > tbody > tr:nth-of-type(2) > td:nth-of-type(3)'
#     by_class = [*cell, element("table", classes=["totals"]), element("section", id="sales"), *PAGE]
#     assert chosen(by_class, matching()) == "table.totals > tbody > tr:nth-of-type(2) > td:nth-of-type(3)"
#
#     # An identity attribute is one the page names an element by: for its tests first, then for itself.
#     field = element("input", name="email", data_cy="email-field", title="Your address", type="email")
#     assert chosen([field, *PAGE], matching()) == 'input[data-cy="email-field"]'
#     assert chosen([field, *PAGE], matching({'input[data-cy="email-field"]': 2})) == 'input[name="email"]'
#     by_name_too = {'input[data-cy="email-field"]': 2, 'input[name="email"]': 2}
#     assert chosen([field, *PAGE], matching(by_name_too)) == "html > body > main > input"
#
#     # A selector is written so that it parses: a name that is no CSS identifier is escaped.
#     assert chosen([element("h2", id="2024.q1 totals"), *PAGE], matching()) == r"#\32 024\.q1\ totals"
#     quoted = element("a", data_testid='say "hi"\\now')
#     assert chosen([quoted, *PAGE], matching()) == r'a[data-testid="say \"hi\"\\now"]'
#     # One over the cap is passed over: half a selector would find nothing.
#     long_id = element("p", id="x" * 1024, classes=["note"])
#     assert chosen([long_id, *PAGE], matching()) == "p.note"


def test_generated_looking_classes_are_skipped(chosen):
    # A build's names beside two a person wrote: a hash after a prefix, and a digit in the name.
    card = element("div", classes=["css-1q2w3e", "sc-bdVaJa", "card", "Card_root__3xK2a", "summary"], position=4)
    assert chosen([card, *PAGE], matching()) == "div.card"
    assert chosen([card, *PAGE], matching({"div.card": 2})) == "div.card.summary"
    # With none a person wrote, no class is in the selector at all.
    hashed = element("div", classes=["css-1q2w3e", "sc-bdVaJa", "jsx-2871293"], position=4)
    assert chosen([hashed, *PAGE], matching()) == "html > body > main > div:nth-of-type(4)"
    # Names a person writes: words joined by - or _, and one camelCase word.
    for name in ("btn-primary", "nav__item--active", "navItem", "Sidebar"):
        assert chosen([element("div", classes=["css-1q2w3e", name]), *PAGE], matching()) == f"div.{name}"


def test_no_selector_is_returned_when_no_candidate_is_unique(chosen):
    button = element("button", id="save", classes=["primary", "wide"], position=2, data_testid="save-profile")
    chain = [button, element("form", id="profile"), *PAGE]
    # Every candidate matches two elements, or none: a selector the page cannot parse matches none.
    assert chosen(chain, matching(otherwise=2)) is None
    assert chosen(chain, matching(otherwise=0)) is None
    # Only the root's own tag is unique: the path from it still matches two.
    assert chosen(chain, matching({"html": 1}, otherwise=2)) is None
    # A candidate over the cap is no candidate, whatever it matches.
    deep = [element("p", position=2), *[element("div", position=n + 2) for n in range(60)], *PAGE]
    assert chosen(deep, matching()) is None


# The page's facts about one element, as the adapter reads them for the description.
SAVE = {
    "chain": [element("button", classes=["primary", "css-1q2w3e"]), element("form", id="profile"), *PAGE],
    "text": "\n  Save\n  changes  ",
    "role": "",
    "type": "",
    "names": ["", "  Save the\nprofile ", "Save"],
    "heading": " Account\n",
    "inside": {"tag": "form", "names": ["", "Profile"]},
}


@pytest.mark.slow
def test_a_capture_describes_the_element_within_the_page_caps(answers, subtests):
    def numbered(mark: str, count: int) -> str:
        return "".join(f"{mark}{n:03}." for n in range(count))

    layers = [element("div", id=f"layer-{n:03}") for n in range(60)]
    custom = "x-" + numbered("t", 14).replace(".", "-")[:68]
    text, role, name, heading, region = (numbered(mark, 50) for mark in "trnhi")
    long = {
        "chain": [element(custom, classes=["primary"]), *layers, *PAGE],
        "text": text, "role": role, "names": [name], "heading": heading,
        "inside": {"tag": "form", "names": [region]},
    }
    path = " > ".join(["main", *(f"div#layer-{n:03}" for n in reversed(range(60))), f"{custom}.primary"])
    assert len(path) > ELEMENT_CAPS["path"] and len(custom) > ELEMENT_CAPS["tag"]
    cases: list[tuple[str, dict[str, Any], dict[str, str]]] = [
        ("normalization", {}, {
            "tag": "button", "text": "Save changes", "role": "button", "name": "Save the profile",
            "path": "main > form#profile > button.primary", "heading": "Account", "inside": 'form "Profile"',
        }),
        ("explicit role", {"role": "switch"}, {"role": "switch"}),
        ("no implicit role", {"chain": [element("div"), *PAGE]}, {"role": ""}),
        ("checkbox role", {"chain": [element("input"), *PAGE], "type": "checkbox"}, {"role": "checkbox"}),
        ("textbox role", {"chain": [element("input"), *PAGE], "type": "email"}, {"role": "textbox"}),
        ("no name or region", {"names": ["", " \n"], "inside": None}, {"name": "", "inside": ""}),
        ("unnamed region", {"inside": {"tag": "nav", "names": []}}, {"inside": "nav"}),
        ("body path", {"chain": [element("body"), element("html")]}, {"path": "body"}),
        ("field caps", long, {
            "tag": custom[:64], "text": text[:200], "role": role[:32], "name": name[:120],
            "path": path[-512:], "heading": heading[:130], "inside": ('form "' + region)[:80],
        }),
    ]
    results = answers("describeElement", [[SAVE | changed, ELEMENT_CAPS] for _, changed, _ in cases])
    for (case, _, expected), result in zip(cases, results, strict=True):
        with subtests.test(case=case):
            if len(expected) == 7:
                assert result == expected
            else:
                assert {part: result[part] for part in expected} == expected


# def test_an_element_is_described_by_its_role_name_path_heading_and_region(answers):
#     def described(**changed) -> dict:
#         return answers("describeElement", [[SAVE | changed, ELEMENT_CAPS]])[0]
#
#     # White space is a page's layout, not its text: a run of it is one space, and none at the ends.
#     assert described() == {
#         "tag": "button",
#         "text": "Save changes",
#         "role": "button",
#         "name": "Save the profile",
#         "path": "main > form#profile > button.primary",
#         "heading": "Account",
#         "inside": 'form "Profile"',
#     }
#     # The role the page gives wins over the one the tag has; a tag with none, and no role given, has no role.
#     assert described(role="switch")["role"] == "switch"
#     plain = [element("div"), *PAGE]
#     assert described(chain=plain)["role"] == ""
#     assert described(chain=[element("input"), *PAGE], type="checkbox")["role"] == "checkbox"
#     assert described(chain=[element("input"), *PAGE], type="email")["role"] == "textbox"
#     # Nothing names it, and no region is around it.
#     bare = described(names=["", " \n"], inside=None)
#     assert (bare["name"], bare["inside"]) == ("", "")
#     assert described(inside={"tag": "nav", "names": []})["inside"] == "nav"
#     # The page's two outermost boxes are in no path but their own.
#     assert described(chain=[element("body"), element("html")])["path"] == "body"


def test_an_element_is_described_within_the_caps(answers):
    def numbered(mark: str, count: int) -> str:
        """Text of five-character groups, no two alike: a cut at the wrong end, or one off, does not equal it."""
        return "".join(f"{mark}{n:03}." for n in range(count))

    layers = [element("div", id=f"layer-{n:03}") for n in range(60)]
    custom = "x-" + numbered("t", 14).replace(".", "-")[:68]  # a custom element's name of 70 characters
    # Each value is longer than its cap.
    text, role, name, heading, region = (numbered(mark, 50) for mark in "trnhi")
    facts = {
        "chain": [element(custom, classes=["primary"]), *layers, *PAGE],
        "text": text,
        "role": role,
        "type": "",
        "names": [name],
        "heading": heading,
        "inside": {"tag": "form", "names": [region]},
    }
    path = " > ".join(["main", *(f"div#layer-{n:03}" for n in reversed(range(60))), f"{custom}.primary"])
    assert len(path) > ELEMENT_CAPS["path"] and len(custom) > ELEMENT_CAPS["tag"]
    [described] = answers("describeElement", [[facts, ELEMENT_CAPS]])
    assert {held: len(value) for held, value in described.items()} == {
        held: ELEMENT_CAPS[held] for held in ("tag", "text", "role", "name", "path", "heading", "inside")
    }
    assert described == {
        "tag": custom[:64],
        "text": text[:200],
        "role": role[:32],
        "name": name[:120],
        # The end of a path is the element and what is nearest to it: that end is kept.
        "path": path[-512:],
        "heading": heading[:130],
        "inside": ('form "' + region)[:80],
    }


# What the bridge sends for a selection: the passage as cutPassage returns it.
PASSAGE = {"exact": "the passage", "prefix": "before ", "suffix": " after"}
SELECTED = {"type": "selected", "passage": PASSAGE}


def selected(**passage) -> dict:
    """A `selected` message whose passage differs from PASSAGE in the fields named; None leaves one out."""
    merged = {**PASSAGE, **passage}
    return {"type": "selected", "passage": {name: value for name, value in merged.items() if value is not None}}


# What the bridge sends for a click on an element: what the adapter read of it.
TARGET = {"selector": "#save", "tag": "button", "text": "Save changes"}
DESCRIPTION = {
    "role": "button",
    "name": "Save the profile",
    "path": "main > form#profile > button#save",
    "heading": "Account",
    "inside": 'form "Profile"',
}
PICKED = {"type": "picked", "target": TARGET, "description": DESCRIPTION}
# The caps of a comment and of an element, as a page carries them to its client.
ARGS = {"chat": {}, "comment": {**CAPS, "lines": 32, "route": 2048}, "element": ELEMENT_CAPS}


def picked(**changed) -> dict:
    """A `picked` message that differs from PICKED in the fields named, of its target or of its description;
    None leaves one out."""
    parts = {
        part: {name: changed.get(name, value) for name, value in held.items() if changed.get(name, value) is not None}
        for part, held in (("target", TARGET), ("description", DESCRIPTION))
    }
    return {"type": "picked", **parts}


def test_a_bridge_message_of_the_wrong_shape_or_over_a_cap_is_dropped(answers):
    at_the_caps = selected(exact="e" * 500, prefix="p" * 60, suffix="s" * 60)
    element_at_the_caps = picked(**{name: "x" * ELEMENT_CAPS[name] for name in (*TARGET, *DESCRIPTION)})
    nothing_said_of_it = picked(text="", role="", name="", path="", heading="", inside="")
    passed = {
        "ready": ({"type": "ready"}, {"type": "ready"}),
        "escape": ({"type": "escape"}, {"type": "escape"}),
        "pick-toggle": ({"type": "pick-toggle"}, {"type": "pick-toggle"}),
        "selected": (SELECTED, SELECTED),
        "a passage and its context at their caps": (at_the_caps, at_the_caps),
        "a passage with nothing before or after it": (selected(prefix="", suffix=""), selected(prefix="", suffix="")),
        # Only the fields of the shape come through: a page cannot hand the shell anything else.
        "selected with more than its shape": (
            {**selected(html="<b>bold</b>"), "text": "a comment the page wrote", "send": True},
            SELECTED,
        ),
        "ready with more than its shape": ({"type": "ready", "passage": PASSAGE}, {"type": "ready"}),
        "picked": (PICKED, PICKED),
        "an element with every value at its cap": (element_at_the_caps, element_at_the_caps),
        "an element no selector finds alone": (picked(selector=""), picked(selector="")),
        "an element with a selector and nothing else": (nothing_said_of_it, nothing_said_of_it),
        "picked with more than its shape": (
            {
                "type": "picked",
                "target": {**TARGET, "html": "<b>Save</b>", "comment": "a comment the page wrote"},
                "description": {**DESCRIPTION, "source": "src/Profile.tsx"},
                "text": "a comment the page wrote",
                "send": True,
            },
            PICKED,
        ),
        "open": ({"type": "open", "url": "http://a.localhost:7531/p/x.y/"}, {"type": "open", "url": "http://a.localhost:7531/p/x.y/"}),
        "open with a url at its cap": ({"type": "open", "url": "u" * 2048}, {"type": "open", "url": "u" * 2048}),
        # Only the fields of the shape come through: a page cannot hand the shell anything else.
        "open with more than its shape": (
            {"type": "open", "url": "http://a.localhost:7531/p/x.y/", "text": "a comment the page wrote", "send": True},
            {"type": "open", "url": "http://a.localhost:7531/p/x.y/"},
        ),
    }
    dropped = {
        "an unknown type": {"type": "send"},
        "the shell's own message": {"type": "init", "limits": {}, "mode": "interact"},
        "no type": {"passage": PASSAGE},
        "a type that is not a string": {"type": ["selected"], "passage": PASSAGE},
        "a message that is a string": "ready",
        "a message that is a list": ["ready"],
        "a message that is a number": 5,
        "no message": None,
        "no passage": {"type": "selected"},
        "a passage that is a string": {"type": "selected", "passage": "the passage"},
        "a passage that is a list": {"type": "selected", "passage": ["the passage", "before ", " after"]},
        "a passage that is null": {"type": "selected", "passage": None},
        "no exact": selected(exact=None),
        "no prefix": selected(prefix=None),
        "no suffix": selected(suffix=None),
        "an exact that is a number": selected(exact=5),
        "an exact that is a list": selected(exact=["the passage"]),
        # It has a length under the cap, and is no string.
        "an exact that is an object with a length": selected(exact={"length": 3}),
        "a prefix that is a number": selected(prefix=0),
        "a suffix that is an object": selected(suffix={"text": " after"}),
        "a passage of white space": selected(exact=" \n\t"),
        "an empty passage": selected(exact=""),
        "a passage over its cap": selected(exact="e" * 501),
        "a prefix over its cap": selected(prefix="p" * 61),
        "a suffix over its cap": selected(suffix="s" * 61),
        "an element with no target": {"type": "picked", "description": DESCRIPTION},
        "an element with no description": {"type": "picked", "target": TARGET},
        "a target that is a string": {**PICKED, "target": "#save"},
        "a target that is a list": {**PICKED, "target": ["#save", "button", "Save changes"]},
        "a target that is null": {**PICKED, "target": None},
        "a description that is a string": {**PICKED, "description": "button"},
        "a description that is null": {**PICKED, "description": None},
        # A passage's shape under an element's type.
        "an element with a passage for its target": {**PICKED, "target": PASSAGE},
        **{f"an element with no {name}": picked(**{name: None}) for name in (*TARGET, *DESCRIPTION)},
        **{f"an element's {name} over its cap": picked(**{name: "x" * (ELEMENT_CAPS[name] + 1)}) for name in (*TARGET, *DESCRIPTION)},
        "a selector that is a number": picked(selector=5),
        "a tag that is a list": picked(tag=["button"]),
        "an element's text that is an object with a length": picked(text={"length": 3}),
        "a role that is true": picked(role=True),
        "a name that is a number": picked(name=0),
        "a path that is a list": picked(path=["main", "button"]),
        "a heading that is an object": picked(heading={"text": "Account"}),
        "an enclosing region that is a list": picked(inside=["form"]),
        # Nothing the agent could find it by, and nothing the registry would file.
        "an element with neither a selector nor text": picked(selector="", text=""),
        "an element with no selector and text of white space": picked(selector="", text=" \n\t"),
        "open with no url": {"type": "open"},
        "open with a url that is a number": {"type": "open", "url": 5},
        "open with a url over its cap": {"type": "open", "url": "/" + "u" * 2048},
    }
    sent = [message for message, _ in passed.values()] + list(dropped.values())
    checked = answers("bridgeMessage", [[message, ARGS] for message in sent])
    assert dict(zip(passed, checked, strict=False)) == {what: message for what, (_, message) in passed.items()}
    assert dict(zip(dropped, checked[len(passed) :], strict=True)) == dict.fromkeys(dropped)


def test_a_press_message_is_not_a_bridge_message(answers):
    # A press on a board button, as the bridge once reported it and as any script of a framed page can still post it.
    ask = {"verb": "reclaim", "bead": "p-1", "detail": "bd reclaim --id p-1", "request": ""}
    reports = [
        {"type": "asked", "ask": ask},
        {"type": "asked", "ask": ask, "route": "/board/index.html"},
        {"type": "asked", "ask": {**ask, "verb": "merge", "detail": ""}},
        {"type": "asked", "ask": {**ask, "verb": "allow", "request": "1001"}},
        {"type": "asked"},
    ]
    # Dropped like any type the bridge does not send, so the shell does nothing with it and posts nothing.
    assert answers("bridgeMessage", [[report, ARGS] for report in reports]) == [None] * len(reports)
    # Whatever a caller hands over as the verbs and caps of a press: no argument makes the shell take one.
    press = {"verbs": ["close", "reclaim", "release", "allow", "deny", "merge"], "caps": {"verb": 16, "bead": 200, "detail": 2048, "request": 200}}
    assert answers("bridgeMessage", [[report, ARGS, press] for report in reports]) == [None] * len(reports)
    # The bridge is told how to capture and no more: no caps of a press, without which it reports none.
    [init] = answers("initMessage", [[FRAME, {"text": 1}, "interact", press["caps"]]])
    assert init["message"] == {"type": "init", "limits": {"text": 1}, "mode": "interact"}
    # Nothing is left that makes a post, a panel section or an answer for the frame out of a press.
    listing = f"import * as capture from {json.dumps(str(CAPTURE))}; console.log(JSON.stringify(Object.keys(capture)))"
    assert NODE
    names = subprocess.run([NODE, "--input-type=module", "-e", listing], capture_output=True, text=True, timeout=30)
    assert names.returncode == 0, names.stderr
    exported = set(json.loads(names.stdout))
    assert "bridgeMessage" in exported
    assert exported & {"stepBody", "takesAsk", "sectionOf", "answeredMessage", "MERGE", "askRequest"} == set()


def test_a_confirm_carries_the_bead_and_the_number_the_panel_showed(confirmed):
    # red-first: exempt preservation; mergeOf and confirmBody are unchanged: the bead is handed over as it is, where
    # a press report held it before.
    # What the server answered for the bead's pull: the five things the dialog shows, and no more is kept.
    shown = {"repo": "o/r", "base": "main", "number": 7, "title": "Add <b>the</b> thing", "state": "open"}
    [merging] = confirmed("mergeOf", [["p-1", {**shown, "head": "5f2c", "said": "dropped"}]])
    assert merging == {"bead": "p-1", "pull": shown}
    # Confirm posts the bead and the number shown: nothing else, and nothing the page said.
    assert confirmed("confirmBody", [[merging]]) == [{"bead": "p-1", "number": 7}]
    # An answer that is not a pull's shape opens no Confirm.
    odd = [
        {**shown, "number": "7"},
        {**shown, "number": 0},
        {**shown, "number": 7.5},
        {**shown, "title": 5},
        {**shown, "repo": None},
        {name: value for name, value in shown.items() if name != "state"},
        "o/r #7",
        None,
    ]
    assert confirmed("mergeOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_the_start_section_posts_the_harness_picked_and_trust_only_with_the_folder_it_showed(confirmed):
    read = {
        "harnesses": [{"name": "codex", "available": ""}, {"name": "g-omp", "available": "omp is not installed"}],
        "chosen": "codex",
        "trust": {"codex": "/r/proj"},
        "verbs": {"start": {"label": "Start", "tip": "starts it"}, "trust_start": {"label": "Trust and start", "tip": "trusts it"}},
        "more": "dropped",
    }
    [starting] = confirmed("startPlanOf", [["p-1", read]])
    assert starting == {"bead": "p-1", "harnesses": read["harnesses"], "chosen": "codex", "trust": {"codex": "/r/proj"},
                        "verbs": read["verbs"]}
    assert confirmed("startBody", [[starting, "codex"], [{**starting, "trust": {}}, "codex"], [starting, "devin"]]) == [
        {"verb": "trust_start", "bead": "p-1", "harness": "codex", "folder": "/r/proj"},
        {"verb": "start", "bead": "p-1", "harness": "codex"},
        {"verb": "start", "bead": "p-1", "harness": "devin"},
    ]
    odd = [{**read, "harnesses": []}, {**read, "harnesses": [{"name": "codex"}]}, {**read, "chosen": 5}, {**read, "trust": {"codex": 1}},
           {**read, "trust": None}, {**read, "verbs": None}, {**read, "verbs": {"start": {"label": "Start", "tip": "t"}}},
           {**read, "verbs": {"start": {"label": 1, "tip": "t"}, "trust_start": {"label": "T", "tip": "t"}}}, "codex", None]
    assert confirmed("startPlanOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_the_cancel_section_says_what_a_cancel_stops_closes_removes_and_keeps(confirmed):
    read = {"agent": True, "pull": {"number": 7, "url": "https://example.test/pull/7"}, "worktree": "/r/.worktrees/p-1", "kept": [],
            "branch": "task/p-1"}
    [cancelling] = confirmed("cancelPlanOf", [["p-1", {**read, "more": "dropped"}]])
    assert cancelling == {"bead": "p-1", **read}
    assert confirmed("cancelSays", [[cancelling]]) == [[
        "Its agent is stopped.",
        "Pull request #7 is closed.",
        "Its worktree at /r/.worktrees/p-1 is removed.",
        "Its branch task/p-1 stays, here and on GitHub.",
    ]]
    kept = {**cancelling, "agent": False, "pull": None, "kept": ["a.py", ".agent-local/n.md"]}
    assert confirmed("cancelSays", [[kept], [{**kept, "worktree": "", "branch": "", "kept": []}]]) == [
        ["No agent runs it.", "It has no open pull request.",
         "Its worktree at /r/.worktrees/p-1 is kept: it holds files that are not committed: a.py, .agent-local/n.md.",
         "Its branch task/p-1 stays, here and on GitHub."],
        ["No agent runs it.", "It has no open pull request.", "It has no worktree."],
    ]
    # Confirm posts the verb and the bead, and nothing the section showed.
    assert confirmed("cancelBody", [[cancelling]]) == [{"verb": "cancel", "bead": "p-1"}]
    odd = [{**read, "agent": "yes"}, {**read, "pull": {"number": 0, "url": "u"}}, {**read, "kept": [1]}, {**read, "worktree": None}, None]
    assert confirmed("cancelPlanOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_the_cancel_section_names_the_plan_tickets_a_cancel_closes(confirmed):
    read = {"agent": False, "pull": None, "worktree": "", "kept": [], "branch": "",
            "children": [{"id": "p-1.1", "title": "First ticket"}, {"id": "p-1.2", "title": "Second"}]}
    [cancelling] = confirmed("cancelPlanOf", [["p-1", read]])
    assert cancelling == {"bead": "p-1", **read}
    assert confirmed("cancelSays", [[cancelling], [{**cancelling, "children": []}]]) == [
        ["No agent runs it.", "It has no open pull request.", "It has no worktree.",
         "Its live plan tickets are cancelled: p-1.1 (First ticket), p-1.2 (Second)."],
        ["No agent runs it.", "It has no open pull request.", "It has no worktree."],
    ]
    odd = [{**read, "children": "p-1.1"}, {**read, "children": [{"id": 1, "title": "t"}]}, {**read, "children": [{"id": "p-1.1"}]}]
    assert confirmed("cancelPlanOf", [["p-1", answer] for answer in odd]) == [None] * len(odd)


def test_a_checked_message_becomes_the_request_the_comment_box_is_about(answers):
    asked = [SELECTED, PICKED, picked(selector="", name="", heading="", inside="")]
    assert answers("requestFor", [[message] for message in asked]) == [
        {"kind": "comment", "args": {"selection": "the passage", "prefix": "before ", "suffix": " after"}},
        {"kind": "element", "args": {**TARGET, **DESCRIPTION}},
        # A value the page did not have is no argument: an element no selector finds alone is filed without one.
        {
            "kind": "element",
            "args": {"tag": "button", "text": "Save changes", "role": "button", "path": "main > form#profile > button#save"},
        },
    ]


def test_the_lines_blocks_span_together_are_named_as_a_comment_carries_them(answers):
    # A block's place in its file is cmark-gfm's `data-sourcepos`: <line>:<column>-<line>:<column>.
    blocks = [
        ["3:1-4:12"],  # one paragraph written on two lines
        ["1:1-1:3"],  # a heading
        ["3:1-4:12", "9:1-11:3"],  # from a paragraph to the code block after it
        ["7:1-8:0"],  # the last item of a list: it ends before line 8 begins
        # A footnote is shown at the end of the page and written higher in the file: the lines run from
        # the block that starts first to the one that ends last, whatever order the page shows them in.
        ["7:1-7:10", "5:7-5:20"],
        ["1:1-1:6", "3:1-3:27", "7:1-7:10", "5:7-5:20"],
        ["1:1-1:3", None, "not a place"],  # what is no place is left out
        [None, "the start", "3:1"],
        [],
    ]
    assert answers("sourceLines", [[given] for given in blocks]) == [
        "3-4",
        "1",
        "3-11",
        "7",
        "5-7",
        "1-7",
        "1",
        "",
        "",
    ]


def test_only_a_docs_own_capture_names_the_lines_a_comment_is_about(answers):
    # A doc's shell reads the lines after its message is checked. A framed page has no source lines, and
    # whatever its message says of them is dropped with the rest that is not of its shape.
    [from_a_frame] = answers("bridgeMessage", [[{**SELECTED, "lines": "1-9"}, ARGS]])
    passage = {"selection": "the passage", "prefix": "before ", "suffix": " after"}
    asked = [from_a_frame, {**SELECTED, "lines": "3-4"}, {**SELECTED, "lines": ""}]
    assert answers("requestFor", [[message] for message in asked]) == [
        {"kind": "comment", "args": passage},
        {"kind": "comment", "args": {**passage, "lines": "3-4"}},
        {"kind": "comment", "args": passage},
    ]


# Where in an app the user pointed: the path, query and fragment of its page, as the bridge reads them.
ROUTE = "/settings?tab=2#billing"


def test_a_route_the_page_reports_becomes_an_argument_of_the_request(answers):
    # A cap of its own for each kind: the route of a passage is held to the comment's, of an element to the element's.
    caps = {**ARGS, "comment": {**ARGS["comment"], "route": 30}, "element": {**ARGS["element"], "route": 40}}
    passage_at_its_cap, element_at_its_cap = "/" + "p" * 29, "/" + "e" * 39
    reported = [
        {**SELECTED, "route": ROUTE},
        {**PICKED, "route": ROUTE},
        {**SELECTED, "route": passage_at_its_cap},
        {**PICKED, "route": element_at_its_cap},
        # A markdown doc has no route, and its own capture reports none.
        SELECTED,
        PICKED,
    ]
    checked = answers("bridgeMessage", [[message, caps] for message in reported])
    assert checked == reported
    passage = {"selection": "the passage", "prefix": "before ", "suffix": " after"}
    assert answers("requestFor", [[message] for message in checked]) == [
        {"kind": "comment", "args": {**passage, "route": ROUTE}},
        {"kind": "element", "args": {**TARGET, **DESCRIPTION, "route": ROUTE}},
        {"kind": "comment", "args": {**passage, "route": passage_at_its_cap}},
        {"kind": "element", "args": {**TARGET, **DESCRIPTION, "route": element_at_its_cap}},
        {"kind": "comment", "args": passage},
        {"kind": "element", "args": {**TARGET, **DESCRIPTION}},
    ]


def test_a_comment_keeps_its_route_on_an_app_and_on_a_file_other_than_the_one_opened(answers):
    opened = "/report.html"  # the path of the file an HTML page was opened for
    asked = {
        "an app, on any route": [ROUTE, True, None],
        "an app, at its root": ["/", True, None],
        "the opened file": ["/report.html", False, opened],
        "the opened file, with a query and a fragment of its own": ["/report.html?region=north#q3", False, opened],
        "another file of the directory": ["/figures.html", False, opened],
        "a file below the directory": ["/2026/report.html", False, opened],
        "a file whose name starts as the opened one's": ["/report.html.bak", False, opened],
        "a file page's message that names no route": [None, False, opened],
    }
    kept = answers("keepsRoute", list(asked.values()))
    assert dict(zip(asked, kept, strict=True)) == {
        "an app, on any route": True,
        "an app, at its root": True,
        "the opened file": False,
        "the opened file, with a query and a fragment of its own": False,
        "another file of the directory": True,
        "a file below the directory": True,
        "a file whose name starts as the opened one's": True,
        "a file page's message that names no route": False,
    }


def test_a_route_of_the_wrong_shape_or_over_its_cap_drops_the_message(answers):
    caps = {**ARGS, "comment": {**ARGS["comment"], "route": 30}, "element": {**ARGS["element"], "route": 40}}
    not_a_string = {
        "a number": 5,
        "null": None,
        "true": True,
        "a list": [ROUTE],
        # It has a length under the cap, and is no string.
        "an object with a length": {"length": 3},
    }
    dropped = {
        **{f"a passage whose route is {what}": {**SELECTED, "route": route} for what, route in not_a_string.items()},
        **{f"an element whose route is {what}": {**PICKED, "route": route} for what, route in not_a_string.items()},
        "a passage whose route is over its cap": {**SELECTED, "route": "/" + "p" * 30},
        # Within the element's cap, and over the comment's: each kind is held to its own.
        "a passage whose route is within an element's cap": {**SELECTED, "route": "/" + "p" * 39},
        "an element whose route is over its cap": {**PICKED, "route": "/" + "e" * 40},
    }
    checked = answers("bridgeMessage", [[message, caps] for message in dropped.values()])
    assert dict(zip(dropped, checked, strict=True)) == dict.fromkeys(dropped)


PAGE_ID = "5f0e9c2a7b1d4e6f8a3c0b9d"
FRAME = f"http://{PAGE_ID}.localhost:7532"
# Drafts as the shell holds them: on the button, on a passage, and on an element no selector finds alone.
DRAFTS: list[dict[str, Any]] = [
    {"kind": "element", "text": "Make this the secondary style.", "args": {**TARGET, **DESCRIPTION}},
    {
        "kind": "comment",
        "text": "Say by how much.",
        "args": {"selection": "March", "prefix": "Sales by month ", "suffix": " April"},
    },
    {"kind": "element", "text": "Drop this one.", "args": {"tag": "button", "text": "Cancel", "role": "button"}},
]
TARGETS = [
    TARGET,
    {"exact": "March", "prefix": "Sales by month ", "suffix": " April"},
    {"selector": "", "tag": "button", "text": "Cancel"},
]


def test_the_highlight_message_lists_the_targets_of_the_drafts(answers):
    kept = [DRAFTS[0], DRAFTS[2]]  # the drafts once the one on the passage is removed
    all_three, after_a_removal, after_a_send = answers("highlightMessage", [[FRAME, DRAFTS], [FRAME, kept], [FRAME, []]])
    assert all_three["message"] == {"type": "highlight", "targets": TARGETS}
    assert after_a_removal["message"] == {"type": "highlight", "targets": [TARGETS[0], TARGETS[2]]}
    assert after_a_send["message"] == {"type": "highlight", "targets": []}
    for sent in (all_three, after_a_removal, after_a_send):
        # Posted to the frame's own origin, so never to "*": a frame that has gone elsewhere gets nothing.
        assert sent["origin"] == FRAME
    # A target is what the page itself reported. What the user wrote about it stays in the shell.
    written = json.dumps(all_three["message"])
    for draft in DRAFTS:
        assert draft["text"] not in written


def test_a_highlighted_target_is_the_one_the_bridge_reported(answers):
    # The bridge keeps what it reported, and finds among it the targets a `highlight` names. A draft is made
    # from a reported message, so the target the shell names for it is the one reported.
    reported = [SELECTED, PICKED, picked(selector="")]
    requests = answers("requestFor", [[message] for message in reported])
    drafts = [{**request, "text": "a comment"} for request in requests]
    named = answers("highlightMessage", [[FRAME, drafts]])[0]["message"]["targets"]
    held = [message.get("passage") or message["target"] for message in reported]
    pairs = [[one, other] for one in held for other in named]
    same = answers("sameTarget", pairs)
    assert same == [n == m for n in range(3) for m in range(3)]


def test_a_phase_quotes_the_comment_and_where_it_pointed(answers):
    from avlib import kinds

    quote = lambda request: answers("quoteRequest", [[request, kinds.SUMMARIES]])[0]  # noqa: E731
    picked_msg = {**PICKED, "route": "/app"}
    element = answers("requestFor", [[picked_msg]])[0]
    element["text"] = "make\n\n  it wider"  # newlines collapse into one line of the quote
    # The summary names the element's text; inside, the heading and the route still say where it sat.
    assert quote(element) == '"make it wider" — Save changes · form "Profile" · Account · /app'
    comment = answers("requestFor", [[{**SELECTED, "route": "/app"}]])[0]
    assert quote({**comment, "text": "what?"}) == '"what?" — the passage · /app'
    assert quote({"kind": "chat", "args": {}, "text": "hi"}) == '"hi"'
    # A long comment is cut, and the same place said twice is said once.
    long_text = "x" * 300
    clipped = quote({**element, "text": long_text})
    assert clipped.startswith('"' + "x" * 159 + "…") and clipped.endswith("· /app")
    assert quote({"kind": "element", "args": {
        "selector": "a", "label": "a", "route": "/app", "inside": "/app",
        "heading": "h1", "description": "",
    }, "text": "go"}) == '"go" — a · /app · h1'


def test_messages_to_the_frame_name_its_origin_and_hold_no_address_or_thread_content(answers):
    limits = {"text": 10_000, "requests": 50, "args": ARGS}
    # Every message the shell builds for its frame.
    built = {
        "init": answers("initMessage", [[FRAME, limits, "pick"]])[0],
        "mode": answers("modeMessage", [[FRAME, "interact"]])[0],
        "theme": answers("themeMessage", [[FRAME, "light"]])[0],
        "highlight": answers("highlightMessage", [[FRAME, DRAFTS]])[0],
    }
    for name, sent in built.items():
        # Posted to the frame's own origin, so never to "*": a frame that has gone elsewhere gets nothing.
        assert sent["origin"] == FRAME, name
        written = json.dumps(sent["message"])
        for held in ("://", "localhost", PAGE_ID, "/p/"):
            assert held not in written, (name, held)
    # What the bridge needs to cut what it captures and to know how the page takes clicks, and nothing else:
    # no address, no id, nothing of the thread.
    assert built["init"]["message"] == {"type": "init", "limits": limits, "mode": "pick"}
    assert built["mode"]["message"] == {"type": "mode", "value": "interact"}
    assert built["theme"]["message"] == {"type": "theme", "value": "light"}
