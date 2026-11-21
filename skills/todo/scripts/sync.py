"""The sync hook: what the tracker still owes the plan after status settles each ticket's bead.

todo.py's settle_beads loads this file by path and calls settle() once, handed the helper module, the
plan's facts, the tracker's runner and what its one look read. Nothing here is imported from todo:
names come through `helper` (projection, bead_warning, new_bead, growth, PLAN_CANCEL, Stage).
One read of the epic's children answers the ticket rules, and one look at the epic itself - which
is also what shows it this plan's - the epic's own; a settle on a tracker that agrees owes no
write, and a step that does not happen warns once for its ticket and is owed again by the next
settle.
"""

import os
from typing import Any

# The close reason a bead leaves when its ticket is taken out of the plan's task sequence.
REMOVED = "removed from the task sequence"
# Where the plan's ticket files live: a child of the epic with any other spec is a stranger's and is left.
TICKETS = ".agent-local/tickets/"


def settle(helper: Any, facts: Any, run: Any, seen: Any) -> None:
    """The tracker's copy of the plan made equal to the tickets', one rule at a time: a bead for every
    live ticket, plan-closed beads opened again, removed tickets' beads closed, titles, kinds, links,
    added marks and epic counts made equal, and the epic open while a live ticket remains."""
    spec = os.path.relpath(facts.dag, facts.primary)
    # The epic is the parent the plan's beads name; with more than one there is no one epic to work from.
    epics = {held["parent"] for held in seen.beads.values() if held.get("parent")}
    if len(epics) > 1:
        helper.bead_warning(spec, "children", "the plan's beads name more than one parent")
        return
    if not epics:
        return  # a plan that was never dispatched owes nothing
    epic = epics.pop()
    steps = helper.projection()
    got = steps.children(run, epic)
    if not got.happened:
        helper.bead_warning(spec, "children", got.reason)
        return
    held = got.beads
    # The rules work on this plan's epic alone, which is the one whose spec is this plan's task
    # sequence: tickets recut from another plan can name that plan's beads and epic, and none of
    # them is this settle's to move. The same look later answers the epic's own rules.
    seen_epic = steps.look(run, [epic])
    if not seen_epic.happened:
        helper.bead_warning(spec, "look", seen_epic.reason)
        return
    held_epic = seen_epic.beads.get(epic)
    if held_epic is None or str(held_epic.get("spec_id", "")) != spec:
        helper.bead_warning(spec, "epic", "the beads' parent is not this plan's epic")
        return
    made = _new_beads(helper, facts, run, epic, held)
    bead_of = {ticket.id: ticket.fields.get("Bead") or made.get(ticket.id)
               for ticket in facts.tickets if not ticket.gate}
    plan = {ticket.id: ticket for ticket in facts.tickets}
    plan_beads = {bead for bead in bead_of.values() if bead in held}
    for ticket in facts.tickets:
        bead = bead_of.get(ticket.id)
        if bead and bead in held:
            _bead_as_ticket(helper, run, ticket, held[bead], plan, bead_of, plan_beads)
    named = {ticket.fields["Bead"] for ticket in facts.tickets if ticket.fields.get("Bead")}
    named.update(made.values())
    specs = {os.path.relpath(ticket.path, facts.primary) for ticket in facts.tickets}
    _close_removed(helper, run, held, named, specs)
    _epic_state(helper, facts, run, epic, held_epic, any(_live(helper, ticket) for ticket in facts.tickets))


def _live(helper: Any, ticket: Any) -> bool:
    """A ticket the plan still moves: not a gate, not complete and not cancelled."""
    return not ticket.gate and ticket.fields.get("Stage") not in (helper.Stage.COMPLETE, helper.Stage.CANCELLED)


def _step(helper: Any, ticket: Any, name: str, did: Any) -> None:
    """One bead step for a ticket, with the verb's one warning line when it did not happen."""
    if not did.happened:
        helper.bead_warning(ticket.id, name, did.reason)


def _new_beads(helper: Any, facts: Any, run: Any, epic: str, held: dict) -> dict[str, str]:
    """A bead under the epic for every live ticket that names none - made before the links rule so a
    new bead can be waited on - with `held` gaining the row the tracker would have printed."""
    made = {}
    for ticket in facts.tickets:
        if not _live(helper, ticket) or ticket.fields.get("Bead"):
            continue
        bead = helper.new_bead(facts, run, epic, ticket)
        if bead:
            made[ticket.id] = bead
            held[bead] = {
                "id": bead, "title": f"{ticket.id}: {ticket.fields.get('title', ticket.id)}",
                "issue_type": "task", "status": "open",
                "spec_id": os.path.relpath(ticket.path, facts.primary), "metadata": {},
                "dependencies": [{"issue_id": bead, "depends_on_id": epic, "type": "parent-child"}],
            }
    return made


def _bead_as_ticket(helper: Any, run: Any, ticket: Any, held: dict, plan: dict, bead_of: dict,
                    plan_beads: set) -> None:
    """One bead of the plan held against its ticket: opened again if the plan closed it (left, with
    one warning, if another hand did), retitled and retyped to the ticket, its `blocks` edges to the
    plan's beads made equal to its Depends-On, and an added ticket's marks written on it."""
    steps = helper.projection()
    if _live(helper, ticket) and held["status"] == "closed":
        if str(held.get("close_reason", "")).startswith(helper.PLAN_CANCEL):
            _step(helper, ticket, "reopen", steps.reopen(run, held["id"]))
        else:
            helper.bead_warning(ticket.id, "reopen", f"another hand closed it: {held.get('close_reason', '')}")
    title = f"{ticket.id}: {ticket.fields.get('title', ticket.id)}"
    if held["title"] != title:
        _step(helper, ticket, "retitle", steps.retitle(run, held["id"], title))
    kind = "spike" if ticket.fields.get("Type") == "spike" else "task"
    if held["issue_type"] != kind:
        _step(helper, ticket, "retype", steps.retype(run, held["id"], kind))
    if ticket.fields.get("Stage") != helper.Stage.CANCELLED:
        _links(helper, run, ticket, held, plan, bead_of, plan_beads)
    _added_marks(helper, run, ticket, held)


def _links(helper: Any, run: Any, ticket: Any, held: dict, plan: dict, bead_of: dict, plan_beads: set) -> None:
    """`held`'s `blocks` edges to beads of the plan made equal to its ticket's Depends-On among the
    tickets that have beads: a missing one is added, an extra one removed; edges to beads outside
    the plan are left. A gate pair is no link, as at dispatch."""
    steps = helper.projection()
    want = {bead_of[dep] for dep in ticket.fields.get("Depends-On", [])
            if bead_of.get(dep) in plan_beads and plan[dep].fields.get("Stage") != helper.Stage.CANCELLED}
    have = {d["depends_on_id"] for d in held.get("dependencies", [])
            if d["type"] == "blocks" and d["depends_on_id"] in plan_beads}
    for dep in sorted(want - have):
        _step(helper, ticket, "depend", steps.depend(run, held["id"], dep))
    for dep in sorted(have - want):
        _step(helper, ticket, "undepend", steps.undepend(run, held["id"], dep))


def _added_marks(helper: Any, run: Any, ticket: Any, held: dict) -> None:
    """An added ticket's two marks on its bead, in one step and only where they differ."""
    if "Added-At" not in ticket.fields:
        return
    want = {"todo_added_at": str(ticket.fields["Added-At"]),
            "todo_added_reason": str(ticket.fields.get("Added-Reason", ""))}
    current = held.get("metadata") or {}
    pairs = [(key, value) for key, value in want.items() if str(current.get(key)) != value]
    if pairs:
        _step(helper, ticket, "mark", helper.projection().mark(run, held["id"], pairs))


def _close_removed(helper: Any, run: Any, held: dict, named: set, specs: set) -> None:
    """A bead under the epic whose spec is a ticket file no ticket of the plan names is closed with
    the plan's reason for a row taken out. One a ticket names, and one whose spec is still a ticket
    of the plan - a gate's file among them - is not a removed row's and is left. The close counts
    for no ticket, so its warning names the file the bead tracked."""
    for bead, row in held.items():
        spec = str(row.get("spec_id", ""))
        if bead in named or spec in specs or row["status"] == "closed" or not spec.startswith(TICKETS):
            continue
        did = helper.projection().close(run, bead, f"{helper.PLAN_CANCEL}{REMOVED}")
        if not did.happened:
            helper.bead_warning(str(row.get("spec_id", bead)), "close", did.reason)


def _epic_state(helper: Any, facts: Any, run: Any, epic: str, held: dict, has_live: bool) -> None:
    """The epic's three growth counts, compared as text since bd types a number's value as one, and
    the epic open again while a live ticket remains: bd makes a bead under a closed epic without a
    word. `held` is the look settle already made of the epic - the same read that showed it this
    plan's."""
    spec = os.path.relpath(facts.dag, facts.primary)
    current = held.get("metadata") or {}
    pairs = [(f"todo_{key}", str(count)) for key, count in helper.growth(facts.tickets).items()
             if str(current.get(f"todo_{key}")) != str(count)]
    if pairs:
        did = helper.projection().mark(run, epic, pairs)
        if not did.happened:
            helper.bead_warning(spec, "mark", did.reason)
    if held["status"] == "closed" and has_live:
        did = helper.projection().reopen(run, epic)
        if not did.happened:
            helper.bead_warning(spec, "reopen", did.reason)
