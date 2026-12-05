"""av on a Linux host: dt counts av and its runtime as this platform's on WSL and on native Linux, and WSL's
package lists carry what the av server runs. Starts dt on an empty home; installs nothing."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# dt tells WSL from native Linux by the kernel release (utils/tools/host_platform.py), and the machine
# these tests run on has only one of the two, so each run is given its release.
KERNELS = {"linux": "6.8.0-49-generic", "wsl": "6.6.36.3-microsoft-standard-WSL2"}


def dt_report(home: Path, kernel: str) -> dict:
    """`dt --json` over av's own components, on a machine with this kernel release and an empty home."""
    (home / "sitecustomize.py").write_text(
        "import os; u = os.uname(); "
        f"os.uname = lambda: os.uname_result((u.sysname, u.nodename, {kernel!r}, u.version, u.machine))\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
    env.update(HOME=str(home), PYTHONPATH=str(home), DT_MANIFEST=str(ROOT / "av/component.json"))
    done = subprocess.run([sys.executable, "-B", str(ROOT / "utils/tools/dt.py"), "--json"],
                          env=env, cwd=home, capture_output=True, text=True, timeout=60)
    assert done.stdout, done.stderr
    return json.loads(done.stdout)


def declared(path: str) -> list[str]:
    """The entries of a package list, as linux/lib/packages.sh reads them: no blank line, no comment."""
    return [line for line in (ROOT / path).read_text().splitlines() if line and not line.startswith("#")]


def rows(path: str) -> dict[str, str]:
    """A packages.tsv by command."""
    return {row.split("|")[0]: row for row in declared(path)}


@pytest.mark.skipif(sys.platform != "linux", reason="dt reads the kernel release on Linux only")
@pytest.mark.parametrize("platform", sorted(KERNELS))
def test_dt_counts_av_and_its_runtime_as_this_platforms(tmp_path, platform):
    report = dt_report(tmp_path, KERNELS[platform])
    assert report["host"]["runtime"] == platform
    found = {c["id"]: c for c in report["components"]}
    # Nothing was ever applied in this home, which is all dt can say of a component it does not skip.
    assert {cid: found[cid]["state"] for cid in ("av", "av-runtime")} == {"av": "unknown", "av-runtime": "unknown"}
    # The runtime's own check ran, and found none in the empty home.
    assert "MISSING av server venv" in found["av-runtime"]["check_output"]


def test_wsl_package_lists_declare_what_the_av_server_runs():
    """cmark-gfm renders a page, wslview opens it on Windows, and bd is the board's tracker: the row
    native Linux installs it from."""
    assert {"cmark-gfm", "wslu"} <= set(declared("wsl/packages.apt"))
    assert rows("wsl/packages.tsv").get("bd") == rows("linux/native/packages.tsv")["bd"]
