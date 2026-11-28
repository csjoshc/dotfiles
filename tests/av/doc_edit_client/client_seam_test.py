"""`seam` is the client's side of the seam between the shell and a doc page's editor: it hears the
shell's two events on the document it is handed and sends the one back. A draw becomes one arrival
with the text and the revision the shell drew; the Comment toggle is mirrored, and Edit turning on
asks the shell to turn Comment off. The document and the store are fakes the test body makes: a
state the test sets, listeners it calls, `dispatch` that keeps what it was sent, and creators that
answer their own name and arguments."""

import re
import shutil
from pathlib import Path

import pytest
from avlib.routes import doc_edit

BODY = """
const { start } = await load("effects/seam.js");
// A fake document: it keeps the listeners the module asks for, records every event it was sent,
// and fires the events the test's steps name, with the detail they carry.
const doc = {
  heard: {},
  sent: [],
  addEventListener(type, listener) {
    (this.heard[type] ??= []).push(listener);
  },
  dispatchEvent(event) {
    this.sent.push(event.type);
  },
  fire(type, detail) {
    for (const listener of this.heard[type] ?? []) listener(new CustomEvent(type, { detail }));
  },
};
// A fake store: a state the test's steps set, each change told to the listener the module
// subscribed, what it was sent kept in order, and creators that answer name and arguments.
const store = {
  state: given.state,
  listeners: [],
  sent: [],
  getState() { return this.state; },
  subscribe(listener) { this.listeners.push(listener); },
  dispatch(action) { this.sent.push(action); },
  change(state) {
    this.state = state;
    for (const listener of this.listeners) listener();
  },
  actions: {
    fileArrived: (args) => ({ creator: "fileArrived", args }),
    modeMirrored: (on) => ({ creator: "modeMirrored", args: on }),
  },
};
start(store, { document: doc });
for (const step of given.steps) {
  if ("event" in step) doc.fire(step.event, step.detail);
  else store.change(step.state);
}
return { actions: store.sent, events: doc.sent };
"""


def test_the_two_toggles_switch_each_other_off_across_the_seam(run_node):
    answered = run_node(
        BODY,
        {
            "state": {"mode": {"name": "none"}},
            "steps": [
                # Comment is on, said a second time, then off: a repeat of the same value is no
                # change, so the store hears each side of the toggle once.
                {"event": "av:picking", "detail": {"on": True}},
                {"event": "av:picking", "detail": {"on": True}},
                {"event": "av:picking", "detail": {"on": False}},
                # A change that does not turn Edit on sends nothing.
                {"state": {"mode": {"name": "comment"}}},
                # Edit turning on sends the one event; staying on through another change sends
                # no second.
                {"state": {"mode": {"name": "edit"}}},
                {"state": {"mode": {"name": "edit"}}},
            ],
        },
    )
    assert answered == {
        "actions": [
            {"creator": "modeMirrored", "args": True},
            {"creator": "modeMirrored", "args": False},
        ],
        "events": ["av:edit"],
    }


@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_a_draw_becomes_one_arrival_with_the_text_and_the_revision_together(run_node, tmp_path):
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n\nShip it.\n")
    # The detail is a payload as the server writes it for this file, so both sides of the seam
    # hold one set of field names.
    payload, _ = doc_edit.drawn(doc)
    answered = run_node(
        BODY,
        {
            "state": {"mode": {"name": "none"}},
            "steps": [{"event": "av:doc", "detail": payload}],
        },
    )
    assert answered == {
        "actions": [
            {
                "creator": "fileArrived",
                "args": {
                    "text": payload["text"],
                    "rev": payload["rev"],
                    "editable": payload["editable"],
                    "why": payload["why"],
                    "drawn": payload["rev"],
                },
            },
        ],
        "events": [],
    }


def test_the_seam_dispatches_the_arrival_the_box_reduces(run_node):
    # A draw's payload becomes the arrival action in one place: the function the seam exports
    # answers it, the `av:doc` listener dispatches its answer, and the box reduces the same
    # answer ahead of the draw the store then hears.
    detail = {"html": "<p>x</p>", "text": "x\n", "rev": "0" * 64, "editable": True, "why": None}
    answered = run_node(
        """
        const seam = await load("effects/seam.js");
        const heard = {};
        const doc = { addEventListener(type, listener) { heard[type] = listener; } };
        const sent = [];
        const store = {
          actions: { fileArrived: (args) => ({ creator: "fileArrived", args }) },
          getState() { return { mode: { name: "none" } }; },
          subscribe() {},
          dispatch(action) { sent.push(action); },
        };
        seam.start(store, { document: doc });
        heard["av:doc"](new CustomEvent("av:doc", { detail: given }));
        return { sent, answer: seam.arrival(store, given) };
        """,
        detail,
    )
    assert answered["sent"] == [answered["answer"]]
    # The box builds no arrival of its own: it imports the seam's function and reduces its answer.
    box = (
        Path(__file__).resolve().parents[3] / "av/client/edit/views/box.js"
    ).read_text()  # link-ok: the test pins the box's one use of the seam's export, which a source line alone shows
    assert re.search(r'import\s*\{[^}]*\barrival\b[^}]*\}\s*from\s*"../effects/seam\.js"', box)


def test_a_draw_that_lacks_its_revision_or_holds_a_number_for_text_is_no_arrival(run_node):
    answered = run_node(
        BODY,
        {
            "state": {"mode": {"name": "none"}},
            "steps": [
                {"event": "av:doc", "detail": {"html": "<p>x</p>", "text": "x\n", "editable": True, "why": ""}},
                {"event": "av:doc", "detail": {"html": "<p>x</p>", "text": 4, "rev": "0" * 64, "editable": True, "why": ""}},
            ],
        },
    )
    assert answered == {"actions": [], "events": []}
