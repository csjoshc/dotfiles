"""The contract between FakeBd (fake_bd.py) and the real `bd`: one script of calls, run on both.

`fixtures/recorded-bd-trace.json` is what the real `bd` answered to fake_bd.SCRIPT: each call's exit
status, and after it every bead's status, the ready set, each bead's metadata, the reason of each closed one, what
each bead the script created holds, and whether a create printed the new bead's id alone. The pure test holds the fake to that
recording on every edit; the e2e test records again with the installed `bd` and fails when it has
drifted from the file. To record again: `uv run python tests/av/bd_contract_test.py > tests/av/fixtures/recorded-bd-trace.json`.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_bd  # noqa: E402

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
        trace.append({"call": " ".join(call), "status": status, **seen(beads), **_prints(call, done.stdout, before, beads)})
    return trace


def _prints(call: tuple[str, ...], printed: str, before: list[dict], after: list[dict]) -> dict:
    """What a create printed, as a trace keeps it: "its id" when that is the new bead's id and nothing else.
    {} for any other call: what they print is not read."""
    if call[0] != "create":
        return {}
    made = {b["id"] for b in after} - {b["id"] for b in before}
    return {"prints": "its id" if {printed.strip()} == made else printed}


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
        trace.append({"call": " ".join(call), "status": status, **seen, **_prints(call, bd.printed, before, beads)})
    assert [step["call"] for step in trace] == [step["call"] for step in recorded], "the recording is of another script: record again"
    for mine, theirs in zip(trace, recorded, strict=True):
        assert mine == theirs, f"after `bd {mine['call']}`"


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_the_installed_bd_still_answers_as_the_recording_says(tmp_path: Path):
    assert record_real(tmp_path) == json.loads(TRACE.read_text()), "bd changed: record again and bring FakeBd in line"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        print(json.dumps(record_real(Path(scratch)), indent=1))
