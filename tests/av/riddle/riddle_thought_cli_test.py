"""`av thought`, the command an agent answers a riddle note with: what it posts to the API and what it says of
the answer, with the post recorded (`server`); then the five verbs against the in-process listeners, which
render with the real cmark-gfm."""

import io
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from avlib.riddle import acts
from riddle_acts_support import ASKS, SHOWN, call, mine, riddles, stored
from riddle_acts_support import thought as holds

import av

# A drawing in the form av keeps one in, so the server stores it as it came.
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">'
    '<path d="M20 100 H300" stroke="var(--ink)" /></svg>'
)


class Server:
    """The API as the command reaches it, with no server started: every post, and what it is answered."""

    def __init__(self) -> None:
        self.posted: list[tuple[str, dict[str, Any]]] = []
        self.answer: dict[str, Any] = {"ok": True, "thoughts": [], "rev": "", "thought": 1}

    def post(self, path: str, body: dict[str, Any], timeout: float = 5) -> dict[str, Any]:
        self.posted.append((path, body))
        return self.answer


@pytest.fixture()
def server(monkeypatch, tmp_path) -> Server:
    """A recorded server, for a command run in tmp_path beside answer.json, the answer to send."""
    recorded = Server()
    # The real one asks /health and, with no answer it likes, starts a server process.
    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "api_post", recorded.post)
    (tmp_path / "answer.json").write_text(json.dumps({"text": ASKS, "quote": SHOWN}))
    monkeypatch.chdir(tmp_path)
    return recorded


def thought(monkeypatch, capsys, *argv: str, stdin: str = "") -> tuple[int, str, str]:
    """Runs `av thought <argv>` to its end: (exit status, stdout, stderr)."""
    monkeypatch.setattr("sys.argv", ["av", "thought", *argv])
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    status: Any = 0
    try:
        av.main()
    except SystemExit as stopped:
        status = stopped.code
    shown = capsys.readouterr()
    return status, shown.out, shown.err


@pytest.mark.pure
def test_say_posts_the_answer_with_its_drawing_and_request(server, tmp_path, monkeypatch, capsys):
    note = str((tmp_path / "launch.md").resolve())
    Path("d.svg").write_text(SVG)

    assert thought(monkeypatch, capsys, "say", "launch.md", "answer.json", "--svg", "d.svg", "--request", "r1")[0] == 0
    drawn = {"text": ASKS, "quote": SHOWN, "sketch": {"kind": "drawing", "svg": SVG}}
    assert server.posted == [("/api/thought", {"path": note, "act": "say", "answer": drawn, "request": "r1"})]

    # `-` is standard input, and with no flag the body names neither a request nor a sketch.
    assert thought(monkeypatch, capsys, "say", "launch.md", "-", stdin='{"text": "And the tail?"}')[0] == 0
    assert server.posted[1:] == [("/api/thought", {"path": note, "act": "say", "answer": {"text": "And the tail?"}})]

    # An answer has one sketch: a drawing for one that has its own is said here, and nothing is posted.
    Path("charted.json").write_text(json.dumps({"text": ASKS, "sketch": {"kind": "chart"}}))
    status, out, err = thought(monkeypatch, capsys, "say", "launch.md", "charted.json", "--svg", "d.svg")
    assert (status, out) == (1, "") and len(server.posted) == 2
    [said] = err.splitlines()
    assert said.startswith("av: ") and "sketch" in said and "--svg" in said
    # So is a file that is not there, and one that holds no JSON object.
    Path("listed.json").write_text("[]")
    for unread in ("gone.json", "listed.json"):
        status, out, err = thought(monkeypatch, capsys, "say", "launch.md", unread)
        assert (status, out) == (1, "") and err.startswith("av: the answer ") and len(err.splitlines()) == 1
    assert len(server.posted) == 2


@pytest.mark.pure
def test_say_many_jsonl_batch(server, monkeypatch, capsys):
    note = str(Path("launch.md").resolve())
    one = {"text": "Faster at the middle?", "quote": SHOWN}
    two = {"text": "And the tail?"}
    lines = "\n".join([json.dumps(one), "", "{not json", json.dumps(two)])
    server.answer = {
        "ok": True, "thoughts": [], "rev": "r1",
        "results": [{"ok": True, "thought": 3}, {"ok": False, "kind": "invalid", "said": "launch.md: no thought 9"}],
    }

    status, out, err = thought(monkeypatch, capsys, "say-many", "launch.md", stdin=lines)

    # One call holds every line that is JSON, in order; the bad ones answer alone.
    assert server.posted == [("/api/thought", {"path": note, "act": "say-many", "answers": [one, two]})]
    assert status == 1
    assert out.splitlines() == ["1: stored in thought 3"]
    assert err.splitlines()[0].startswith("3: av: the answer is not JSON: ")
    assert err.splitlines()[1] == "4: av: launch.md: no thought 9"

    # --check validates and renders the same lines, and files nothing.
    server.posted.clear()
    server.answer = {"ok": True, "thoughts": [], "rev": "r1", "results": [{"ok": True, "thought": 3}]}
    assert thought(monkeypatch, capsys, "say-many", "launch.md", "--check", stdin=json.dumps(two)) == (
        0, "1: would store in thought 3\n", "",
    )
    assert server.posted == [("/api/thought", {"path": note, "act": "check", "answers": [two]})]

    # say takes the lines, the prefix and the request, and checks one answer the same way.
    server.posted.clear()
    server.answer = {"ok": True, "thoughts": [], "rev": "r1", "results": [{"ok": True, "thought": 2}]}
    assert thought(monkeypatch, capsys, "say", "launch.md", "answer.json", "--lines", "8-9", "--prefix", "The new search is ", "--request", "r1", "--check")[0] == 0
    [_, body] = server.posted[0]
    assert body == {
        "path": note, "act": "check", "request": "r1",
        "answers": [{"text": ASKS, "quote": SHOWN, "lines": "8-9", "prefix": "The new search is "}],
    }

    # A check that refuses renders the refusal, files nothing, and exits 1.
    server.posted.clear()
    server.answer = {"ok": True, "thoughts": [], "rev": "r1", "results": [{"ok": False, "kind": "invalid", "said": "launch.md: no thought 9"}]}
    assert thought(monkeypatch, capsys, "say", "launch.md", "answer.json", "--check") == (1, "", "1: av: launch.md: no thought 9\n")
    assert len(server.posted) == 1


@pytest.mark.pure
def test_say_many_answers_a_line_too_deep_to_parse(server, monkeypatch, capsys):
    server.answer = {"ok": True, "thoughts": [], "rev": "r1", "results": [{"ok": True, "thought": 3}]}

    status, out, err = thought(monkeypatch, capsys, "say-many", "launch.md", stdin="[" * 100000 + "\n" + json.dumps({"text": "And the tail?"}))

    assert status == 1
    assert out.splitlines() == ["2: stored in thought 3"]
    assert err.splitlines()[0].startswith("1: av: the answer is not JSON: ")


@pytest.mark.pure
def test_say_many_an_answers_file_it_cannot_read_is_said(server, monkeypatch, capsys):
    Path("answers.jsonl").write_bytes(b"\xff\xfe\n")

    status, out, err = thought(monkeypatch, capsys, "say-many", "launch.md", "answers.jsonl")

    assert (status, out) == (1, "")
    assert err.startswith("av: the answers cannot be read: ") and len(err.splitlines()) == 1
    assert server.posted == []


@pytest.mark.pure
def test_the_command_says_what_the_server_answered(server, monkeypatch, capsys):
    def says(*argv: str) -> tuple[int, str, str]:
        return thought(monkeypatch, capsys, *argv)

    kept = {"thoughts": [{"id": 4, "quote": None, "messages": [{"by": "riddle", "text": ASKS}]}], "rev": "9f"}
    server.answer = {"ok": True, **kept, "thought": 4}
    assert says("say", "launch.md", "answer.json") == (0, "stored in thought 4\n", "")
    server.answer = {"ok": True, **kept, "already": True}
    assert says("say", "launch.md", "answer.json", "--request", "r1") == (0, "already stored\n", "")
    refusal = "launch.md: the quote is not in the note: copy the words from the note"
    server.answer = {"ok": False, "kind": "invalid", "said": refusal}
    assert says("say", "launch.md", "answer.json") == (1, "", f"av: {refusal}\n")

    # Each other verb has a line of its own, and `show` prints the answer.
    server.answer = {"ok": True, **kept}
    assert says("reply", "launch.md", "4", "answer.json") == (0, "stored\n", "")
    assert says("none", "launch.md", "--request", "r1") == (0, "noted\n", "")
    assert says("resolve", "launch.md", "4") == (0, "resolved\n", "")
    status, out, err = says("show", "launch.md")
    assert (status, json.loads(out), err) == (0, server.answer, "") and out.count("\n") == 1
    asked = ("--request", "r1")
    for argv in (("reply", "launch.md", "4", "answer.json", *asked), ("none", "launch.md", *asked)):
        server.answer = {"ok": True, **kept, "already": True}
        assert says(*argv) == (0, "already stored\n", "")
        server.answer = {"ok": False, "kind": "invalid", "said": "launch.md: no waiting request r1"}
        assert says(*argv) == (1, "", "av: launch.md: no waiting request r1\n")



@pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
def test_the_verbs_against_a_running_server(servers, note, monkeypatch, capsys):
    def says(*argv: str) -> tuple[int, str, str]:
        return thought(monkeypatch, capsys, *argv)

    monkeypatch.chdir(note.parent)
    Path("answer.json").write_text(json.dumps({"text": ASKS, "quote": SHOWN}))
    Path("more.json").write_text(json.dumps({"text": "The tail, I would guess."}))
    Path("d.svg").write_text(SVG)

    assert says("say", "launch.md", "answer.json", "--svg", "d.svg") == (0, "stored in thought 1\n", "")
    # My turn, as a page files it: a reply in thought 1 and a chat, each waiting for its answer.
    acts.file_turn(note, [call("reply", "r1", "Which tail?", thought=1), call("chat", "r2", "Anything else?")])
    assert says("reply", "launch.md", "1", "more.json", "--request", "r1") == (0, "stored\n", "")
    assert says("none", "launch.md", "--request", "r2") == (0, "noted\n", "")
    assert says("resolve", "launch.md", "1") == (0, "resolved\n", "")

    kept, rev = stored(note)
    assert kept == {"version": 1, "thoughts": [
        holds(1, SHOWN, "8", "resolved", riddles(ASKS, sketch={"kind": "drawing", "svg": SVG}),
              mine("Which tail?", "r1", "reply"), riddles("The tail, I would guess.", request="r1")),
        holds(2, None, "", "dismissed", mine("Anything else?", "r2", "chat", none=True)),
    ]}
    status, out, err = says("show", "launch.md")
    shown = [{**one, "here": True, "waiting": False} for one in kept["thoughts"]]
    assert (status, json.loads(out), err) == (0, {"ok": True, "thoughts": shown, "rev": rev}, "")

    # An answer sent again, and one the server refuses: neither changes the file.
    assert says("reply", "launch.md", "1", "more.json", "--request", "r1") == (0, "already stored\n", "")
    assert says("reply", "launch.md", "7", "more.json") == (1, "", "av: launch.md: no thought 7\n")
    assert stored(note) == (kept, rev)

