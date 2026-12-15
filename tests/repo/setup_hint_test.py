"""After the first install every command is dt, so no message dt shows may send the user back to a bootstrap script.

Scans every line but comments in what dt's checks and `dt setup` run: the shell libraries and harness/. The root
scripts and the git guards are left out: they also speak before the first run, when dt is not on PATH yet.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAMED = re.compile(r"bootstrap(-wsl)?\.sh|re-?run bootstrap")


def test_no_message_dt_shows_names_a_bootstrap_script():
    files = [p for glob in ("utils/lib/*.sh", "lib/shell/*.sh", "lib/platform/*.sh", "linux/wsl/*.sh", "wsl/agents.sh", "harness/*.py") for p in ROOT.glob(glob)]  # scan-ok: whole-tree scan for bootstrap names in dt-shown messages; the moved agent hooks stay scanned
    named = [f"{p.relative_to(ROOT)}:{n}" for p in files for n, line in enumerate(p.read_text().splitlines(), 1)
             if not line.lstrip().startswith("#") and NAMED.search(line)]
    assert named == []
