"""Loading this directory's conftest loads no av code. Every test file here loads it, and test-impact reruns
a file's tests when a file they loaded changes: with the server imported at the top of it, a change to any
module the server reads reran every file here."""

import subprocess
import sys
from pathlib import Path

LOADED = "import sys, conftest; print(*sorted(m for m in sys.modules if m.split('.')[0] in ('av', 'avlib')))"


def test_the_conftest_loads_no_av_module():
    done = subprocess.run([sys.executable, "-B", "-c", LOADED], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout.split()) == (0, []), done.stderr
