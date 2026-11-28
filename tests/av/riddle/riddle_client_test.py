"""The pure modules of a riddle note's page, run by a real node: each `client/*.test.mjs` is one case, run
with node's own test runner, and a case that fails shows what node printed."""

import shutil
import subprocess
from pathlib import Path

import pytest

# Found in the folder, so a new test file is a case with no edit here.
FILES = sorted((Path(__file__).parent / "client").glob("*.test.mjs"))
assert FILES, "no test file in client/: a folder that moved would otherwise pass as no case at all"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="missing: node")


@pytest.mark.parametrize("file", FILES, ids=[file.name.removesuffix(".test.mjs") for file in FILES])
def test_a_pure_module_of_the_page(file):
    assert NODE
    done = subprocess.run([NODE, "--test", str(file)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
