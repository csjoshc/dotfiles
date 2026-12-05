"""One-way bead projection and sync for /todo drives.

Once a verb's own work is written, these helpers project the plan's tickets onto the primary's
tracker (beads.py) and settle any drift on status, append, or cancel. A bead step that does not
happen never undoes a verb's work: it warns once on stderr and is owed again by the next settle.
Git reads go through drive_ops.py.
"""

import os
import re
import sys
from collections.abc import Callable
from dataclasses import replace
from functools import wraps
from pathlib import Path
from typing import Any

import beads
import drive_ops
import plan_io
from plan_io import Change, Facts, Record, Result, Stage, Ticket, TodoError
from pull_gate import landing_digest, pull_merged

# lib/ beside skills/ holds the one copy of the close reasons the board reads back; skills/ may not import av.
_LIB = str(Path(__file__).resolve().parents[3] / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)
import plan_reasons  # noqa: E402  # link-ok: /todo and the board share one copy of these close reasons

# The close reason a bead leaves when its ticket is taken out of the plan's task sequence.
REMOVED = "removed from the task sequence"
# Where the plan's ticket files live: a child of the epic with any other spec is a stranger's and is left.
TICKETS = ".agent-local/tickets/"
# The note a failed ticket's bead gets when the one `record` wrote did not reach it: the reason was
# in that note alone, and the ticket keeps only its Stage.
NO_REASON = "the reason never reached this task; its ticket's Stage is FAILED"
# The close reasons a cancelled ticket's and a completed spike's beads are left with: the one
# copy in lib/ that the board reads back.
PLAN_CANCEL = plan_reasons.PLAN_CANCEL
SPIKE_ANSWERED = plan_reasons.SPIKE_ANSWERED


def tracker(project: Path) -> Any:
    """The runner every bead step reaches `bd` through, in the primary checkout. Tests replace this name
    with a tracker in memory; `bd` never goes through process_run()."""
    return beads.runner(project)


def session_env() -> tuple[str, str]:
    """(harness, session) the drive's agent exported to the command it spawned, or ("", "") when none
    did: the record is then written without the agent's two fields. The same three names, in the same
    order, as av/av.py's session_env() reads them - link-ok: skills/ may not import av; the board's
    copy also falls back to the harness's process, which a bead step never starts."""
    for name, var in (("claude", "CLAUDE_CODE_SESSION_ID"), ("opencode", "OPENCODE_SESSION_ID"),
                      ("codex", "CODEX_THREAD_ID")):
        if os.environ.get(var):
            return name, os.environ[var]
    return "", ""


def bead_warning(who: str, step: str, reason: str) -> None:
    print(f"todo: warning: {who}: bead step '{step}' did not happen: {reason}", file=sys.stderr)


def after_the_verb(steps: Callable[..., None]) -> Callable[..., None]:
    """The bead steps of a verb run once its own work is written, and nothing in them may undo that:
    whatever they raise, a fault of this code included, becomes one warning line and the verb ends as it would have."""

    @wraps(steps)
    def run(*args: Any) -> None:
        try:
            steps(*args)
        except Exception as exc:  # the verb's result is already decided
            print(f"todo: warning: bead steps stopped: {type(exc).__name__}: {exc}", file=sys.stderr)

    return run


def bead_steps(facts: Facts, ticket: Ticket, bead: str, *steps: tuple[str, ...]) -> bool:
    """Run steps of beads.py on a ticket's bead, each given as its name and the texts it takes, in order
    up to the first that does not happen. That one gets the verb's one warning line for the ticket;
    nothing is raised, so the verb ends as it would have. Whether every step happened."""
    if not bead:
        bead_warning(ticket.id, steps[0][0], "the ticket records no Bead")
        return False
    run = tracker(facts.primary)
    if not_this_plans(facts, run, bead):
        bead_warning(ticket.id, steps[0][0], "the bead is not under this plan's epic")
        return False
    for name, *texts in steps:
        did = getattr(beads, name)(run, bead, *texts)
        if not did.happened:
            bead_warning(ticket.id, name, did.reason)
            return False
    return True


def not_this_plans(facts: Facts, run: Any, bead: str) -> bool:
    """Whether the tracker holds `bead` under another plan's epic: a ticket file copied from a recut plan
    still names that plan's bead, and no verb writes to it. A bead the tracker does not hold, or one with
    no parent, is the step's own to answer for."""
    parent = beads.look(run, [bead]).beads.get(bead, {}).get("parent")
    held = beads.look(run, [parent]).beads.get(parent) if parent else None
    spec = os.path.relpath(facts.dag, facts.primary)
    return held is not None and (held.get("spec_id") != spec or held.get("issue_type") != "epic")


def plan_epic(run: Any, spec: str) -> Any:
    """The plan's epic as a step of beads.py, found and never made: only a dispatch makes one."""

    def find_only(args: list[str]) -> tuple[bool, str]:
        # epic() makes the epic it does not find; refused here, that create is its answer.
        return (False, "the plan has no epic; dispatching a ticket makes it") if args[:1] == ["create"] else run(args)

    return beads.epic(find_only, spec, "")


def new_bead(facts: Facts, run: Any, epic: str, ticket: Ticket) -> str:
    """A bead for a ticket that has none, under the plan's epic, and its id recorded on the ticket as a
    write of its own. Both specs are paths relative to the primary, which is how the board finds the files.
    "" when a step did not happen, after its warning."""
    made = beads.ticket(run, epic, os.path.relpath(ticket.path, facts.primary),
                        f"{ticket.id}: {ticket.fields.get('title', ticket.id)}")
    if not made.happened:
        bead_warning(ticket.id, "create", made.reason)
        return ""
    return record_bead(ticket, made.bead)


def record_bead(ticket: Ticket, bead: str) -> str:
    """Remember the tracker's id on the ticket after creating or recovering its bead."""
    try:
        text = plan_io.read(ticket.path)
        written = replace(ticket, text=text, fields=plan_io.parse_ticket(text))
        plan_io.atomic_write(ticket.path, plan_io.updated_text(written, {"Bead": bead}).encode())
    except (TodoError, OSError) as exc:
        bead_warning(ticket.id, "Bead field", f"{bead} is not on the ticket: {exc}")
        return ""
    return bead


def plan_beads(facts: Facts, run: Any) -> dict[str, str]:
    """ticket id -> its bead, for every non-gate ticket of the plan: the one its ticket names, or one
    made now under the plan's epic, which is found or made at the first ticket that needs it."""
    held: dict[str, str] = {}
    epic: Any = None
    for ticket in facts.tickets:
        if ticket.gate or ticket.fields.get("Stage") == Stage.CANCELLED:
            continue
        if bead := ticket.fields.get("Bead"):
            held[ticket.id] = bead
            continue
        if epic is None:
            epic = beads.epic(run, os.path.relpath(facts.dag, facts.primary),
                              os.path.relpath(facts.dag.parent, facts.primary / ".agent-local/plan"))
            if not epic.happened:
                # No epic parents no bead: warn once for the ticket that asked, and let the
                # Depends-On wiring still try what it can.
                bead_warning(ticket.id, "epic", epic.reason)
        if epic.happened and (bead := new_bead(facts, run, epic.bead, ticket)):
            held[ticket.id] = bead
    return held


def wire_depends(facts: Facts, run: Any, held: dict[str, str]) -> None:
    """Each Depends-On pair of the plan as a `blocks` edge between the two tickets' beads (`held`)."""
    by_id = {ticket.id: ticket for ticket in facts.tickets}
    for ticket in facts.tickets:
        for dep in ticket.fields.get("Depends-On", []):
            if (ticket.gate or by_id[dep].gate
                    or Stage.CANCELLED in {ticket.fields.get("Stage"), by_id[dep].fields.get("Stage")}):
                continue  # a gate is never dispatched, and a cancelled ticket is out of the drive
            if ticket.id in held and dep in held:
                edge = beads.depend(run, held[ticket.id], held[dep])
                if not edge.happened:
                    bead_warning(ticket.id, "depend", edge.reason)
            else:
                missing = ticket.id if ticket.id not in held else dep
                bead_warning(ticket.id, "depend", f"{missing} records no Bead; retried at the next dispatch")


@after_the_verb
def dispatch_beads(facts: Facts, changes: list[Change]) -> None:
    """After dispatch wrote its tickets: the whole plan projected - the epic, a bead for every
    non-gate ticket that names none, and each Depends-On pair as a `blocks` edge - then the
    dispatched tickets' beads held, each with the drive's run record beside the claim: which
    worktree and branch the ticket's builder works in and the session that drives it, so the board
    names the agent that holds it. A reprinted brief changed no ticket and gets no claim."""
    run = tracker(facts.primary)
    held = plan_beads(facts, run)
    wire_depends(facts, run, held)
    harness, session = session_env()
    for change in changes:
        if change.updates and (bead := held.get(change.ticket.id)):
            fields = {**change.ticket.fields,
                      **{key: item for key, item in change.updates.items() if item is not None}}
            bead_steps(facts, change.ticket, bead, ("claim",), ("record_run",
                       fields.get("Worktree", ""), fields.get("Branch", ""),
                       facts.header["Feature-Branch"], harness, session))


@after_the_verb
def record_beads(facts: Facts, changes: list[Change], records: list[Record]) -> None:
    """After record wrote its tickets: a ticket the orchestrator's FAILED or BLOCKED line changed says so
    on its bead and lets it go, and a spike that answered has its bead closed with the answer.
    A gate has no bead: it is never dispatched."""
    for change, item in zip(changes, records, strict=True):
        bead_steps_for_record(facts, change, item)


def bead_steps_for_record(facts: Facts, change: Change, item: Record) -> None:
    """The bead steps one recorded line owes: a completed spike's close, a failed or blocked
    ticket's note and release."""
    if item.role == "RESULT" and item.outcome == Result.COMPLETE and change.ticket.spike:
        bead_steps(facts, change.ticket, change.ticket.fields.get("Bead", ""),
                   ("close", f"{SPIKE_ANSWERED}{item.detail}"))
    if item.role == "STAGE" and change.updates and not change.ticket.gate:
        bead_steps(facts, change.ticket, change.ticket.fields.get("Bead", ""),
                   ("note", f"{item.outcome}: {item.detail}"), ("release",))


def close_reason(ticket: Ticket) -> str:
    """What a completed ticket's bead closes with: a landed ticket's commit on the feature branch,
    or a spike's one-line answer."""
    fields = ticket.fields
    if ticket.spike:
        return SPIKE_ANSWERED + plan_io.without_time(fields.get("Builder-Result", "")).removeprefix(
            f"{Result.COMPLETE} ")
    return f"landed {fields.get('Landed', '')}".strip()


def merged_close_reason(facts: Facts, run: Any, epic: dict, number: str) -> str:
    bead, ref = epic["id"], epic["external_ref"]
    checkpoint = str((epic.get("metadata") or {}).get(beads.PR_HEAD, ""))
    prefix, _, evidence = checkpoint.partition(":")
    head, _, digest = evidence.partition(":")
    merged = pull_merged(facts, number, head if prefix == ref and digest == landing_digest(facts.tickets) else "")
    if merged is None:
        bead_warning(os.path.relpath(facts.dag, facts.primary), "check PR", f"could not verify PR #{number}")
    if not merged:
        return ""
    # The pull lookup can outlive a relink or a close by AV Board.
    current = beads.look(run, [bead]).beads.get(bead)
    if not current or current["status"] == "closed" or current.get("external_ref") != ref:
        return ""
    return f"PR #{number} merged"


def close_finished_epic(facts: Facts, run: Any, epic: dict) -> None:
    bead = epic["id"]
    current = beads.look(run, [bead]).beads.get(bead)
    if not current:
        return
    ref = current.get("external_ref")
    match = re.fullmatch(r"gh-([1-9][0-9]*)", ref) if isinstance(ref, str) else None
    if ref and not match:
        return
    spec = os.path.relpath(facts.dag, facts.primary)
    reason = "every ticket landed"
    if current["status"] == "closed":
        previous = current.get("close_reason") or ""
        earlier_pull = re.fullmatch(r"PR #([1-9][0-9]*) merged", previous)
        if not match or (previous != reason and (not earlier_pull or ref == f"gh-{earlier_pull[1]}")):
            return
        reopened = beads.reopen(run, bead)
        if not reopened.happened:
            bead_warning(spec, "reopen", reopened.reason)
            return
    if match:
        reason = merged_close_reason(facts, run, current, match[1])
        if not reason:
            return
    did = beads.close(run, bead, reason, force_blocked=not ref)
    if not did.happened:
        bead_warning(spec, "close", did.reason)


@after_the_verb
def landed_bead(facts: Facts, ticket_id: str) -> None:
    """After land: a ticket it left COMPLETE has its bead closed, naming what landed. A rerun on a
    COMPLETE ticket closes it again, which is how a close that did not happen is made up.
    Once its implementation tickets are finished, close the epic if its linked pull has merged.
    An unlinked epic closes as soon as its tickets finish."""
    ticket = next(ticket for ticket in facts.tickets if ticket.id == ticket_id)
    if ticket.fields.get("Stage") != Stage.COMPLETE or not bead_steps(
            facts, ticket, ticket.fields.get("Bead", ""), ("close", close_reason(ticket))):
        return
    if not any(_live(other) for other in facts.tickets):
        run = tracker(facts.primary)
        if epic := spec_epic(facts, run):
            close_finished_epic(facts, run, epic)


@after_the_verb
def link_epic(dag: Path, primary: Path, pull: int) -> None:
    """Attach the pull before reopening a closed epic so it can't be closed as unlinked."""
    run, spec = tracker(primary), os.path.relpath(dag, primary)
    epic = did = plan_epic(run, spec)
    if did.happened:
        did = beads.link(run, epic.bead, pull, linked_head(dag, primary))
    if did.happened:
        did = beads.reopen(run, epic.bead)
    if not did.happened:
        bead_warning(spec, "link", did.reason)


def linked_head(dag: Path, primary: Path) -> str:
    """Keep the linked feature's current head in case a rebase replaced its landing SHAs."""
    try:
        header, entries = plan_io.parse_dag(plan_io.read(dag))
        # Land advances the ref before recording its ticket.
        digest = landing_digest(plan_io.load_tickets(primary, entries))
        head = drive_ops.run(primary, "rev-parse", "--verify", f"refs/heads/{header['Feature-Branch']}").strip()
        return f"{head}:{digest}" if plan_io.SHA.fullmatch(head) else ""
    except TodoError:
        return ""


def owed(ticket: Ticket, held: dict[str, Any], facts: Facts) -> tuple[tuple[str, ...], ...]:
    """The bead steps that take a ticket's bead from where the tracker has it (`held`) to where the
    ticket's Stage says it is: closed once it landed, let go with the outcome as the last word of its
    notes once it failed or blocked, and claimed while it is in flight. A bead that agrees gets none,
    but for the touch of one in flight: a drive someone still looks at keeps its claims, and the board
    releases only one that went quiet. Beside the claim the bead carries the drive's run record; one
    missing it or naming another worktree, branch, harness or session gets it written again, so a
    drive resumed in a new session names the session that drives now. A failed or blocked bead
    someone holds again after that note is their retry, and is left to them. settle_beads asks only
    of a bead the tracker holds; one it no longer holds gets its warning there."""
    fields, stage = ticket.fields, ticket.fields.get("Stage")
    status = held.get("status")
    if stage == Stage.COMPLETE:
        return () if status == "closed" else (("close", close_reason(ticket)),)
    if stage == Stage.CANCELLED:
        return () if status == "closed" else (("close", f"{PLAN_CANCEL}{fields.get('Cancelled-Reason', '')}"),)
    if stage in (Stage.FAILED, Stage.BLOCKED):
        last = next((line for line in reversed((held.get("notes") or "").splitlines()) if line.strip()), "")
        if status != "in_progress" or last.startswith(f"{stage}:"):
            return ()
        why = f"{fields.get('Blocked-By', '')} UNBLOCK-CHECK {fields.get('Unblock-Check', '')}" if stage == Stage.BLOCKED else NO_REASON
        return (("note", f"{stage}: {why}"), ("release",))
    if stage != Stage.BUILD or status not in ("open", "in_progress"):
        return ()
    harness, session = session_env()
    worktree, branch, base = (fields.get("Worktree", ""), fields.get("Branch", ""),
                              facts.header["Feature-Branch"])
    record = (("record_run", worktree, branch, base, harness, session),) \
        if beads.record_differs(held, worktree, branch, base, harness, session) else ()
    return (*((("claim",),) if status == "open" else ()), ("touch", facts.now), *record)


def owned_epic(facts: Facts, run: Any, seen: Any) -> dict | None:
    """Recut tickets may still name another plan's beads. Verify their parent before any write."""
    spec = os.path.relpath(facts.dag, facts.primary)
    parents = {held.get("parent") for held in seen.beads.values()}
    if not parents:
        return None
    if len(parents) != 1 or None in parents:
        reason = "the plan's beads name more than one parent" if len(parents) > 1 else "the bead has no parent"
        bead_warning(spec, "children", reason)
        return None
    epic = parents.pop()
    found = beads.look(run, [epic])
    if not found.happened:
        bead_warning(spec, "look", found.reason)
        return None
    held = found.beads.get(epic)
    if not held or held.get("spec_id") != spec or held.get("issue_type") != "epic":
        bead_warning(spec, "epic", "the beads' parent is not this plan's epic")
        return None
    return held


def spec_epic(facts: Facts, run: Any) -> dict | None:
    """The plan's epic found by its spec, as the tracker holds it, or None. An epic not found is None
    without a word: a plan no ticket names a bead of may never have been dispatched, or run where `bd`
    is not installed, and the next status looks again. A found epic whose look gets no answer warns once."""
    spec = os.path.relpath(facts.dag, facts.primary)
    found = plan_epic(run, spec)
    if not found.happened:
        return None
    held = beads.look(run, [found.bead])
    if not held.happened:
        bead_warning(spec, "look", held.reason)
        return None
    return held.beads.get(found.bead)


@after_the_verb
def settle_beads(facts: Facts) -> None:
    """After status, append, or cancel: each ticket's bead is left as its Stage says. A bead step is
    one `bd` call after a verb's own work, and it can be refused or never made (bd busy, the verb
    ended first); the verb is not run again for it, so this is where it is made up. One look at the
    plan's beads says which differ from their tickets, and only those get a call, beside the touch
    of each one in flight. A tracker that gives the look no answer gets that one warning. A ticket
    in flight with no Bead is status's own line. With no ticket naming a Bead yet the epic is found
    by its spec instead, so the sync below still makes the first beads under the epic a dispatch made."""
    named = {ticket.fields["Bead"]: ticket for ticket in facts.tickets if not ticket.gate and ticket.fields.get("Bead")}
    run = tracker(facts.primary)
    if named:
        seen = beads.look(run, list(named))
        if not seen.happened:
            bead_warning(os.path.relpath(facts.dag, facts.primary), "look", seen.reason)
            return
        for bead, ticket in named.items():
            if bead not in seen.beads and ticket.fields.get("Stage") not in {Stage.COMPLETE, Stage.CANCELLED}:
                bead_warning(ticket.id, "look", f"recorded Bead {bead} is missing")
        epic = owned_epic(facts, run, seen)
    else:
        seen, epic = beads.Seen(True), spec_epic(facts, run)
    if epic is None:
        return
    for bead, ticket in named.items():
        if bead in seen.beads and (steps := owed(ticket, seen.beads[bead], facts)):
            bead_steps(facts, ticket, bead, *steps)
    settle(facts, run, epic)
    if not any(_live(ticket) for ticket in facts.tickets):
        close_finished_epic(facts, run, epic)


def settle(facts: Facts, run: Any, held_epic: dict) -> None:
    """The tracker's copy of the plan made equal to the tickets', one rule at a time: a bead for every
    live ticket, plan-closed beads opened again, removed tickets' beads closed, titles, kinds, links,
    added marks and epic counts made equal, and the epic open while a live ticket remains."""
    spec = os.path.relpath(facts.dag, facts.primary)
    epic = held_epic["id"]
    got = beads.children(run, epic)
    if not got.happened:
        bead_warning(spec, "children", got.reason)
        return
    held = got.beads
    made = _new_beads(facts, run, epic, held)
    bead_of: dict[str, str | None] = {
        ticket.id: ticket.fields.get("Bead") or made.get(ticket.id)
        for ticket in facts.tickets if not ticket.gate
    }
    plan = {ticket.id: ticket for ticket in facts.tickets}
    plan_beads_set = {bead for bead in bead_of.values() if isinstance(bead, str) and bead in held}
    for ticket in facts.tickets:
        bead = bead_of.get(ticket.id)
        if bead and bead in held:
            _bead_as_ticket(run, ticket, held[bead], plan, bead_of, plan_beads_set)
    named = {ticket.fields["Bead"] for ticket in facts.tickets if ticket.fields.get("Bead")}
    named.update(made.values())
    specs = {os.path.relpath(ticket.path, facts.primary) for ticket in facts.tickets}
    _close_removed(run, held, named, specs)
    _epic_state(facts, run, epic, held_epic, any(_live(ticket) for ticket in facts.tickets))


def _live(ticket: Ticket) -> bool:
    """A ticket the plan still moves: not a gate, not complete and not cancelled."""
    return not ticket.gate and ticket.fields.get("Stage") not in (Stage.COMPLETE, Stage.CANCELLED)


def _step(ticket: Ticket, name: str, did: Any) -> None:
    """One bead step for a ticket, with the verb's one warning line when it did not happen."""
    if not did.happened:
        bead_warning(ticket.id, name, did.reason)


def _new_beads(facts: Facts, run: Any, epic: str, held: dict) -> dict[str, str]:
    """A bead under the epic for every live ticket that names none - made before the links rule so a
    new bead can be waited on - with `held` gaining the row the tracker would have printed."""
    made = {}
    for ticket in facts.tickets:
        if not _live(ticket) or ticket.fields.get("Bead"):
            continue
        spec = os.path.relpath(ticket.path, facts.primary)
        matches = [key for key, row in held.items() if row.get("spec_id") == spec]
        if matches:
            # A create can succeed before the ticket records its id. Never allocate a second id on retry.
            if len(matches) != 1:
                bead_warning(ticket.id, "Bead field", "more than one bead names this ticket")
            elif record_bead(ticket, matches[0]):
                made[ticket.id] = matches[0]
            continue
        bead = new_bead(facts, run, epic, ticket)
        if bead:
            made[ticket.id] = bead
            held[bead] = {
                "id": bead, "title": f"{ticket.id}: {ticket.fields.get('title', ticket.id)}",
                "issue_type": "task", "status": "open",
                "spec_id": os.path.relpath(ticket.path, facts.primary), "metadata": {},
                "dependencies": [{"issue_id": bead, "depends_on_id": epic, "type": "parent-child"}],
            }
    return made


def _bead_as_ticket(run: Any, ticket: Ticket, held: dict, plan: dict[str, Ticket],
                    bead_of: dict[str, str | None], plan_beads_set: set[str]) -> None:
    """One bead of the plan held against its ticket: opened again if the plan closed it (left, with
    one warning, if another hand did), retitled and retyped to the ticket, its `blocks` edges to the
    plan's beads made equal to its Depends-On, and an added ticket's marks written on it."""
    if _live(ticket) and held["status"] == "closed":
        if str(held.get("close_reason", "")).startswith(PLAN_CANCEL):
            _step(ticket, "reopen", beads.reopen(run, held["id"]))
        else:
            bead_warning(ticket.id, "reopen", f"another hand closed it: {held.get('close_reason', '')}")
    title = f"{ticket.id}: {ticket.fields.get('title', ticket.id)}"
    if held["title"] != title:
        _step(ticket, "retitle", beads.retitle(run, held["id"], title))
    kind = "spike" if ticket.fields.get("Type") == "spike" else "task"
    if held["issue_type"] != kind:
        _step(ticket, "retype", beads.retype(run, held["id"], kind))
    if ticket.fields.get("Stage") != Stage.CANCELLED:
        _links(run, ticket, held, plan, bead_of, plan_beads_set)
    _added_marks(run, ticket, held)


def _links(run: Any, ticket: Ticket, held: dict, plan: dict[str, Ticket],
           bead_of: dict[str, str | None], plan_beads_set: set[str]) -> None:
    """`held`'s `blocks` edges to beads of the plan made equal to its ticket's Depends-On among the
    tickets that have beads: a missing one is added, an extra one removed; edges to beads outside
    the plan are left. A gate pair is no link, as at dispatch."""
    want = {dep_bead for dep in ticket.fields.get("Depends-On", [])
            if isinstance((dep_bead := bead_of.get(dep)), str)
            and dep_bead in plan_beads_set and plan[dep].fields.get("Stage") != Stage.CANCELLED}
    have = {d["depends_on_id"] for d in held.get("dependencies", [])
            if d["type"] == "blocks" and d["depends_on_id"] in plan_beads_set}
    for dep in sorted(want - have):
        _step(ticket, "depend", beads.depend(run, held["id"], dep))
    for dep in sorted(have - want):
        _step(ticket, "undepend", beads.undepend(run, held["id"], dep))


def _added_marks(run: Any, ticket: Ticket, held: dict) -> None:
    """An added ticket's two marks on its bead, in one step and only where they differ."""
    if "Added-At" not in ticket.fields:
        return
    want = {"todo_added_at": str(ticket.fields["Added-At"]),
            "todo_added_reason": str(ticket.fields.get("Added-Reason", ""))}
    current = held.get("metadata") or {}
    pairs = [(key, value) for key, value in want.items() if str(current.get(key)) != value]
    if pairs:
        _step(ticket, "mark", beads.mark(run, held["id"], pairs))


def _close_removed(run: Any, held: dict, named: set[str], specs: set[str]) -> None:
    """A bead under the epic whose spec is a ticket file no ticket of the plan names is closed with
    the plan's reason for a row taken out. One a ticket names, and one whose spec is still a ticket
    of the plan - a gate's file among them - is not a removed row's and is left. The close counts
    for no ticket, so its warning names the file the bead tracked."""
    for bead, row in held.items():
        spec = str(row.get("spec_id", ""))
        if bead in named or spec in specs or row["status"] == "closed" or not spec.startswith(TICKETS):
            continue
        did = beads.close(run, bead, f"{PLAN_CANCEL}{REMOVED}")
        if not did.happened:
            bead_warning(str(row.get("spec_id", bead)), "close", did.reason)


def _epic_state(facts: Facts, run: Any, epic: str, held: dict, has_live: bool) -> None:
    """The epic's three growth counts, compared as text since bd types a number's value as one, and
    the epic open again while a live ticket remains: bd makes a bead under a closed epic without a
    word. `held` is the look settle already made of the epic - the same read that showed it this
    plan's."""
    spec = os.path.relpath(facts.dag, facts.primary)
    current = held.get("metadata") or {}
    pairs = [(f"todo_{key}", str(count)) for key, count in plan_io.growth(facts.tickets).items()
             if str(current.get(f"todo_{key}")) != str(count)]
    if pairs:
        did = beads.mark(run, epic, pairs)
        if not did.happened:
            bead_warning(spec, "mark", did.reason)
    if held["status"] == "closed" and has_live:
        did = beads.reopen(run, epic)
        if not did.happened:
            bead_warning(spec, "reopen", did.reason)
