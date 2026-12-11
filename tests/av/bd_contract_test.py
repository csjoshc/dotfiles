"""The contract between FakeBd (fake_bd.py) and the real `bd`: one script of calls, run on both.

`fixtures/recorded-bd-trace.json` is what the real `bd` answered to fake_bd.SCRIPT: each call's exit
status, and after it every bead's status, the ready set, each bead's metadata, the reason of each closed one, what
each bead the script created holds, and whether a create printed the new bead's id alone. The pure test holds the fake to that
recording on every edit; the e2e test records again with the installed `bd` and fails when it has
drifted from the file. To record again: `uv run python tests/av/bd_contract_test.py > tests/av/fixtures/recorded-bd-trace.json`.
"""

import json
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shutil

import fake_bd  # noqa: E402
from avlib import tasks  # noqa: E402

TRACE = Path(__file__).parent / "fixtures" / "recorded-bd-trace.json"


def record_real(root: Path) -> list[dict]:
    """fake_bd.SCRIPT against the installed bd, in a tracker of its own under `root`. No network."""

    def bd(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bd", *args], cwd=root, capture_output=True, text=True, timeout=120)

    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    assert bd("init", "--skip-agents", "--skip-hooks", "--prefix", "t").returncode == 0
    names: dict[str, str] = {}
    for name, kind, parent in fake_bd.SCAFFOLD:
        made = bd("q", name, "-t", kind, *(("--parent", names[parent]) if parent else ()))
        names[name] = made.stdout.split()[-1]
    for later, earlier in fake_bd.BLOCKS:
        assert bd("dep", "add", names[later], names[earlier]).returncode == 0
    called = {bead: name for name, bead in names.items()}

    def held() -> list[dict]:
        beads = [json.loads(line) for line in bd("export").stdout.splitlines() if line.strip()]
        return [b for b in beads if b.get("_type", "issue") == "issue"]

    def seen(beads: list[dict]) -> dict:
        return fake_bd.summary(beads, json.loads(bd("ready", "--json").stdout), called)

    beads = held()
    trace = [{"call": "scaffold", "status": 0, **seen(beads)}]
    for call in fake_bd.SCRIPT:
        before = beads
        done = bd(*_words(call, names, root))
        beads = held()
        # bd's refusals exit 1, but for 13: a status that did not match `--if-status`, which a Start reads.
        status = done.returncode if done.returncode == fake_bd.MISMATCH else min(done.returncode, 1)
        # What av reads of a call (core.run): its stdout, or its errors when it refused.
        printed = done.stdout if done.returncode == 0 else done.stderr or done.stdout
        trace.append({"call": " ".join(call), "status": status, **seen(beads), **_prints(call, printed, before, beads, called)})
    return trace


# The fields a history snapshot's Issue can hold that no comparison can: times, and the names of
# who committed and who owns the bead.
_VOLATILE = ("created_at", "updated_at", "closed_at", "started_at", "lease_expires_at", "heartbeat_at",
             "created_by", "owner")
# The assignees the script names on purpose. Any other assignee an Issue shows is the machine's bd
# actor, which the fake claims as "tester" (FakeBd._claim).
_ASSIGNED = {call[i + 1] for call in fake_bd.SCRIPT for i, w in enumerate(call[:-1]) if w == "--assignee"} - {""}


def _field(key: str, value: Any, name: dict[str, str]) -> Any:
    """An Issue field's value as a trace keeps it: a bead's id named as the script names it, the
    machine's bd actor as the fake names its claims."""
    if key == "id":
        return name.get(value, value)
    if key == "assignee" and value and value not in _ASSIGNED:
        return "tester"
    return value


def _prints(call: tuple[str, ...], printed: str, before: list[dict], after: list[dict], called: dict[str, str]) -> dict:
    """What a create or a history printed, as a trace keeps it. A create: "its id" when that is the new
    bead's id and nothing else. A history: the snapshots' Issues newest first, ids named as the script
    names them and the volatile fields out, consecutive duplicates collapsed (bd writes one commit a
    call but can write it twice). {} for any other call: what they print is not read."""
    if call[0] == "create":
        made = {b["id"] for b in after} - {b["id"] for b in before}
        return {"prints": "its id" if {printed.strip()} == made else printed}
    if call[0] != "history":
        return {}
    said = json.loads(printed)
    if not isinstance(said, list):  # "null" for a bead the tracker does not hold
        return {"prints": said}
    name = {**{b["id"]: f"{fake_bd.MADE}{b['title']}" for b in after if b["id"] not in called}, **called}
    snaps: list[dict] = []
    for entry in said:
        issue = {k: _field(k, v, name) for k, v in entry["Issue"].items() if k not in _VOLATILE}
        if not snaps or snaps[-1] != issue:
            snaps.append(issue)
    return {"prints": snaps}


def _words(call: tuple[str, ...], names: dict[str, str], root: Path) -> list[str]:
    """A call of the script as it is run: a name is its bead, and `@path` is that path under `root`."""
    return [str(root / word[1:]) if word.startswith("@") else names.get(word, word) for word in call]


@pytest.mark.pure
def test_the_fake_tracker_answers_the_script_as_the_recorded_bd_did(tmp_path: Path):
    recorded = json.loads(TRACE.read_text())
    bd = fake_bd.FakeBd(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    names = bd.scaffold()
    called = {bead: name for name, bead in names.items()}

    def held() -> list[dict]:
        return [json.loads(line) for line in bd.export().splitlines()]

    beads = held()
    trace = [{"call": "scaffold", "status": 0, **fake_bd.summary(beads, json.loads(bd.ready()), called)}]
    for call in fake_bd.SCRIPT:
        before = beads
        status = bd.run(["bd", *_words(call, names, tmp_path)])
        beads = held()
        seen = fake_bd.summary(beads, json.loads(bd.ready()), called)
        trace.append({"call": " ".join(call), "status": status, **seen, **_prints(call, bd.printed, before, beads, called)})
    assert [step["call"] for step in trace] == [step["call"] for step in recorded], "the recording is of another script: record again"
    for mine, theirs in zip(trace, recorded, strict=True):
        assert mine == theirs, f"after `bd {mine['call']}`"


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_the_installed_bd_still_answers_as_the_recording_says(tmp_path: Path):
    assert record_real(tmp_path) == json.loads(TRACE.read_text()), "bd changed: record again and bring FakeBd in line"


# The task write verbs: avlib.tasks against the installed bd, in a tracker of its own.

def _tracker(root: Path) -> Path:
    """A git repo with an empty bd tracker under `root`, as `bd init` makes one."""
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["bd", "init", "--skip-agents", "--skip-hooks", "--prefix", "t"], cwd=root, check=True, capture_output=True)
    return root


def _beads(root: Path) -> dict[str, dict]:
    """What the tracker exports now, by bead id."""
    out = subprocess.run(["bd", "export"], cwd=root, capture_output=True, text=True, check=True, timeout=120).stdout
    return {bead["id"]: bead for bead in (json.loads(line) for line in out.splitlines() if line.strip())}


def _deps(bead: dict) -> list[tuple[str, str]]:
    """A bead's dependencies as bd exports them: (depends_on_id, type)."""
    return [(dep["depends_on_id"], dep["type"]) for dep in bead.get("dependencies") or []]


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_task_write_verbs_against_real_bd(tmp_path: Path):
    """Each write verb leaves what bd exports, and answers the one shape {ok, verb, bead, said}."""
    repo = _tracker(tmp_path)

    made = tasks.create(repo, "the first task", "read the config")
    assert set(made) == {"ok", "verb", "bead", "said"} and made["ok"] and made["verb"] == "create"
    one, other = made["bead"], tasks.create(repo, "the other task")["bead"]
    epic = tasks.create(repo, "the epic")["bead"]
    assert (_beads(repo)[one]["title"], _beads(repo)[one]["description"]) == ("the first task", "read the config")

    # opencode is a live non-default harness row; g-omp exists only in fake-support tables.
    edited = tasks.edit(repo, one, title="the renamed task", details="new details", priority="1",
                        external_ref="gh-9", spec_id="tickets/one.md", epic=epic, harness="opencode")
    assert edited["ok"] and edited["verb"] == "edit" and edited["bead"] == one, edited
    bead = _beads(repo)[one]
    assert (bead["title"], bead["description"], bead["priority"], bead["external_ref"], bead["spec_id"]) == (
        "the renamed task", "new details", 1, "gh-9", "tickets/one.md")
    assert bead["metadata"] == {"av_harness": "opencode"} and _deps(bead) == [(epic, "parent-child")]
    # A field named empty is cleared, and the default harness is the absence of its key.
    assert tasks.edit(repo, one, epic="", external_ref="", harness="codex")["ok"]
    bead = _beads(repo)[one]
    assert not bead.get("external_ref") and "metadata" not in bead and _deps(bead) == []

    assert tasks.dep(repo, other, one)["ok"] and (one, "blocks") in _deps(_beads(repo)[other])
    assert tasks.note(repo, other, "half way")["ok"] and _beads(repo)[other]["notes"] == "half way"
    assert tasks.claim(repo, other)["ok"]
    claimed = _beads(repo)[other]
    assert claimed["status"] == "in_progress" and claimed["assignee"] and claimed["lease_expires_at"]
    assert tasks.release(repo, other)["ok"]
    released = _beads(repo)[other]
    assert released["status"] == "open" and not released.get("assignee")

    assert tasks.dep(repo, other, one, add=False)["ok"] and (one, "blocks") not in _deps(_beads(repo)[other])
    assert tasks.close(repo, other, "done with it")["ok"]
    assert (_beads(repo)[other]["status"], _beads(repo)[other]["close_reason"]) == ("closed", "done with it")
    # bd's own guard: a bead that is not in progress is refused, and nothing is written (nor reopened).
    refused = tasks.release(repo, other)
    assert refused["ok"] is False and refused["said"] and _beads(repo)[other]["status"] == "closed"
    assert tasks.reopen(repo, other)["ok"] and _beads(repo)[other]["status"] == "open"
    assert tasks.close(repo, epic)["ok"] and _beads(repo)[epic]["close_reason"] == tasks.CLOSE_REASON
    assert tasks.reopen(repo, epic)["ok"]


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_dep_refusal_sentence_preserved(tmp_path: Path):
    """A parent blocked by its descendant is a dependency bd refuses, and the sentence bd printed reaches
    the caller unchanged: the board's panel and `av task` show bd's words, not av's."""
    repo = _tracker(tmp_path)
    parent = tasks.create(repo, "the epic")["bead"]
    child = tasks.create(repo, "its task", "", None, parent)["bead"]

    refused = tasks.dep(repo, parent, child)

    direct = subprocess.run(["bd", "dep", "add", parent, child], cwd=repo, capture_output=True, text=True, timeout=120)
    assert direct.returncode != 0 and refused["ok"] is False and refused["verb"] == "dep_add"
    assert refused["said"] == refused["said"].strip()  # no cap, marker or prefix was added
    assert refused["said"] in direct.stderr
    assert child in refused["said"] and "descendant" in refused["said"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        print(json.dumps(record_real(Path(scratch)), indent=1))
