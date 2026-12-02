"""beads.py's steps, on the tracker in fake_beads.py and, in the last test, on the installed `bd`.

Each test asks what the tracker holds after a step and whether the step said it happened, never
which arguments `bd` got: the last test is what holds the fake, and so the arguments, to the real `bd`.
"""

import importlib
import json
import subprocess
import sys
from datetime import UTC, datetime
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




