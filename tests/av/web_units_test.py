"""The board client's vitest units and the doc-edit box test, in two Vitest starts: every non-riddle
`av/web/src/**/*.test.{js,jsx}`, through av/web/test-components.sh on the runtime `dt up av-runtime` installed.
The riddle views have their own wrapper (tests/av/riddle/riddle_components_test.py)."""

import os
import pwd
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "av" / "web"
SRC = WEB / "src"
# Found in the folder, so a new test file runs with no edit here.
FILES = sorted(f for f in [*SRC.rglob("*.test.js"), *SRC.rglob("*.test.jsx")]
               if SRC / "riddle" not in f.parents and "node_modules" not in f.parts)
NEEDED = ("vitest", "happy-dom", "@testing-library/react", "@testing-library/jest-dom")


@pytest.mark.pure
def test_the_board_units_and_the_box_test_are_found():
    names = {f.relative_to(SRC).as_posix() for f in FILES}
    assert "edit-box.test.jsx" in names
    assert {"state/store.test.js", "state/selectors.test.js"} <= names


# One Vitest start is over a second, so this sits in the slow tier: tests/run.sh and --strict run it.
@pytest.mark.slow
def test_every_board_unit_passes():
    if not shutil.which("node"):
        pytest.skip("missing: node")
    # HOME is a fresh directory in every test (the root conftest.py); the packages are under the real one.
    home = pwd.getpwuid(os.getuid()).pw_dir
    packages = Path(home) / ".local/share/av/web/node_modules"
    if not all((packages / name / "package.json").exists() for name in NEEDED):
        pytest.skip("missing: the client's packages (dt up av-runtime)")
    # The suite runs every component file, in two Vitest starts: one start takes 100 to 250 s on the
    # small host depending on load, so a single capped run flakes. Each half keeps its own cap, still
    # only catching a hang, and the counts must add up to every file.
    halves = [FILES[: (len(FILES) + 1) // 2], FILES[(len(FILES) + 1) // 2:]]
    # An empty half would call test-components.sh with no files, which runs every file instead.
    assert all(halves), "the board units must split into two non-empty halves"
    ran = 0
    for half in halves:
        done = subprocess.run([WEB / "test-components.sh", *map(str, half)],
                              env={**os.environ, "HOME": home, "NO_COLOR": "1"},
                              capture_output=True, text=True, timeout=240, check=False)
        assert done.returncode == 0, done.stdout + done.stderr
        # Vitest drops a named file its include does not match, so count what it ran.
        assert f"Test Files  {len(half)} passed" in done.stdout, done.stdout
        ran += len(half)
    assert ran == len(FILES)

