"""The windows group covers what its suite reads where tests/run.sh can run it (tests/suites.toml).

The static reader behind the suites map does not see PowerShell, so this runs windows/tests/run.ps1 in the
container with every tracked file's access time set back to 2000 and lists the files whose access time moved:
the ones the run read. Each must select the windows group, or a change to it would skip the suite that reads it.
Not seen: a path the run only checks for existence.
"""

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
import scope  # noqa: E402

SUITE = ("pwsh", "-NoProfile", "-File", "windows/tests/run.ps1")
# relatime moves an access time only when it is not after the modification time, hence the year 2000.
# Without trustctime=false git would take the new change times for edits and read every file to compare.
TRACE = r"""
git config core.trustctime false; sleep 2; git status >/dev/null 2>&1
git ls-files -z | xargs -0 touch -a -h -d '2000-01-01 00:00:00' 2>/dev/null
touch /tmp/stamp; sleep 1.1
"$@" >/tmp/suite.log 2>&1 || { tail -n 30 /tmp/suite.log; exit 1; }
echo @@READS
find . -path ./.git -prune -o -type f -anewer /tmp/stamp -print | sed 's|^\./||'
"""


@pytest.mark.e2e
def test_every_file_the_windows_suite_reads_selects_it():
    run = subprocess.run([str(REPO / "tests/container/run.sh"), "bash", "-c", TRACE, "trace", *SUITE],
                         capture_output=True, text=True, timeout=1200, check=False)
    if run.returncode == 3:
        pytest.skip("missing: docker (start Docker Desktop or colima start)")
    assert run.returncode == 0 and "@@READS\n" in run.stdout, run.stdout[-2000:] + run.stderr[-2000:]
    tracked = set(subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, timeout=30,
                                 check=True).stdout.splitlines())
    reads = sorted(set(run.stdout.split("@@READS\n", 1)[1].splitlines()) & tracked)
    assert "windows/tests/run.ps1" in reads, "the trace missed the suite's own entry point: access times did not move"
    suites_map = scope.load(scope.HERE / "suites.toml")
    missed = [path for path in reads if "windows" not in scope.select(
        [path], suites_map.groups, suites_map.untested, suites_map.everything, suites_map.e2e_only).groups]
    assert missed == [], "the windows suite reads these, and a change to them does not run it:\n" + "\n".join(missed)
