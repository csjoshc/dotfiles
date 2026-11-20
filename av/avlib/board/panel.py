"""One task's side panel (`_detail`): its chip, facts and relations, the permission card of an agent
that asks one (`_card`), and the bar of the actions its state offers (`_actions`). Of the board's
modules it imports only paths, state and parts.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

from avlib.board.parts import _ago, _chip, _code, _copy, _icon, _merge_button
from avlib.board.paths import spec_page_name
from avlib.board.state import (
    _LIVE,
    _META,
    _PRIMARY,
    ACTIONS,
    TAKE_BACK,
    _request,
    actions,
    handed,
    no_terminal,
    progress,
    task_state,
)


def _attempt(i: dict) -> str:
    """The marker line `todo.py record` leaves on a bead when it records a FAILED or BLOCKED outcome
    and releases it (`<outcome>: <detail>`), else "". Only the last non-empty line of the bead's notes
    speaks: a note written after the marker is the newer word."""
    line = next((line for line in reversed((i.get("notes") or "").splitlines()) if line.strip()), "")
    return line if line.startswith(("FAILED:", "BLOCKED:")) else ""


# What the agent of a permission request wants, by the tool kind it names (ACP's ToolKind); any other
# kind is said in the agent's own title.
_WANTS = {
    "execute": "run a command",
    "edit": "change a file",
    "delete": "delete a file",
    "move": "move a file",
    "fetch": "open a web page",
}
# The line of a card whose agent offers no Allow but one that always allows, which the board never sends.
ONLY_ALWAYS = "This agent only offers to always allow; answer it in its terminal (Copy attach command)."


def _card(i: dict, data: dict) -> str:
    """The permission card of a task whose agent asks one, in Needs you or In review, above its action bar:
    what the agent wants, the request exactly as acp drew it (`shown`), and the line for an agent that
    offers no once-only Allow. "" for any other task."""
    request = _request(data["agents"].get(i["id"]))
    if request is None or task_state(i, data) not in ("needs_you", "in_review"):
        return ""
    wants = f"The agent wants to {_WANTS[request['kind']]}" if request["kind"] in _WANTS else f"The agent asks: {request['title']}"
    note = "" if request["allow"] else f'<p class="orch-ask-note">{escape(ONLY_ALWAYS)}</p>'
    return (
        f'<section class="orch-ask" aria-label="Permission request"><h3>{escape(wants)}</h3>'
        f'<pre class="orch-ask-shown"><code>{escape(request["shown"])}</code></pre>{note}</section>'
    )


def _refs(ids: list[str], prefix: str, away: dict[str, str] | None = None) -> str:
    """Each task named as a button that chooses it here, or, for one this page does not list (`away`
    has the file that does), as a link to it there."""
    return "".join(
        f'<a class="orch-ref" href="{escape(away[n])}#task={escape(n)}">{_code(n, prefix)}</a>'
        if away and n in away
        else f'<button class="orch-ref" type="button" data-task="{escape(n)}">{_code(n, prefix)}</button>'
        for n in ids
    )


def _facts(i: dict) -> list[str]:
    """The line under a task's title in its side panel, after its state's chip: its type when it is not
    a plain task, its priority, who it is assigned to, and how many comments it has. Who holds a task
    in progress, and until when one is deferred, is the chip's to say."""
    facts = ([i["issue_type"]] if i.get("issue_type") not in (None, "task") else []) + [f"P{i.get('priority', '?')}"]
    if i.get("assignee") and i.get("status") != "in_progress":
        facts.append(i["assignee"])
    if i.get("comment_count"):
        facts.append(f"{i['comment_count']} comments")
    return facts


def _detail(i: dict, data: dict, away: dict[str, str] | None = None, asks: bool = True) -> str:
    """What the side panel shows of one issue. Named by its bead, so a `c`-pick on it is a comment on that bead.
    `away` is `_refs`'s. A page that is not the board passes `asks` false and gets no action: the shell
    takes a press from the board's own file alone."""
    bead, prefix = i["id"], data["prefix"]
    needs = [a for a, b, k in data["edges"] if b == bead and k == "blocks"]
    wanted_by = [b for a, b, k in data["edges"] if a == bead and k == "blocks"]
    rows = []
    if parent := data["parents"].get(bead):
        rows.append(("Part of", _refs([parent], prefix, away)))
    # A relation with nothing in it is left out: "None" twice on every task is noise.
    rows += [(label, _refs(ids, prefix, away)) for label, ids in (("Depends on", needs), ("Required by", wanted_by)) if ids]
    if bead not in data["runs"] and i.get("status") == "open" and (attempt := _attempt(i)):
        # A failed attempt of a drive leaves the task Ready; the panel says it failed and why with the
        # marker line itself, and the full notes stay in Notes.
        rows.append(("Last attempt", f"<code>{escape(attempt)}</code>"))
    if done := progress(i, data):
        rows.append(
            ("Progress", f'<span class="orch-prog"><progress max="{done[1]}" value="{done[0]}"></progress>'
             f'<span class="orch-mono">{done[0]} / {done[1]} done</span></span>')
        )
    if spec := i.get("spec_id"):
        # A ticket that is a file of the project is linked by its name; any other is shown as the bead names it.
        shown = f"<code>{escape(spec)}</code>"
        if spec in data["specs"]:
            shown = f'<a href="{spec_page_name(spec)}" title="{escape(spec)}"><code translate="no">{escape(Path(spec).name)}</code></a>'
        rows.append(("Ticket", shown))
    pull = data["pulls"].get(bead)
    # The URL is gh's own answer; the page is framed, so the pull request opens beside it.
    link = f'<a href="{escape(pull["url"])}" target="_blank" rel="noopener">PR #{pull["number"]}{_icon("out")}</a> {escape(pull["state"])}' if pull else ""
    if ref := i.get("external_ref"):
        rows.append(("Tracks", link or f"<code>{escape(ref)}</code>"))
    elif pull:
        # Found by its run's branch: no agent had to record it.
        rows.append(("Pull request", link))
    facts, running = _facts(i), i.get("status") == "in_progress"
    # Its last move, of the times bd recorded: the one a reader acts on. A held task's is marked when it has gone quiet.
    when = ("Closed", i.get("closed_at")) if i.get("status") not in _LIVE and i.get("closed_at") else ("Updated", i.get("updated_at"))
    fields = "".join(
        f'<div class="orch-field"><h3>{k.replace("_", " ").capitalize()}</h3><p>{escape(i[k])}</p></div>' for k in _META[1:] if i.get(k)
    )
    copies = _copy(bead, f"Copy id {bead}", "Copy ID")
    short = bead.removeprefix(prefix)
    return (
        f'<article class="orch-detail" id="b-{escape(bead)}" name="{escape(bead)}" data-task="{escape(bead)}" hidden>'
        f'<div class="orch-detail-head"><h2>{escape(i.get("title") or "(untitled)")}</h2>'
        f'<details class="orch-menu"><summary class="orch-copy orch-icon-button" aria-label="{escape(f"More for {short}")}">{_icon("more")}</summary>'
        f'<div class="orch-menu-list">{copies}</div></details></div>'
        f'<p class="orch-facts">{_chip(i, data)}<code translate="no">{escape(short)}</code>'
        f'<span class="orch-muted">{escape(" · ".join(facts))}</span></p>'
        + (_card(i, data) + _actions(i, data) if asks else "")
        + (f'<p class="orch-description">{escape(i["description"])}</p>' if i.get("description") else "")
        + ('<dl class="orch-relations">' + "".join(f'<div class="orch-relation"><dt>{k}</dt><dd>{v}</dd></div>' for k, v in rows) + "</dl>" if rows else "")
        + fields
        + (f'<p class="orch-when orch-small orch-muted">{when[0]} {_ago(when[1], running and when[0] == "Updated")}</p>' if when[1] else "")
        + "</article>"
    )


def _actions(i: dict, data: dict) -> str:
    """A task's one action bar: a button for each of `actions`, the primary ones filled, each beside the
    sentence saying what a press will change. A button holds its action and the bead, and nothing else:
    the server checks the action against the task's state as it reads it. Allow and Deny hold the id of the
    request the card shows too, so a press answers that request and never a newer one. Merge is its own
    button (`_merge_button`): it opens av's panel. "" for a state that offers nothing."""
    bead, name, out = i["id"], task_state(i, data), []
    request = _request(data["agents"].get(bead))
    for action in actions(i, data):
        label, effect = ACTIONS[action]
        said = f"e-{bead}-{action}"
        asked = f' data-request="{escape(str(request["id"]))}"' if request and action in ("allow", "deny") else ""
        # Copy attach command where there is none: disabled, its reason in place of what it would change.
        off = ""
        if action == "terminal" and (why := no_terminal(i, data)):
            off, effect = " disabled", f"{why}."
        if action == "merge" and data.get("merge"):
            effect = data["merge"]
        if action == "resume" and handed(i):
            effect = TAKE_BACK
        # Copy attach command is a clipboard icon, its words its name and tooltip.
        icon = action == "terminal"
        shown = _icon("copy") if icon else label
        named = f' aria-label="{label}" title="{label}"' if icon else ""
        button = (
            _merge_button(bead, data.get("merge", ""))
            if action == "merge"
            else f'<button class="orch-copy{" orch-primary" if action in _PRIMARY.get(name, ()) else ""}" type="button" '
            f'data-av-ask="{action}" data-bead="{escape(bead)}"{asked}{off}{named} aria-describedby="{escape(said)}">{shown}</button>'
        )
        out.append(f'<div class="orch-action">{button}<p class="orch-effect" id="{escape(said)}">{escape(effect)}</p></div>')
    return f'<div class="orch-actions">{"".join(out)}</div>' if out else ""
