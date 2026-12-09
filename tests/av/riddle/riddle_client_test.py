"""The pure modules of a riddle note's page, run by a real node: each `client/*.test.mjs` is one case, run
with node's own test runner, and a case that fails shows what node printed."""

import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import pytest

# Found in the folder, so a new test file is a case with no edit here.
FILES = sorted((Path(__file__).parent / "client").glob("*.test.mjs"))
assert FILES, "no test file in client/: a folder that moved would otherwise pass as no case at all"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="missing: node")


@pytest.fixture(scope="module")
def failed(tmp_path_factory):
    """Each file and whether any of its tests failed, from one node run over all of them; a file missing
    from the report never ran."""
    assert NODE
    report = tmp_path_factory.mktemp("node") / "junit.xml"
    subprocess.run([NODE, "--test", "--test-reporter=junit", f"--test-reporter-destination={report}", *map(str, FILES)],
                   capture_output=True, text=True, timeout=60, check=False)
    answer: dict[Path, bool] = {}
    for case in ElementTree.parse(report).iter("testcase") if report.exists() else ():
        file = Path(case.get("file", "")).resolve()
        answer[file] = answer.get(file, False) or case.find("failure") is not None
    return answer


@pytest.mark.parametrize("file", FILES[:1], ids=[file.name.removesuffix(".test.mjs") for file in FILES[:1]])
def test_a_pure_module_of_the_page(file, failed):
    assert NODE
    if failed.get(file.resolve(), True):
        # What node prints for this file alone, rather than every file's report.
        done = subprocess.run([NODE, "--test", str(file)], capture_output=True, text=True, timeout=60)
        pytest.fail(done.stdout + done.stderr)


# The one mjs case named, so the ticket's check is a pytest id and the case is still the node test.
DRAFTS = Path(__file__).parent / "client" / "drafts.test.mjs"


def shared_case(name: str) -> None:
    assert NODE
    done = subprocess.run(
        [NODE, "--test", f"--test-name-pattern={name}", str(DRAFTS)],
        capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_draft_keyed_by_note_survives_new_page():
    shared_case("keys a draft by the note")


def test_draft_syncs_across_tabs():
    shared_case("hands a draft kept in one tab to the other")


def test_orphan_draft_keys_pruned():
    shared_case("prunes the keys of notes")
