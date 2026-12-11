"""The tracker's task writes: the verbs that create, correct and move a bead.

bd is the only store and this module is the one place a task's fields are written, so every verb is
one `bd` call through `tracker.run` and nothing here reads or writes a store of its own. The read
model stays in `board/` and run state stays `runs.py`'s: a verb changes a bead and says what it did,
and no face shapes a task from it.

The board's panel (`act/messages.create`) and `av task` call these verbs, which is why they answer a
dict both can print: `{ok, verb, bead, said}`, `said` being what bd printed. A bd that refuses has its
sentence handed back unchanged, so the wording a user sees is bd's own. Input av can check before a call
is refused as `core.Refused`, having written nothing; an unknown verb is refused the same way.
`apply` runs a list of items and answers one dict per item, so one bad item does not stop the others.
"""

from __future__ import annotations

import json
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

from avlib import core, runs, tracker
from avlib.acp import harnesses

TITLE_CAP = 200  # characters of a task's title
# Characters of a task's details: as many as any text a page files, which is kinds.TEXT_CAP's. Read here
# rather than through kinds, which would put a request's registry in a task write's path.
DETAILS_CAP = 10_000
REASON_CAP = 500  # characters of the reason a close writes
# What a close with no reason of its own writes: bd wants one.
CLOSE_REASON = "Closed from av"
# The fields an edit changes, by the name a caller and an `av task` flag use for each.
FIELDS = ("title", "details", "epic", "priority", "spec_id", "external_ref", "harness")
# The verbs a bulk request may name.
BULK = ("create", "edit", "dep_add", "dep_remove", "claim", "release", "close", "reopen", "note")


class Refused(core.Refused):
    """Nothing was written: the input breaks a rule av states, or bd refused and said why."""


def create(project: Path, title: Any, details: Any = "", harness: Any = None, parent: Any = None) -> dict[str, Any]:
    """Create an open task from a title and details, a child of `parent` when the panel named one, with
    `harness` kept in its metadata (`av_harness`) when it is not the default. Answers
    `{ok, verb, bead, said}`, `bead` being the id bd printed. Raises Refused, having run nothing, for a
    title that is empty, over its cap or holds a control character, details over their cap, a harness
    that is not a row of acp's table, and a parent that is not a bead id."""
    harness = _harness(harness)
    argv = ["bd", "create", "--title", _title(title, "a new task needs a title"), "--description", _details(details), "--silent"]
    argv += _under(parent)
    if harness != harnesses.DEFAULT_HARNESS:
        # A new bead holds no metadata yet, so --metadata, which replaces all of it, loses nothing.
        argv += ["--metadata", json.dumps({runs.HARNESS: harness})]
    status, said = _ask(project, argv)
    if status:
        return _answer("create", "", status, f"Nothing created: {said}")
    bead = said.strip()
    if not runs.is_bead(bead):
        return _answer("create", "", 1, f"bd printed no bead id ({bead[:80]!r}): look at the board before you create it again.")
    chosen = f" Start runs {harness} on it." if harness != harnesses.DEFAULT_HARNESS else ""
    return _answer("create", bead, 0, f"Created {bead}: it shows Ready on the board.{chosen}")


def edit(project: Path, bead: Any, **fields: Any) -> dict[str, Any]:
    """Change a bead's fields in one `bd update`: `title`, `details`, `epic` (its parent), `priority`,
    `spec_id` (its ticket file), `external_ref` (its pull request) and `harness` (the run record's, so a
    bead still naming a harness av no longer starts moves to a live one without a Cancel and Reopen).
    An empty `epic`, `external_ref` or `harness` clears it. Answers `{ok, verb, bead, said}`. Raises
    Refused, having run nothing, for an unknown field, a value outside its rule, and no field at all."""
    bead = _named(bead)
    argv = ["bd", "update", bead, *_changes(fields)]
    status, said = _ask(project, argv)
    if status:
        return _answer("edit", bead, status, said)
    return _answer("edit", bead, 0, f"Changed {bead}: {', '.join(_named_fields(fields))}.")


def dep(project: Path, bead: Any, other: Any, add: bool = True) -> dict[str, Any]:
    """Make `bead` wait on `other` (`bd dep add`), or stop it waiting (`bd dep remove`), as
    `tests/av/bd_contract_test.py` records bd answering both. bd refuses a cycle and a parent blocked by
    its descendant; that sentence is the answer. Raises Refused, having run nothing, for a bead, an other
    or itself that is not a bead id."""
    bead, other = _named(bead), _named(other)
    if bead == other:
        raise Refused("a task does not depend on itself")
    status, said = _ask(project, ["bd", "dep", "add" if add else "remove", bead, other])
    if status:
        return _answer("dep_add" if add else "dep_remove", bead, status, said)
    verb = "now waits on" if add else "no longer waits on"
    return _answer("dep_add" if add else "dep_remove", bead, 0, f"{bead} {verb} {other}.")


def claim(project: Path, bead: Any) -> dict[str, Any]:
    """Take bd's claim on `bead` (`bd update --claim`): the status in progress, the caller named on it and
    a lease bd's reaper takes back. Raises Refused, having run nothing, for a bead that is not an id."""
    bead = _named(bead)
    status, said = _ask(project, ["bd", "update", bead, "--claim"])
    return _answer("claim", bead, status, said) if status else _answer("claim", bead, 0, f"Claimed {bead}.")


def release(project: Path, bead: Any) -> dict[str, Any]:
    """Give `bead`'s claim back: its status open and no one named on it, the call `av task release` makes,
    guarded by bd's own `--if-status in_progress` so a bead that is not in progress (a closed one, which
    the call would open again) is refused with bd's words and nothing written. Raises Refused, having run
    nothing, for a bead that is not an id."""
    bead = _named(bead)
    argv = ["bd", "update", bead, "--status", "open", "--assignee", "", "--force", "--if-status", "in_progress"]
    status, said = _ask(project, argv)
    return _answer("release", bead, status, said) if status else _answer("release", bead, 0, f"Released {bead}: its claim is gone.")


def close(project: Path, bead: Any, reason: Any = "") -> dict[str, Any]:
    """Close `bead` with `reason`, `CLOSE_REASON` when it has none. bd refuses a parent whose children are
    live, and a task something live blocks; that sentence is the answer. Raises Refused, having run
    nothing, for a bead that is not an id and a reason over its cap."""
    bead = _named(bead)
    reason = _reason(reason)
    status, said = _ask(project, ["bd", "close", bead, "--reason", reason])
    return _answer("close", bead, status, said) if status else _answer("close", bead, 0, f"Closed {bead}: {reason}.")


def reopen(project: Path, bead: Any) -> dict[str, Any]:
    """Open `bead` again (`bd reopen`). Raises Refused, having run nothing, for a bead that is not an id."""
    bead = _named(bead)
    status, said = _ask(project, ["bd", "reopen", bead])
    return _answer("reopen", bead, status, said) if status else _answer("reopen", bead, 0, f"Reopened {bead}.")


def note(project: Path, bead: Any, text: Any) -> dict[str, Any]:
    """Leave `text` on `bead` (`bd note`), the one line a task's history keeps of a correction. Raises
    Refused, having run nothing, for a bead that is not an id and a text that is empty, over its cap or
    holds a NUL character."""
    bead = _named(bead)
    text = _note_text(text)
    status, said = _ask(project, ["bd", "note", bead, text])
    return _answer("note", bead, status, said) if status else _answer("note", bead, 0, f"Noted on {bead}.")


def apply(project: Path, items: Any) -> dict[str, Any]:
    """Run a bulk request as one answer per item: each item is `{verb, bead, ...}` with the fields its verb
    takes (`create`: title, details, harness, parent; `edit`: any of FIELDS; `dep_add`/`dep_remove`: other;
    `close`: reason; `note`: text). Answers `{ok, items}` with `ok` true only when every item was done, and
    an item that failed carries its own refusal, so the ones after it still run. Raises Refused for a
    request that is not a list."""
    if not isinstance(items, list):
        raise Refused("a bulk request is a list of items")
    answers = [_one(project, item) for item in items]
    return {"ok": all(answer["ok"] for answer in answers), "items": answers}


def _one(project: Path, item: Any) -> dict[str, Any]:
    """One item of a bulk request, run as its verb: its answer, or its own refusal when av refused it."""
    if not isinstance(item, dict):
        return _answer("", "", 1, "an item is an object naming a verb")
    verb: str = item["verb"] if isinstance(item.get("verb"), str) else ""
    bead: str = item["bead"] if isinstance(item.get("bead"), str) else ""
    try:
        if verb == "create":
            return create(project, item.get("title"), item.get("details") or "", item.get("harness"), item.get("parent"))
        if verb == "edit":
            return edit(project, bead, **{key: item[key] for key in FIELDS if key in item})
        if verb in ("dep_add", "dep_remove"):
            return dep(project, bead, item.get("other"), verb == "dep_add")
        if verb in ("claim", "release", "reopen"):
            return {"claim": claim, "release": release, "reopen": reopen}[verb](project, bead)
        if verb == "close":
            return close(project, bead, item.get("reason") or "")
        if verb == "note":
            return note(project, bead, item.get("text"))
    except Refused as e:
        return _answer(verb, bead, 1, str(e))
    return _answer(verb, bead, 1, f"a verb is one of: {', '.join(BULK)}")


def _answer(verb: str, bead: str, status: int, said: str) -> dict[str, Any]:
    """`{ok, verb, bead, said}`: bd's words as they came, and "done" only when the call did it."""
    return {"ok": status == 0, "verb": verb, "bead": bead, "said": said}


def _ask(project: Path, argv: list[str]) -> tuple[int, str]:
    """One bd call: its exit status and what it printed, uncut, so a refusal reaches a caller as bd worded
    it. A bd that cannot be started or does not answer is -1 and says why."""
    try:
        status, printed = tracker.run(project, argv)
    except subprocess.TimeoutExpired:
        return -1, f"bd did not answer within {tracker.TIMEOUT:g} seconds"
    except OSError as e:
        return -1, f"bd could not be started: {e.strerror or e}"
    return status, printed.strip()


def _named(bead: Any) -> str:
    """`bead` when it could be an id the tracker holds: text, no leading dash, which bd reads as a flag.
    Raises Refused as for a bead the tracker does not hold. Whether it holds it is bd's to answer."""
    if not isinstance(bead, str) or not bead or bead.startswith("-"):
        raise Refused("the project's tracker holds no such bead")
    return bead


def _changes(fields: dict[str, Any]) -> list[str]:
    """The flags of one `bd update` for the fields given. Raises Refused for a field av does not write, a
    value outside its rule, and every field at once being empty of a change."""
    unknown = sorted(set(fields) - set(FIELDS))
    if unknown:
        raise Refused(f"a task's fields are: {', '.join(FIELDS)}; not {', '.join(unknown)}")
    argv: list[str] = []
    if "title" in fields:
        argv += ["--title", _title(fields["title"], "a task's title is not empty")]
    if "details" in fields:
        argv += ["--description", _details(fields["details"])]
    if "epic" in fields:
        argv += ["--parent", _epic(fields["epic"])]
    if "priority" in fields:
        argv += ["--priority", _priority(fields["priority"])]
    if "spec_id" in fields:
        argv += ["--spec-id", _line(fields["spec_id"], "a task's ticket is the path of one file, as text")]
    if "external_ref" in fields:
        argv += ["--external-ref", _line(fields["external_ref"], "a task's pull request is text, such as gh-9", empty="")]
    if "harness" in fields:
        harness = _harness(fields["harness"])
        argv += ["--unset-metadata", runs.HARNESS] if harness == harnesses.DEFAULT_HARNESS else ["--set-metadata", f"{runs.HARNESS}={harness}"]
    if not argv:
        raise Refused(f"an edit names a field to change: {', '.join(FIELDS)}")
    return argv


def _named_fields(fields: dict[str, Any]) -> list[str]:
    """The fields an edit changed, in the order FIELDS keeps them: what its answer names."""
    return [field for field in FIELDS if field in fields]


def _under(parent: Any) -> list[str]:
    """The options that make a new task a child of `parent`, none for None or "". Only a whole bead id
    reaches the argv, so a parent cannot be a flag or a path. Raises Refused for any other."""
    if parent in (None, ""):
        return []
    if not runs.is_bead(parent):
        raise Refused("a task's parent is the id of a bead, such as dotfiles-1a4")
    return ["--parent", parent]


def _title(value: Any, unset: str) -> str:
    """A task's title: text, one line, and no longer than its cap. `unset` is the rule an empty one breaks,
    which a create and an edit word differently. Raises Refused for any other."""
    if not isinstance(value, str) or not value.strip():
        raise Refused(unset)
    if len(value) > TITLE_CAP:
        raise Refused(f"a task's title holds at most {TITLE_CAP} characters")
    if any(unicodedata.category(c) == "Cc" for c in value):
        raise Refused("a task's title is one line: no line break or other control character")
    return value


def _details(value: Any) -> str:
    """A task's details as text, "" for None: within their cap and holding no NUL, which no argv carries.
    Raises Refused for any other."""
    value = "" if value is None else value
    if not isinstance(value, str):
        raise Refused("a task's details are text")
    if len(value) > DETAILS_CAP:
        raise Refused(f"a task's details hold at most {DETAILS_CAP} characters")
    if "\0" in value:
        raise Refused("a task's details hold no NUL character")
    return value


def _epic(value: Any) -> str:
    """The parent an edit sets: a whole bead id, or "" to take the task out of its epic."""
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not runs.is_bead(value):
        raise Refused("a task's epic is the id of a bead, such as dotfiles-1a4")
    return value


def _priority(value: Any) -> str:
    """A task's priority, as bd takes it: 0 to 4, or P0 to P4. Raises Refused for any other."""
    text = str(value).strip()
    if text[:1] in ("P", "p"):
        text = text[1:]
    if text not in "01234" or len(text) != 1:
        raise Refused("a task's priority is 0 to 4, as 0 or P0")
    return text


def _line(value: Any, rule: str, empty: str | None = None) -> str:
    """One line of text a flag carries, such as a ticket path or a pull request reference: `empty` lets ""
    through to clear it. Raises Refused, naming `rule`, for any other."""
    if not isinstance(value, str) or (value == "" and empty is None):
        raise Refused(rule)
    if any(unicodedata.category(c) == "Cc" for c in value):
        raise Refused(rule)
    return value


def _harness(value: Any) -> str:
    """A task's harness, `""` for the default: a row of acp's table, so a bead still naming a harness av no
    longer starts moves to a live one. Raises Refused for any other."""
    if value in (None, ""):
        return harnesses.DEFAULT_HARNESS
    if not isinstance(value, str) or value not in harnesses.HARNESSES:
        raise Refused(f"{value!r} is no harness av starts; one of {', '.join(harnesses.HARNESSES)}")
    return value


def _reason(value: Any) -> str:
    """The reason a close writes: `CLOSE_REASON` for none, else one line within its cap."""
    if value in (None, ""):
        return CLOSE_REASON
    if not isinstance(value, str) or len(value) > REASON_CAP:
        raise Refused(f"a close's reason is one line of at most {REASON_CAP} characters")
    if any(unicodedata.category(c) == "Cc" for c in value):
        raise Refused("a close's reason is one line: no line break or other control character")
    return value


def _note_text(value: Any) -> str:
    """The text a note leaves: text within the details' cap, holding no NUL. Raises Refused for an empty
    one and any other."""
    if not isinstance(value, str) or not value.strip():
        raise Refused("a note needs text")
    return _details(value)
