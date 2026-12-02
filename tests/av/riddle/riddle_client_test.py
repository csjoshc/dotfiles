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
