"""What the server sends a page and what the page's client reads, held equal: event names, the keys of a
thread snapshot, the kinds of entry, and the statuses the styles colour. Each is a literal on both sides, and
a rename on one side alone fails in silence in the browser. Pure: the client is read as text."""

import re
from pathlib import Path

import pytest
from avlib import deliver, pages, threads

pytestmark = pytest.mark.pure

_CLIENT = Path(__file__).resolve().parents[2] / "av/client"
# Every module the shell loads, not just its entry: a status literal that moves into shell/ is still
# held to the server's vocabulary.
SHELL = "\n".join(p.read_text() for p in [_CLIENT / "shell.js", *sorted((_CLIENT / "shell").glob("*.js"))])  # scan-ok: the shell's whole module set is what the contract holds
OWN = {"open", "error"}  # the stream's own events, which no server names


def test_the_page_listens_for_every_event_the_server_sends_and_no_other():
    assert set(re.findall(r'\bes\.addEventListener\("([\w-]+)"', SHELL)) - OWN == set(deliver.EVENTS)
    with pytest.raises(ValueError, match="no page listens for renamed"):
        deliver.publish("any page", "renamed", {})


def test_the_page_reads_only_keys_a_thread_snapshot_holds(tmp_path):
    sent = set(deliver.thread_snapshot(str(tmp_path / "note.md"))) | {"replay"}  # the stream's first snapshot says so
    assert set(re.findall(r"\bsnap\.(\w+)", SHELL)) <= sent



def test_the_page_shows_every_kind_of_entry_a_thread_holds(tmp_path):
    thread = threads.Thread(str(tmp_path / "note.md"))
    request = thread.add_request("chat", "hello")
    thread.phase([request.id], "done")
    assert {entry["type"] for entry in thread.entries} == set(threads.ENTRIES)
    assert set(re.findall(r'\be\.type === "(\w+)"', SHELL)) == set(threads.ENTRIES)



def test_a_request_has_only_the_statuses_the_page_knows(tmp_path):
    thread = threads.Thread(str(tmp_path / "note.md"))
    request = thread.add_request("chat", "hello")
    seen = {request.status}
    thread.mark_delivered([request.id])
    seen.add(request.status)
    for phase in threads.PHASES:
        thread.phase([request.id], phase)
        seen.add(request.status)
    thread.phase([request.id], "start")
    thread.interrupt_working()
    assert seen | {request.status} == set(threads.STATUSES)
    # A status the styles colour or the client spells out is one a request can have.
    assert set(re.findall(r"\.av-tag\.av-([\w-]+)", pages.doc_page("a doc", "", "signed", pages.ShellOpts()))) <= set(threads.STATUSES)
    assert set(re.findall(r'(?:\bst|\.status) === "([\w-]+)"', SHELL)) <= set(threads.STATUSES)

