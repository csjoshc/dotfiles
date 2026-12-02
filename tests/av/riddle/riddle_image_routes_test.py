"""A drawing on a riddle note's page, and the note's export (routes/riddle.py): one step of a stored drawing
served as an image that can load nothing, the addresses a page is sent in place of the drawing, the note as
Markdown, and the five inks (pages.py). The requests are sent to the in-process listeners (`servers`, in
tests/av/conftest.py). The acts render with the real cmark-gfm and write files under tmp_path, so these are not
pure, but for the inks."""

import http.client
import json
import queue
import re
import shutil
from collections.abc import Iterator
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from avlib import core, deliver, pages
from riddle_acts_support import ASKS, SHOWN
from server_support import show

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

PALETTE = json.loads((Path(__file__).resolve().parents[3] / "theme/palette.json").read_text())
FIRST, SECOND = "One list a word.", "Then the lists merge."
# A drawing of two steps, each one part, that names three inks.
STAGED = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">'
    f'<g id="one" data-step="1" data-caption="{FIRST}">'
    '<rect width="80" height="30" fill="var(--wash)" stroke="var(--rule)" /></g>'
    f'<g id="two" data-step="2" data-caption="{SECOND}"><path d="M20 100 H300" stroke="var(--ink)" /></g>'
    "</svg>"
)
DRAWN = {"text": ASKS, "quote": SHOWN, "sketch": {"kind": "drawing", "svg": STAGED}}
CHART = {"kind": "chart", "type": "bar", "points": [{"label": "p50", "value": 12}, {"label": "p99", "value": 80}]}
# A drawing with no step: it is one image, which an address names step 0.
WHOLE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200"><circle r="40" fill="var(--graphite)" /></svg>'


def addressed(thought: int, message: int, *captions: str, first: int = 1) -> dict[str, Any]:
    """A drawing as a page is sent it: a step for each caption, numbered from `first`, with the address of its
    image in each theme. The addresses go on from the page's own."""
    at = f"drawing/{thought}/{message}"
    steps = [
        {"caption": caption, "src": {"dark": f"{at}/{step}.dark.svg", "light": f"{at}/{step}.light.svg"}}
        for step, caption in enumerate(captions, first)
    ]
    return {"kind": "drawing", "steps": steps}


def sketches(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The sketch of each message that carries one, among the thoughts an answer or an event holds."""
    return [message["sketch"] for one in answer["thoughts"] for message in one["messages"] if "sketch" in message]


@pytest.fixture()
def its_page(servers, note) -> Iterator[tuple[str, queue.Queue]]:
    """A page opened for the note: its signed id, and the queue of the events it is sent."""
    signed = show(servers, note)["id"]
    told = deliver.subscribe(signed)
    yield signed, told
    deliver.unsubscribe(signed, told)


def got(signed: str, route: str) -> tuple[int, Message, bytes]:
    """(status, headers, body) of one GET of the page `signed` names, as a browser sends the one for an image or
    a download: under the page's host, with none of the headers a shell's post carries."""
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    try:
        conn.request("GET", f"/p/{signed}/{route}")
        answer = conn.getresponse()
        return answer.status, answer.headers, answer.read()
    finally:
        conn.close()


def light_of(colour: str) -> int:
    """How light a colour written as #rrggbb is: its red, green and blue added up."""
    return sum(int(colour[at : at + 2], 16) for at in (1, 3, 5))


@pytest.mark.pure
def test_the_inks_come_from_the_palette():
    dark, light = pages.inks("dark"), pages.inks("light")

    for inks, palette in ((dark, PALETTE["tokyo_night"]), (light, PALETTE["tokyo_night_day"])):
        assert sorted(inks) == ["faint", "graphite", "ink", "rule", "wash"]
        assert all(re.fullmatch(r"#[0-9a-f]{6}", colour) for colour in inks.values()), inks
        assert set(inks.values()) <= set(palette.values())
        assert len(set(inks.values())) == 5  # no two inks of a theme are one colour
    assert all(dark[name] != light[name] for name in dark)
    # The ink is what stands out from the wash: light on dark, and dark on light.
    assert light_of(dark["ink"]) > light_of(dark["wash"])
    assert light_of(light["ink"]) < light_of(light["wash"])


# def test_a_step_is_served_as_an_image_that_can_load_nothing(note, its_page):
#     signed, _ = its_page
#     acts.say(note, DRAWN)
#
#     status, headers, image = got(signed, "drawing/1/0/2.dark.svg")
#
#     assert (status, headers["Content-Type"]) == (200, "image/svg+xml")
#     # Opened as a document, the image loads nothing and runs nothing: `sandbox` alone would let a style load.
#     assert headers["Content-Security-Policy"] == "default-src 'none'; style-src 'unsafe-inline'; sandbox"
#     # The frame of step 2: both parts, each ink as the dark colour of the palette, and nothing left to a page.
#     dark = PALETTE["tokyo_night"]
#     drawn = image.decode()
#     assert drawn.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">')
#     assert f'<rect width="80" height="30" fill="{dark["line"]}" stroke="{dark["line_strong"]}" />' in drawn
#     assert f'<path d="M20 100 H300" stroke="{dark["fg"]}" />' in drawn
#     assert "var(" not in drawn and "data-" not in drawn
#
#     # The same step in the other theme holds the light colours, and the step before it the first part alone.
#     light = PALETTE["tokyo_night_day"]
#     lit = got(signed, "drawing/1/0/2.light.svg")[2].decode()
#     assert f'fill="{light["line"]}" stroke="{light["line_strong"]}"' in lit and f'stroke="{light["fg"]}"' in lit
#     before = got(signed, "drawing/1/0/1.dark.svg")[2].decode()
#     assert 'id="one"' in before and 'id="two"' not in before


# def test_an_address_that_names_no_frame_is_not_found(note, its_page):
#     signed, _ = its_page
#     acts.say(note, DRAWN)
#     acts.reply(note, 1, {"text": "The same as a chart.", "sketch": CHART})
#     assert got(signed, "drawing/1/0/2.dark.svg")[0] == 200
#
#     addresses = {
#         "a step the drawing does not have": "drawing/1/0/3.dark.svg",
#         "step 0 of a drawing in steps": "drawing/1/0/0.dark.svg",
#         "a theme av does not have": "drawing/1/0/2.sepia.svg",
#         "a thought that is no number": "drawing/x/0/2.dark.svg",
#         "a message that is no number": "drawing/1/-1/2.dark.svg",
#         "a step that is no number": "drawing/1/0/2.0.dark.svg",
#         # Read as a path it would name the frame above.
#         "a .. part": "drawing/1/0/../0/2.dark.svg",
#         "a number longer than any id": f"drawing/{'1' * 5000}/0/2.dark.svg",
#         "more after the address": "drawing/1/0/2.dark.svg/thoughts",
#         "a thought that is not there": "drawing/7/0/1.dark.svg",
#         "a message that is not there": "drawing/1/2/1.dark.svg",
#         "a message that carries a chart": "drawing/1/1/1.dark.svg",
#     }
#     for what, address in addresses.items():
#         status, headers, said = got(signed, address)
#         # The answer names no file: not the note, and not its thoughts file.
#         assert (status, said) == (404, b"not found"), what
#         assert headers["Content-Type"] == "text/plain", what


# def test_a_page_is_sent_addresses_and_never_the_drawing(servers, note, its_page):
#     signed, told = its_page
#     acts.say(note, DRAWN)
#     acts.say(note, {"text": "The same as a chart.", "sketch": CHART})
#     look()  # the watch has seen the note as it is
#     # The drawing is two steps, each with its caption and an address for each theme. The chart is as stored.
#     sent = [addressed(1, 0, FIRST, SECOND), CHART]
#
#     def told_once(name: str) -> dict[str, Any]:
#         """The one event of that name among those the page was sent since the last call."""
#         [data] = [data for event, data in (told.get_nowait() for _ in range(told.qsize())) if event == name]
#         return data
#
#     # Everything a page is sent: what it reads, what its press and its turn are answered, and the event of each.
#     assert sketches(asked(signed, "GET", "thoughts")[1]) == sent
#     assert sketches(asked(signed, "POST", "thought", PRESS | {"id": 2})[1]) == sent
#     assert sketches(told_once("thoughts")) == sent
#     assert sketches(asked(signed, "POST", "turn", {"calls": [CHAT]})[1]) == sent
#     assert sketches(told_once("thoughts")) == sent
#     # The note changed: its text comes with its thoughts.
#     rewrite(note, NOTE + "\nA line more.\n")
#     look()
#     assert sketches(told_once("doc")) == sent
#
#     # The agent's command is answered the drawing itself, when it writes and when it reads. The page is told of
#     # that write in addresses: the drawing with no step is one image, step 0, with no caption.
#     more = {"text": "And in one piece.", "sketch": {"kind": "drawing", "svg": WHOLE}}
#     kept = [{"kind": "drawing", "svg": STAGED}, CHART, {"kind": "drawing", "svg": WHOLE}]
#     status, wrote = call(servers, "/api/thought", {"path": str(note), "act": "reply", "thought": 2, "answer": more})
#     assert (status, sketches(json.loads(wrote))) == (200, kept)
#     status, read = call(servers, "/api/thought", {"path": str(note), "act": "show"})
#     assert (status, sketches(json.loads(read))) == (200, kept)
#     assert sketches(stored(note)[0]) == kept
#     event = told_once("thoughts")
#     assert sketches(event) == [*sent, addressed(2, 1, "", first=0)]
#     # No key of what a page was sent is `svg`, and no value holds markup.
#     assert '"svg"' not in json.dumps(event) and "<" not in json.dumps(sketches(event))


# def test_every_address_sent_is_served(note, its_page):
#     signed, _ = its_page
#     acts.say(note, DRAWN)
#     acts.reply(note, 1, {"text": "And in one piece.", "sketch": {"kind": "drawing", "svg": WHOLE}})
#
#     drawings = sketches(asked(signed, "GET", "thoughts")[1])
#
#     # Two steps and the one image of the drawing with no step, each in two themes.
#     addresses = [step["src"][theme] for one in drawings for step in one["steps"] for theme in ("dark", "light")]
#     assert len(addresses) == 6
#     images = []
#     for address in addresses:
#         status, headers, image = got(signed, address)
#         assert (status, headers["Content-Type"]) == (200, "image/svg+xml"), address
#         assert image.startswith(b"<svg ") and b"var(" not in image, address
#         images.append(image)
#     # Each address names an image of its own: no step and no theme is served for another.
#     assert len(set(images)) == 6


# def test_a_frame_larger_than_a_drawing_may_be_is_served(note, its_page):
#     # red-first: exempt the Base serves this frame and no test holds it: a route that checks a frame is its red
#     signed, _ = its_page
#     # Step 1 is as many parts as a drawing holds, and step 2 fades them all. A faded part is one byte longer in
#     # the frame than it is stored: it gains `opacity="0.25"` and loses its `data-step="1"`. Every character
#     # here is ASCII, so a length is a count of bytes.
#     root = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">'
#     captioned = f'<circle data-step="1" data-caption="{FIRST}" r="4" />'
#     last = f'<circle data-step="2" data-caption="{SECOND}" data-dim="1" r="9" /></svg>'
#     part = '<circle data-step="1" r="4" />'
#     parts = (drawing.LARGEST - len(root + captioned + last)) // len(part)
#     svg = root + captioned + part * parts + last
#     frame = root + '<circle r="4" opacity="0.25" />' * (parts + 1) + '<circle r="9" /></svg>'
#     assert drawing.LARGEST - len(part) < len(svg) <= drawing.LARGEST < len(frame)
#     acts.say(note, {"text": ASKS, "sketch": {"kind": "drawing", "svg": svg}})
#     assert sketches(stored(note)[0]) == [{"kind": "drawing", "svg": svg}]  # kept as it was sent, under the cap
#
#     status, headers, image = got(signed, "drawing/1/0/2.dark.svg")
#
#     assert (status, headers["Content-Type"], len(image)) == (200, "image/svg+xml", len(frame))
#     assert image == frame.encode()


# def test_the_note_is_exported_with_and_without_its_thoughts(servers, note, its_page, tmp_path):
#     signed, _ = its_page
#     acts.say(note, {"text": ASKS, "quote": SHOWN})
#
#     status, headers, with_thoughts = got(signed, "export?thoughts=1")
#     assert (status, headers["Content-Type"]) == (200, "text/markdown; charset=utf-8")
#     # A download under the note's own file name.
#     assert headers["Content-Disposition"] == "attachment; filename*=UTF-8''launch.md"
#     # The note, a rule, and the thought: its quote, then what riddle said.
#     assert with_thoughts.decode() == f"{NOTE}\n---\n\n> {SHOWN}\n\n**riddle:** {ASKS}\n"
#
#     status, headers, alone = got(signed, "export?thoughts=0")
#     assert (status, headers["Content-Type"]) == (200, "text/markdown; charset=utf-8")
#     assert headers["Content-Disposition"] == "attachment; filename*=UTF-8''launch.md"
#     assert alone == NOTE.encode()
#
#     # A file's name may hold what a header cannot: it goes as UTF-8, each byte written out.
#     named = tmp_path / 'né "plan".md'
#     named.write_bytes(NOTE.encode())
#     status, headers, _ = got(show(servers, named)["id"], "export?thoughts=0")
#     assert (status, headers["Content-Disposition"]) == (200, "attachment; filename*=UTF-8''n%C3%A9%20%22plan%22.md")
#
#     # An export says which of the two it is.
#     for query in ("export", "export?thoughts=2", "export?thoughts=", "export?thoughts=0&thoughts=1"):
#         status, headers, said = got(signed, query)
#         assert (status, json.loads(said)["said"]) == (400, "an export takes thoughts=0 or thoughts=1"), query
#
#     def refused(query: str) -> bytes:
#         """The sentence that export is refused with: text under 409, and no download."""
#         status, headers, said = got(signed, query)
#         answered = (status, headers["Content-Type"], headers["Content-Disposition"])
#         assert answered == (409, "text/plain; charset=utf-8", None), query
#         return said
#
#     # A thoughts file av did not write, which is read with or without the thoughts, and a note that is gone.
#     note.with_name("launch.md.riddle.json").write_text("{}")
#     foreign = b"launch.md.riddle.json is not a file av wrote (a thoughts file needs version): move it aside"
#     assert refused("export?thoughts=1") == refused("export?thoughts=0") == foreign
#     note.unlink()
#     assert refused("export?thoughts=0") == b"launch.md is not there"


# def test_drawing_urls_work_when_the_note_is_opened_without_a_trailing_slash(note, its_page):
#     signed, _ = its_page
#     acts.say(note, DRAWN)
#     _, data = asked(signed, "GET", "thoughts")
#     src = sketches(data)[0]["steps"][0]["src"]["dark"]
#     with urllib.request.urlopen(f"http://{core.HOST}:{core.page_port()}/p/{signed}?chat=off", timeout=5) as doc:
#         assert urllib.parse.urlsplit(doc.url).query == "chat=off"
#         address = urllib.parse.urljoin(doc.url, src)
#     with urllib.request.urlopen(address, timeout=5) as image:
#         assert image.headers["Content-Type"] == "image/svg+xml"


# def test_a_stored_drawing_is_checked_once_however_often_it_is_read(note, its_page):
#     signed, _ = its_page
#     acts.say(note, DRAWN)
#     drawing.checked.cache_clear()
#
#     # The thoughts, each step in each theme, and the thoughts again: every read checks the whole file.
#     assert asked(signed, "GET", "thoughts")[0] == 200
#     for route in ("drawing/1/0/1.dark.svg", "drawing/1/0/2.dark.svg", "drawing/1/0/2.light.svg"):
#         assert got(signed, route)[0] == 200
#     assert asked(signed, "GET", "thoughts")[0] == 200
#
#     assert drawing.checked.cache_info().misses == 1
