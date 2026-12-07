"""riddle/setup.py: whether a note is a riddle note, what its riddle: block says, and its front
matter with one key set. Pure."""


import dataclasses

import pytest
from avlib import core, edit
from avlib.riddle import checks, setup
from avlib.routes import doc_edit

pytestmark = pytest.mark.pure

NOTE = b"""---
title: Search rewrite
riddle:
  goal: Decide by Friday whether to ship
  persona: engineer
---

# Search rewrite

p50 latency dropped from 180 ms to 120 ms.
"""
NOTE_FRONT = "---\ntitle: Search rewrite\nriddle:\n  goal: Decide by Friday whether to ship\n  persona: engineer\n---"


def read(note: bytes) -> setup.Setup:
    """The setup of a note that is a riddle note."""
    found = setup.read(note)
    assert found is not None
    return found


def test_a_note_is_a_riddle_note_by_its_front_matter_key():
    assert setup.is_riddle(NOTE) is True
    others = {
        "no front matter": b"# Search rewrite\n\nA riddle: what did p99 do?\n",
        "front matter with no such key": b"---\ntitle: Search rewrite\n---\n\nText.\n",
        "a key that only starts the same": b"---\nriddles: three\n---\n\nText.\n",
        "the key only in the body": b"---\ntitle: Search rewrite\n---\n\nriddle:\n  goal: Decide\n",
        "the key under another key": b"---\nplugins:\n  riddle:\n    goal: Decide\n---\n\nText.\n",
    }
    for what, note in others.items():
        assert setup.is_riddle(note) is False, what
        assert setup.read(note) is None, what


def test_a_note_that_is_not_utf8_text_is_no_riddle_note():
    # Every act refuses such a note, so no page lays it out as one and no delivery asks for a thought on it.
    assert setup.is_riddle(b"---\nriddle:\n  goal: caf\xe9\n---\n") is False



def test_read_gives_the_values_and_the_front_matter():
    front = (
        "---\n"
        "title: Search rewrite\n"
        "riddle:\n"
        "  goal: Decide by Friday whether to ship\n"
        '  tell: "Say \\"no\\" plainly: a\\\\b is a path"\n'
        "  persona: engineer\n"
        "  voice: 'blunt, but it''s fair'\n"
        "---"
    )
    found = read((front + "\n\n# Search rewrite\n").encode())
    assert found == setup.Setup(
        values={
            "goal": "Decide by Friday whether to ship",
            "tell": 'Say "no" plainly: a\\b is a path',
            "persona": "engineer",
            "voice": "blunt, but it's fair",
        },
        editable=True,
        why="",
        lines="1-8",
        front=front,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        found.lines = "1-2"  # type: ignore[misc]
    # Bytes that are not UTF-8 do not stop a read.
    assert read(b"---\nriddle:\n  goal: caf\xe9\n---\n").values == {"goal": "caf\ufffd"}



def test_a_block_that_is_not_plain_reads_as_not_editable():
    shape = "a setup line is not two spaces, a key, a colon and a one-line value"
    in_the_way = {
        "riddle: {goal: Decide by Friday}\n": "something follows riddle: on its line",
        "riddle: # the setup\n": "something follows riddle: on its line",
        "riddle:\n  goal:\n    by: Friday\n": "a setup line is indented deeper than two spaces",
        "riddle:\n  - Decide by Friday\n": "a setup line is a list item",
        "riddle:\n- Decide by Friday\n": "a setup line is a list item",
        "riddle:\n  goal: |\n    Decide by Friday\n": "a setup value is a block scalar (| or >)",
        "riddle:\n  goal: >-\n    Decide by Friday\n": "a setup value is a block scalar (| or >)",
        "riddle:\n  goal: Decide # by Friday\n": "a comment follows a setup value",
        'riddle:\n  goal: "Decide" # by Friday\n': "a comment follows a setup value",
        # Whatever else YAML allows is not the plain shape either: a quote left open, an escape that is not
        # a quote or a backslash, words after a closing quote, another indent, no space after the colon, and
        # a key in quotes, which would be the same key as one set without them.
        'riddle:\n  goal: "Decide by\n': shape,
        'riddle:\n  goal: "Decide\\nby Friday"\n': shape,
        "riddle:\n  goal: 'Decide' by Friday\n": shape,
        "riddle:\n goal: Decide by Friday\n": shape,
        "riddle:\n\tgoal: Decide by Friday\n": shape,
        "riddle:\n  goal:Decide\n": shape,
        'riddle:\n  "goal": Decide\n': shape,
    }
    for block, why in in_the_way.items():
        found = read(f"---\n{block}  persona: engineer\n---\n\nText.\n".encode())
        assert (found.editable, found.why) == (False, why), block
    # What the plain lines say is still read, so the page can show it.
    half = read(b"---\nriddle:\n  goal: Decide # by Friday\n  persona: engineer\n---\n")
    assert half.values == {"persona": "engineer"}



@pytest.mark.parametrize("body", [
    "riddle:\n  goal: first\n  goal: second",
    "riddle:\n  goal: first\nriddle:\n  goal: second",
])
def test_ambiguous_setup_must_be_edited_in_the_note(body: str) -> None:
    found = read(f"---\n{body}\n---".encode())
    assert not found.editable
    with pytest.raises(checks.Refused):
        setup.with_key(found.front, "goal", "")



def test_setting_a_key_changes_only_its_line():
    before = [
        "---",
        "title: Search rewrite",
        "riddle:",
        "  # what the note is for",
        "  goal: Decide by Friday whether to ship",
        "",
        '  tell: "one line\u2028and still that line"',
        "# who reads it",
        "  persona:   'engineer'",
        "tags: [search, latency]",
        "---",
    ]
    after = setup.with_key("\n".join(before), "persona", "skeptic").split("\n")
    assert after[8] == "  persona: skeptic"
    assert after[:8] + after[9:] == before[:8] + before[9:]



def test_a_new_key_joins_the_block_and_an_empty_value_leaves_it():
    front = "---\ntitle: Search rewrite\nriddle:\n  persona: engineer\n  # voice: blunt\n\ntags: [search]\n---"
    added = setup.with_key(front, "goal", "Decide by Friday")
    assert added == (
        "---\ntitle: Search rewrite\nriddle:\n  persona: engineer\n  # voice: blunt\n"
        "  goal: Decide by Friday\n\ntags: [search]\n---"
    )
    assert setup.with_key("---\nriddle:\n---", "goal", "Decide") == "---\nriddle:\n  goal: Decide\n---"
    assert setup.with_key(added, "goal", "") == front
    assert setup.with_key(front, "voice", "") == front



def test_any_one_line_value_survives_the_round_trip():
    values = [
        "Decide: ship or wait",
        "ship #1 first",
        """say "no", and don't soften it""",
        "a\\b is a path, and so is c\\",
        "[draft] decide by Friday",
        "ends with a space ",
        "café reviewer",
        "a tab\there and a line\u2028separator",
        "#",
        "'",
        "| not a block",
        "- not a list",
    ]
    for value in values:
        note = (setup.with_key("---\nriddle:\n  persona: engineer\n---", "tell", value) + "\n\nText.\n").encode()
        found = read(note)
        assert found.values == {"persona": "engineer", "tell": value}, value
        assert (found.editable, found.lines) == (True, "1-5"), value
    # A value of letters, digits, spaces and _ . , ' ( ) / - is written as it is, and any other in double quotes.
    front = "---\nriddle:\n---"
    assert setup.with_key(front, "tell", "Hints only, never the answer (unless I ask).") == (
        "---\nriddle:\n  tell: Hints only, never the answer (unless I ask).\n---"
    )
    assert setup.with_key(front, "tell", 'say "no" to a\\b') == '---\nriddle:\n  tell: "say \\"no\\" to a\\\\b"\n---'
    assert setup.with_key(front, "tell", "café") == '---\nriddle:\n  tell: "café"\n---'
    assert setup.with_key(front, "tell", "(aside)") == '---\nriddle:\n  tell: "(aside)"\n---'



def test_with_key_refuses_what_it_cannot_write():
    front = "---\nriddle:\n  persona: engineer\n---"
    block_scalar = "---\nriddle:\n  goal: |\n    Decide by Friday\n---"
    refused = [
        (front, "colour", "red", "setup has no key colour"),
        (front, "goal", "Decide\nby Friday", "a setup value is one line"),
        (front, "goal", "Decide by Friday\r", "a setup value is one line"),
        (front, "goal", "x" * 501, "a setup value holds at most 500 characters"),
        (front, "goal", "ship \x1b[32mgreen", "a setup value holds a character a YAML reader refuses"),
        (front, "goal", "a form\x0cfeed", "a setup value holds a character a YAML reader refuses"),
        (front, "goal", "half \ud83d of a pair", "a setup value holds a character a YAML reader refuses"),
        (block_scalar, "persona", "skeptic", "a setup value is a block scalar (| or >)"),
        (block_scalar, "goal", "", "a setup value is a block scalar (| or >)"),
        ("---\ntitle: Search rewrite\n---", "goal", "Decide by Friday", "the front matter has no riddle: block"),
    ]
    for given, key, value, sentence in refused:
        with pytest.raises(checks.Refused) as refusal:
            setup.with_key(given, key, value)
        assert str(refusal.value) == sentence, (key, value[:20])
    assert read(block_scalar.encode()).why == "a setup value is a block scalar (| or >)"
    assert setup.with_key(front, "goal", "x" * 500) == f"---\nriddle:\n  persona: engineer\n  goal: {'x' * 500}\n---"



@pytest.mark.parametrize("value", [
    pytest.param("a\x7fb", id="DEL"),
    pytest.param("a\x9bb", id="a C1 control"),
    pytest.param("a\udc00b", id="the low half of a pair"),
    pytest.param("a\ufffeb", id="U+FFFE"),
    pytest.param("a\uffffb", id="U+FFFF"),
])
def test_with_key_refuses_each_kind_of_character_a_yaml_reader_refuses(value):
    # red-first: exempt the check already refuses these; a pattern that took any of them passed its three rows
    with pytest.raises(checks.Refused, match="^a setup value holds a character a YAML reader refuses$"):
        setup.with_key("---\nriddle:\n  persona: engineer\n---", "goal", value)



def test_a_character_above_u_ffff_survives_the_round_trip():
    # red-first: exempt the check already takes these; no test sent one, so a pattern without that range passed
    front = setup.with_key("---\nriddle:\n  persona: engineer\n---", "goal", "ship it \U0001f680")
    assert front == '---\nriddle:\n  persona: engineer\n  goal: "ship it \U0001f680"\n---'
    assert read((front + "\n\nText.\n").encode()).values["goal"] == "ship it \U0001f680"



def test_body_line_is_the_front_matters_last_line():
    assert setup.body_line(NOTE) == 6
    assert (read(NOTE).lines, read(NOTE).front) == ("1-6", NOTE_FRONT)
    assert setup.body_line(b"# Search rewrite\n\nText.\n") == 0
    windows = NOTE.replace(b"\n", b"\r\n")
    assert setup.body_line(windows) == 6
    assert (read(windows).lines, read(windows).front) == ("1-6", NOTE_FRONT)
    # A lone CR ends a line for the renderer, so it does here; a note may end with its front matter.
    assert setup.body_line(b"---\ntitle: Search rewrite\rriddle:\n  goal: Decide\n---\nText.\n") == 5
    assert read(b"---\nriddle:\n---").front == "---\nriddle:\n---"



def test_discovery_creates_block_via_put_block(tmp_path, monkeypatch):
    note = tmp_path / "note.md"
    note.write_text("# Search rewrite\n\nText.\n")
    saved = []
    guards = edit.put_block

    def saving(*given):
        saved.append(given)
        return guards(*given)

    # The doc-save guards are the only write path: every save is seen going through put_block.
    monkeypatch.setattr(doc_edit.edit, "put_block", saving)

    answer = doc_edit.discover(note, edit.read(note)["rev"])

    assert len(saved) == 1
    assert answer["ok"] is True and answer["lines"] == "1-3"
    assert note.read_text() == "---\nriddle:\n---\n# Search rewrite\n\nText.\n"

    # Front matter with no block gets the key before its closing line.
    note.write_text("---\ntitle: Search rewrite\n---\n\nText.\n")
    doc_edit.discover(note, edit.read(note)["rev"])
    assert note.read_text() == "---\ntitle: Search rewrite\nriddle:\n---\n\nText.\n"

    # A note that is already a riddle note is refused, and nothing is written.
    before = note.read_text()
    with pytest.raises(checks.Refused, match="already a riddle note"):
        doc_edit.discover(note, edit.read(note)["rev"])
    assert note.read_text() == before


def test_discovery_preserves_bom_crlf_and_empty_start(tmp_path):
    cases = {
        # The block goes after the byte-order mark and in the file's own line ending.
        "bom": (b"\xef\xbb\xbf# Search rewrite\r\n\r\nText\r\n", b"\xef\xbb\xbf---\r\nriddle:\r\n---\r\n# Search rewrite\r\n\r\nText\r\n"),
        "crlf": (b"# Search rewrite\r\n\r\nText\r\n", b"---\r\nriddle:\r\n---\r\n# Search rewrite\r\n\r\nText\r\n"),
        # An empty file's block is its first content.
        "empty": (b"", b"---\nriddle:\n---\n"),
    }
    for name, (before, after) in cases.items():
        note = tmp_path / f"{name}.md"
        note.write_bytes(before)
        rev = edit.read(note)["rev"]
        doc_edit.discover(note, rev)
        assert note.read_bytes() == after, name
        # The page drew the file as it was: once it moved, the save is refused and writes nothing.
        with pytest.raises(core.Refused, match="changed since the page drew it"):
            doc_edit.discover(note, rev)
        assert note.read_bytes() == after, name


def test_a_byte_order_mark_does_not_hide_the_front_matter(tmp_path):
    bom = b"\xef\xbb\xbf"
    # Read: the block after a byte-order mark is the note's, as it is for any YAML reader.
    marked = bom + b"---\nriddle:\n  goal: Decide by Friday\n---\n\nText.\n"
    assert setup.is_riddle(marked) is True
    assert read(marked).values == {"goal": "Decide by Friday"}
    assert setup.body_line(marked) == 4

    # Write: a marked note with front matter and no block gets one, and keeps exactly one mark.
    note = tmp_path / "marked.md"
    note.write_bytes(bom + b"---\r\ntitle: Search rewrite\r\n---\r\n\r\nText.\r\n")
    doc_edit.discover(note, edit.read(note)["rev"])
    after = note.read_bytes()
    assert after == bom + b"---\r\ntitle: Search rewrite\r\nriddle:\r\n---\r\n\r\nText.\r\n"
    assert after.count(bom) == 1
    assert setup.is_riddle(after) is True


def test_a_setup_key_is_saved_as_its_front_matter_block(tmp_path):
    note = tmp_path / "note.md"
    note.write_text("---\nriddle:\n  goal: Decide by Friday\n---\n\nText.\n")
    rev = edit.read(note)["rev"]

    answer = doc_edit.set_key(note, "persona", "skeptic", rev)

    assert answer["ok"] is True
    assert note.read_text() == "---\nriddle:\n  goal: Decide by Friday\n  persona: skeptic\n---\n\nText.\n"
    # The page is behind now: the next save names the revision it drew, and is refused.
    with pytest.raises(core.Refused, match="changed since the page drew it"):
        doc_edit.set_key(note, "goal", "Ship", rev)

    # A note with no block has no key to set: discovery adds one first.
    note.write_text("---\ntitle: Search rewrite\n---\n\nText.\n")
    with pytest.raises(core.Refused, match="no riddle: block"):
        doc_edit.set_key(note, "goal", "Ship", edit.read(note)["rev"])


def test_a_key_av_does_not_know_is_left_alone():
    front = "---\nriddle:\n  goal: Decide by Friday\n  model:   'opus'\n  persona: engineer\n---"
    found = read(front.encode())
    assert (found.values, found.editable) == ({"goal": "Decide by Friday", "persona": "engineer"}, True)
    assert setup.with_key(front, "eagerness", "often") == (
        "---\nriddle:\n  goal: Decide by Friday\n  model:   'opus'\n  persona: engineer\n  eagerness: often\n---"
    )
    with pytest.raises(checks.Refused, match="^setup has no key model$"):
        setup.with_key(front, "model", "sonnet")

