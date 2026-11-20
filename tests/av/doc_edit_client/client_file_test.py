"""The `file` slice: the file as the server last said it and the revision the shell has drawn.
An arrival of the revision the page already holds is the same state object; any other replaces
the arrival's fields in one step. `vscodeLink` names the path with each part percent-encoded,
and `textAt` reads a block's text as the file's lines, here counted against cmark-gfm's own."""

import re
import shutil

import pytest
from avlib import edit, render

# The state is a literal of the four slices; each answer is the reducer's next `file`, and `same`
# says it is the very object the reducer was handed.
ARRIVAL = """
const { actions, reducer } = await load("state/file.js");
return given.map(({ file, arrival }) => {
  const state = { file, mode: { name: "none" }, block: null, notice: null };
  const next = reducer(state, actions.fileArrived(arrival));
  return { same: next === state.file, file: next };
});
"""

LINK = """
const { vscodeLink } = await load("state/file.js");
return given.map(({ file, line }) =>
  vscodeLink({ file, mode: { name: "none" }, block: null, notice: null }, line));
"""

TEXT_AT = """
const { textAt } = await load("state/file.js");
return given.map(({ file, lines }) =>
  textAt({ file, mode: { name: "none" }, block: null, notice: null }, lines));
"""

HELD = {
    "path": "/tmp/plan.md",
    "name": "plan.md",
    "text": "a\nb\n",
    "rev": "r1",
    "drawn": "r1",
    "editable": True,
    "why": "",
}

BEHIND = "This page is behind the file. Reload it."
EMPTY = "This file is empty: there is no block to edit."


def test_an_arrival_with_the_revision_already_held_changes_nothing(run_node):
    answers = run_node(
        ARRIVAL,
        [
            # A doc event for the revision the page holds: not one field of it lands.
            {"file": HELD, "arrival": {"text": "a\nb\nc\n", "rev": "r1", "editable": True, "why": "", "drawn": "r1"}},
            # A source answer of the same revision: its path is not taken either.
            {
                "file": HELD,
                "arrival": {
                    "path": "/elsewhere/other.md",
                    "text": "x\n",
                    "rev": "r1",
                    "editable": False,
                    "why": "read-only on disk",
                    "drawn": "r1",
                },
            },
            # The revision alone decides, whatever the arrival's other fields say.
            {
                "file": {**HELD, "rev": "r2", "drawn": "r9", "editable": False, "why": "read-only on disk"},
                "arrival": {"text": "x\n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"},
            },
        ],
    )
    assert [answer["same"] for answer in answers] == [True, True, True]
    assert [answer["file"] for answer in answers] == [
        HELD,
        HELD,
        {**HELD, "rev": "r2", "drawn": "r9", "editable": False, "why": "read-only on disk"},
    ]


def test_text_and_revision_are_replaced_together(run_node):
    answers = run_node(
        ARRIVAL,
        [
            # A doc event: the arrival's fields land in one new object and the path stays.
            {"file": HELD, "arrival": {"text": "a\nb\nc\n", "rev": "r2", "editable": True, "why": "", "drawn": "r2"}},
            # A source answer brings the path, and the name is its last part.
            {
                "file": HELD,
                "arrival": {
                    "path": "/tmp/notes/todo.md",
                    "text": "x\n",
                    "rev": "r2",
                    "editable": True,
                    "why": "",
                    "drawn": "r2",
                },
            },
            # The server's reason stands in the state as it was sent.
            {
                "file": HELD,
                "arrival": {"text": None, "rev": "r2", "editable": False, "why": "not UTF-8", "drawn": "r2"},
            },
            # A file of white space alone is no file to edit, whatever the server said.
            {"file": HELD, "arrival": {"text": " \n\t\n", "rev": "r2", "editable": True, "why": "", "drawn": "r2"}},
        ],
    )
    assert [answer["same"] for answer in answers] == [False, False, False, False]
    assert [answer["file"] for answer in answers] == [
        {**HELD, "text": "a\nb\nc\n", "rev": "r2", "drawn": "r2"},
        {**HELD, "path": "/tmp/notes/todo.md", "name": "todo.md", "text": "x\n", "rev": "r2", "drawn": "r2"},
        {**HELD, "text": None, "rev": "r2", "drawn": "r2", "editable": False, "why": "not UTF-8"},
        {**HELD, "text": " \n\t\n", "rev": "r2", "drawn": "r2", "editable": False, "why": EMPTY},
    ]


def test_a_page_behind_its_file_reads_as_not_editable(run_node):
    answers = run_node(
        ARRIVAL,
        [
            # The shell has not drawn the revision the arrival carries.
            {"file": HELD, "arrival": {"text": "a\n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"}},
            # Behind wins over the server's reason: a reload is what brings it into view.
            {
                "file": HELD,
                "arrival": {"text": None, "rev": "r2", "editable": False, "why": "gone from disk", "drawn": "r1"},
            },
            # Behind wins over an empty file too.
            {"file": HELD, "arrival": {"text": "  \n", "rev": "r2", "editable": True, "why": "", "drawn": "r1"}},
        ],
    )
    assert [answer["file"]["editable"] for answer in answers] == [False, False, False]
    assert [answer["file"]["why"] for answer in answers] == [BEHIND, BEHIND, BEHIND]
    assert [answer["file"]["drawn"] for answer in answers] == ["r1", "r1", "r1"]


def test_the_vs_code_link_names_the_files_path_and_the_line(run_node):
    links = run_node(
        LINK,
        [
            {"file": {**HELD, "path": "/tmp/a b/é/100%#?.md"}, "line": 1},
            {"file": {**HELD, "path": "/tmp/a b/é/100%#?.md"}, "line": 120},
            {"file": {**HELD, "path": "/\u7a7a\u95f4/🎉 notes/plan.md"}, "line": 1},
            {"file": {**HELD, "path": None}, "line": 3},
        ],
    )
    assert links == [
        "vscode://file/tmp/a%20b/%C3%A9/100%25%23%3F.md:1",
        "vscode://file/tmp/a%20b/%C3%A9/100%25%23%3F.md:120",
        "vscode://file/%E7%A9%BA%E9%97%B4/%F0%9F%8E%89%20notes/plan.md:1",
        None,
    ]


def test_the_server_the_client_and_the_renderer_count_the_same_lines(run_node, tmp_path):
    # A line that holds a separator cmark-gfm does not end lines on is one line for all three;
    # a lone CR ends one. Each case is a paragraph of its own so the render names its lines.
    if not shutil.which("cmark-gfm"):
        pytest.skip("missing: cmark-gfm")
    paras = [
        "ls \u2028 one",
        "ps \u2029 two",
        "nel \u0085 three",
        "ff \x0c four",
        "vt \x0b five",
        "cr six\rafter",
    ]
    doc = tmp_path / "doc.md"
    doc.write_bytes(("\n\n".join(paras) + "\n").encode())
    text = edit.read(doc)["text"]
    assert text == "\n\n".join([*paras[:-1], "cr six\nafter"]) + "\n"
    # The lines each rendered block stands on, as cmark-gfm counts them.
    spans = [
        (int(first), int(last))
        for first, last in re.findall(r'data-sourcepos="(\d+):\d+-(\d+):\d+"', render.render_markdown(doc))
    ]
    assert spans == [(1, 1), (3, 3), (5, 5), (7, 7), (9, 9), (11, 12)]
    found = run_node(
        TEXT_AT,
        [
            {"file": {**HELD, "text": text}, "lines": f"{first}" if first == last else f"{first}-{last}"}
            for first, last in spans
        ]
        + [{"file": {**HELD, "text": text}, "lines": "13"}],
    )
    assert found == [*paras[:-1], "cr six\nafter", ""]
