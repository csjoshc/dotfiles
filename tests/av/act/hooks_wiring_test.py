"""act/hooks.py: importing any one act submodule registers the hook listeners.

The lists were filled only at the end of act/landing.py, so a process that imported just
act/refresher.py or act/lifecycle.py (both tell hooks) ran with empty lists and silently
dropped owed/takeback/autocontinue listeners. Each case below is a fresh interpreter that
imports one entry module alone, then reads the four lists: in-process imports cannot show
this, because another test's imports have already loaded landing.
"""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
AV = HERE.parents[2] / "av"

# The listeners in the order landing.py wired them, as (module, qualname) names.
EXPECTED = {
    "STATUS": ["avlib.act.sent.status", "avlib.act.review.status", "avlib.act.autocontinue.status"],
    "ENDED": ["avlib.act.review.ended", "avlib.act.behind.ended", "avlib.act.plans.ended",
              "avlib.act.owed.ended", "avlib.act.sent.ended"],
    "REOPENED": ["avlib.act.plans.reopened", "avlib.act.owed.reopened"],
    "LOOKED": ["avlib.act.takeback.looked", "avlib.act.owed.looked"],
}


def _wired(entry: str) -> dict[str, list[str]]:
    """What a fresh interpreter that imports only `entry` holds in the four hook lists, by name."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r}); import {entry}\n"
        "from avlib.act import hooks\n"
        "for name in ('STATUS', 'ENDED', 'REOPENED', 'LOOKED'):\n"
        "    print(name, ','.join(f'{f.__module__}.{f.__qualname__}' for f in getattr(hooks, name)))\n"
    )
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"importing {entry} alone failed:\n{done.stderr}"
    wired: dict[str, list[str]] = {}
    for line in done.stdout.splitlines():
        name, _, names = line.partition(" ")
        wired[name] = names.split(",") if names else []
    return wired


@pytest.mark.parametrize("entry", ["avlib.act.refresher", "avlib.act.lifecycle",
                                   "avlib.act.landing", "avlib.act.hooks",
                                   "avlib.act.review", "avlib.act.press",
                                   "avlib.server"])
def test_importing_one_act_module_registers_every_listener(entry: str):
    assert _wired(entry) == EXPECTED


def _looked_after_settle() -> str:
    """The LOOKED listeners a fresh refresher-only interpreter holds after telling one look, as one line."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r}); import avlib.act.refresher\n"
        "from pathlib import Path\n"
        "from avlib.act import hooks\n"
        "hooks.settle(Path('.'), {'issues': []}, lambda project: None)\n"
        "print(','.join(f'{f.__module__}.{f.__qualname__}' for f in hooks.LOOKED))\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_a_telling_before_any_read_wires_the_lists():
    # refresher tells LOOKED through hooks.settle: a look that comes before anything read a list
    # must still reach the listeners, not an empty list.
    assert _looked_after_settle() == ",".join(EXPECTED["LOOKED"])
