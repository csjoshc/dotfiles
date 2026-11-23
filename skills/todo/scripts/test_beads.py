"""beads.py's steps, on the tracker in fake_beads.py and, in the last test, on the installed `bd`.

Each test asks what the tracker holds after a step and whether the step said it happened, never
which arguments `bd` got: the last test is what holds the fake, and so the arguments, to the real `bd`.
"""

import importlib
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
beads = importlib.import_module("beads")
fake_beads = importlib.import_module("fake_beads")

DAG = ".agent-local/plan/example/task-sequence.md"
TICKET_A, TICKET_B = ".agent-local/tickets/example/a.md", ".agent-local/tickets/example/b.md"
NOON, LATER = "2026-11-16T12:00:00+00:00", "2026-11-16T12:05:00+00:00"


@pytest.fixture
def bd() -> Any:
    return fake_beads.FakeBeads(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))


def held_ticket(bd: Any) -> tuple[str, str]:
    """A plan's epic and one claimed ticket under it: (epic id, ticket id)."""
    epic = beads.epic(bd, DAG, "Example plan").bead
    ticket = beads.ticket(bd, epic, TICKET_A, "Ticket a").bead
    assert beads.claim(bd, ticket).happened
    return epic, ticket


def exported(text: str) -> list[dict]:
    """The beads in what `bd export` prints, which holds other kinds of record too."""
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [r for r in records if r.get("_type", "issue") == "issue"]


def bead(bd: Any, bead_id: str) -> dict:
    return next(b for b in exported(bd.export()) if b["id"] == bead_id)


def parent(b: dict) -> str | None:
    return next((d["depends_on_id"] for d in b.get("dependencies", []) if d["type"] == "parent-child"), None)


@pytest.mark.pure
def test_a_plan_gets_one_epic_however_often_it_is_ensured(bd: Any) -> None:
    # A plan whose path starts with this one's: bd's spec filter is a prefix, and would return it.
    neighbour = beads.epic(bd, DAG + ".old", "Old plan")

    first, second = beads.epic(bd, DAG, "Example plan"), beads.epic(bd, DAG, "Example plan")

    assert first.happened and second.happened
    assert first.bead == second.bead != neighbour.bead
    assert sorted(b["spec_id"] for b in exported(bd.export())) == [DAG, DAG + ".old"]
    assert bead(bd, first.bead)["issue_type"] == "epic"
    # A finished plan keeps its epic: a closed one is found, not replaced.
    assert beads.close(bd, first.bead, "plan merged").happened
    assert beads.epic(bd, DAG, "Example plan").bead == first.bead
    assert len(exported(bd.export())) == 2


@pytest.mark.pure
def test_a_tickets_bead_sits_under_the_epic_and_names_its_file(bd: Any) -> None:
    epic = beads.epic(bd, DAG, "Example plan").bead

    made = beads.ticket(bd, epic, TICKET_A, "Ticket a")

    assert made.happened
    under = [b for b in exported(bd.export()) if parent(b) == epic]
    assert [(b["id"], b["spec_id"], b["title"], b["status"]) for b in under] == [(made.bead, TICKET_A, "Ticket a", "open")]
    assert len(exported(bd.export())) == 2


@pytest.mark.pure
def test_a_claim_by_the_holder_happens_again(bd: Any) -> None:
    epic = beads.epic(bd, DAG, "Example plan").bead
    ticket = beads.ticket(bd, epic, TICKET_A, "Ticket a").bead

    first, second = beads.claim(bd, ticket), beads.claim(bd, ticket)

    assert (first.happened, second.happened) == (True, True)
    assert bead(bd, ticket)["status"] == "in_progress" and bead(bd, ticket)["assignee"]


@pytest.mark.pure
def test_a_noted_and_released_bead_is_open_with_its_note(bd: Any) -> None:
    _, ticket = held_ticket(bd)

    noted, released = beads.note(bd, ticket, "FAILED: the build broke"), beads.release(bd, ticket)

    assert (noted.happened, released.happened) == (True, True)
    after = bead(bd, ticket)
    assert (after["status"], after.get("assignee"), after["notes"]) == ("open", None, "FAILED: the build broke")


@pytest.mark.pure
def test_a_closed_bead_carries_its_reason(bd: Any) -> None:
    _, ticket = held_ticket(bd)

    closed = beads.close(bd, ticket, "landed as 1234abc")

    assert closed.happened
    after = bead(bd, ticket)
    assert (after["status"], after["close_reason"]) == ("closed", "landed as 1234abc")


@pytest.mark.pure
def test_a_reopened_bead_is_open_again_and_keeps_what_it_tracked(bd: Any) -> None:
    epic = beads.epic(bd, DAG, "Example plan").bead
    assert beads.link(bd, epic, 7).happened and beads.close(bd, epic, "every ticket landed").happened

    reopened, again = beads.reopen(bd, epic), beads.reopen(bd, epic)

    assert (reopened.happened, again.happened) == (True, True)
    after = bead(bd, epic)
    assert (after["status"], after["external_ref"]) == ("open", "gh-7")
    assert "closed_at" not in after and "close_reason" not in after
    assert not beads.reopen(bd, "t-9").happened


@pytest.mark.pure
def test_a_linked_pull_request_is_the_beads_external_ref(bd: Any) -> None:
    epic = beads.epic(bd, DAG, "Example plan").bead

    linked = beads.link(bd, epic, 7)

    assert linked.happened
    assert bead(bd, epic)["external_ref"] == "gh-7"


@pytest.mark.pure
def test_each_touch_moves_the_beads_update_time(bd: Any) -> None:
    _, ticket = held_ticket(bd)
    bd.pass_time(minutes=1)
    assert beads.touch(bd, ticket, NOON).happened
    before = bead(bd, ticket)["updated_at"]

    bd.pass_time(minutes=5)
    touched = beads.touch(bd, ticket, LATER)

    assert touched.happened
    after = bead(bd, ticket)
    assert datetime.fromisoformat(after["updated_at"]) - datetime.fromisoformat(before) == timedelta(minutes=5)
    assert after["status"] == "in_progress" and after["assignee"]


def every_step(run: Any) -> dict[str, Any]:
    return {
        "epic": beads.epic(run, DAG, "Example plan"),
        "ticket": beads.ticket(run, "t-1", TICKET_A, "Ticket a"),
        "claim": beads.claim(run, "t-1.1"),
        "depend": beads.depend(run, "t-1.2", "t-1.1"),
        "note": beads.note(run, "t-1.1", "half way"),
        "release": beads.release(run, "t-1.1"),
        "close": beads.close(run, "t-1.1", "landed"),
        "link": beads.link(run, "t-1", 7),
        "reopen": beads.reopen(run, "t-1"),
        "touch": beads.touch(run, "t-1.1", NOON),
    }


def no_bd(*_args: object, **_kwargs: object) -> None:
    raise FileNotFoundError(2, "No such file or directory", "bd")


def slow_bd(argv: list[str], **kwargs: Any) -> None:
    raise subprocess.TimeoutExpired(argv, kwargs["timeout"])


def refusing_bd(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Error: database is locked\n  try again later\n")


@pytest.mark.pure
@pytest.mark.parametrize(
    ("started", "reason"),
    [(no_bd, "bd did not start"), (slow_bd, "bd gave no answer in 15 s"), (refusing_bd, "Error: database is locked")],
)
def test_no_step_raises_when_bd_is_missing_slow_or_refusing(
    started: Callable, reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", started)

    steps = every_step(beads.runner(tmp_path))

    assert len(steps) == 10
    for name, step in steps.items():
        assert not step.happened, name
        assert step.bead == "", name
        assert step.reason.startswith(reason), name
        assert "\n" not in step.reason, name


@pytest.mark.pure
@pytest.mark.parametrize("answer", ["", "not json", '{"id": "t-1"}', "[7]", '[{"status": "open"}]'])
def test_a_look_that_cannot_be_read_did_not_happen(answer: str) -> None:
    seen = beads.look(lambda _args: (True, answer), ["t-1"])

    assert not seen.happened and seen.beads == {} and seen.reason


@pytest.mark.pure
def test_a_look_at_no_bead_asks_nothing() -> None:
    asked: list[list[str]] = []

    def run(args: list[str]) -> tuple[bool, str]:
        asked.append(args)
        return True, "[]"

    seen = beads.look(run, [])

    assert seen.happened and seen.beads == {} and asked == []


@pytest.mark.pure
def test_a_step_bd_refuses_did_not_happen(bd: Any) -> None:
    epic = beads.epic(bd, DAG, "Example plan").bead
    ticket = beads.ticket(bd, epic, TICKET_A, "Ticket a").bead
    before = bd.export()

    closed, released = beads.close(bd, epic, "plan merged"), beads.release(bd, ticket)

    assert (closed.happened, released.happened) == (False, False)
    assert "open child" in closed.reason and "not assigned" in released.reason
    assert bd.export() == before


@pytest.mark.pure
@pytest.mark.parametrize("answer", ["", "Created issue\n", "t-1.1 and more\n", "warning: slow\nt-1.1\n"])
def test_an_answer_with_no_bead_id_is_not_a_bead(answer: str) -> None:
    made = beads.ticket(lambda _args: (True, answer), "t-1", TICKET_A, "Ticket a")

    assert not made.happened
    assert made.bead == ""
    assert made.reason


@pytest.mark.pure
@pytest.mark.parametrize("answer", ["", "not json", '{"id": "t-1"}', '[{"spec_id": "%s"}]' % DAG, "[7]"])
def test_a_plan_whose_epic_cannot_be_looked_up_gets_none(answer: str) -> None:
    """Making an epic when the search for one could not be read would give a plan a second epic."""
    asked: list[list[str]] = []

    def run(args: list[str]) -> tuple[bool, str]:
        asked.append(args)
        return True, answer

    found = beads.epic(run, DAG, "Example plan")

    assert not found.happened and found.bead == "" and found.reason
    assert len(asked) == 1


def ticket_life(run: Any) -> list[bool]:
    """Every step, in the order a plan with two tickets takes them, refusals included: which happened."""
    epic = beads.epic(run, DAG, "Example plan")
    again = beads.epic(run, DAG, "Example plan")
    a, b = beads.ticket(run, epic.bead, TICKET_A, "Ticket a"), beads.ticket(run, epic.bead, TICKET_B, "Ticket b")
    steps = [
        epic, again, a, b,
        beads.depend(run, b.bead, a.bead),
        beads.depend(run, b.bead, a.bead),  # an edge that exists answers the same way
        beads.depend(run, a.bead, "t-9"),   # an unknown blocker
        beads.depend(run, "t-9", b.bead),   # an unknown dependent
        beads.claim(run, a.bead),
        beads.claim(run, a.bead),
        look_at(run, {a.bead: "in_progress", b.bead: "open"}, "t-9", under=epic.bead),  # one the tracker does not hold is left out
        beads.touch(run, a.bead, NOON),
        beads.touch(run, a.bead, LATER),
        beads.note(run, a.bead, "FAILED: the build broke"),
        beads.release(run, a.bead),
        beads.release(run, a.bead),  # no one holds it
        beads.claim(run, a.bead),
        beads.close(run, a.bead, "landed as 1234abc"),
        beads.claim(run, a.bead),  # closed
        beads.link(run, epic.bead, 7),
        beads.close(run, epic.bead, "plan merged"),  # b is still open
        beads.claim(run, b.bead),
        beads.note(run, b.bead, ""),  # a note with no text
        beads.note(run, b.bead, "BLOCKED: waits on a decision"),
        beads.release(run, b.bead),
        beads.close(run, b.bead, "dropped"),
        beads.close(run, epic.bead, "plan merged"),
        beads.reopen(run, epic.bead),
        beads.reopen(run, epic.bead),  # open already
        look_at(run, {a.bead: "closed", b.bead: "closed"}, under=epic.bead),  # a closed bead is seen too
        look_at(run, {epic.bead: "open"}),  # the epic is under nothing, and names the pull request it tracks
        beads.epic(run, DAG, "Example plan"),
    ]  # fmt: skip
    assert again.bead == steps[-1].bead == epic.bead and a.bead != b.bead
    return [step.happened for step in steps]


def look_at(run: Any, statuses: dict[str, str], *unknown: str, under: str = "") -> Any:
    """One look at these beads, held to what the tracker should say of each: its status and the bead
    it is under, and for the plan's epic the pull request it tracks."""
    seen = beads.look(run, [*statuses, *unknown])
    assert {bead: row["status"] for bead, row in seen.beads.items()} == statuses
    assert all(row["id"] == bead and isinstance(row.get("notes", ""), str) for bead, row in seen.beads.items())
    assert {row.get("parent") or "" for row in seen.beads.values()} == {under}
    assert [row.get("external_ref") for row in seen.beads.values()] == (["gh-7"] if not under else [None] * len(statuses))
    return seen


LIFE = [True] * 6 + [False] * 2 + [True] * 7 + [False, True, True, False, True, False, True, False] + [True] * 9


def shown(text: str) -> dict[str, dict]:
    """What a tracker's export says of each bead, by the file it names: all but ids, people and times."""
    all_beads = exported(text)
    spec = {b["id"]: b["spec_id"] for b in all_beads}
    kept = ("title", "issue_type", "status", "notes", "close_reason", "external_ref", "metadata")
    return {
        b["spec_id"]: {"under": spec.get(parent(b) or ""), "held": bool(b.get("assignee")),
                       "waits": sorted(spec.get(d["depends_on_id"], "?") for d in b.get("dependencies", [])
                                       if d["type"] == "blocks"),
                       **{k: b.get(k) for k in kept}}
        for b in all_beads
    }


@pytest.mark.pure
def test_the_fake_tracker_ends_a_tickets_life_as_expected(bd: Any) -> None:
    assert ticket_life(bd) == LIFE
    a = shown(bd.export())[TICKET_A]
    assert a == {
        "under": DAG, "held": True, "waits": [], "title": "Ticket a", "issue_type": "task", "status": "closed",
        "notes": "FAILED: the build broke", "close_reason": "landed as 1234abc", "external_ref": None,
        "metadata": {beads.TOUCHED: LATER},
    }  # fmt: skip


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_the_installed_bd_takes_every_call_as_the_fake_does(tmp_path: Path, bd: Any) -> None:
    def real(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=120)

    assert real("git", "init", "-q", ".").returncode == 0
    assert real("bd", "init", "--skip-agents", "--skip-hooks", "--prefix", "t").returncode == 0

    assert ticket_life(beads.runner(tmp_path)) == LIFE
    assert ticket_life(bd) == LIFE
    assert shown(real("bd", "export").stdout) == shown(bd.export())
