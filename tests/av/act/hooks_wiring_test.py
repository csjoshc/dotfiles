"""act/hooks.py: importing any one act submodule registers the hook listeners.

The lists were filled only at the end of act/landing.py, so a process that imported just
act/refresher.py or act/lifecycle.py (both tell hooks) ran with empty lists and silently
dropped owed/takeback/autocontinue listeners. Each case below is a fresh interpreter that
imports one entry module alone, then reads the four lists: in-process imports cannot show
this, because another test's imports have already loaded landing.

STATUS is the exception to restored delivery: lifecycle tells a change through press, which
has listeners only once hooks is imported and registers its getter. A lifecycle-only
interpreter keeps no such delivery; the guarantee press keeps there is loud instead of
silent - the first change told with no listeners wired is logged once, as `press.show` logs
an unwired refresh. Reading a list, or telling ENDED/REOPENED/LOOKED through hooks, still
wires every list on first use.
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


def test_show_without_landing_wired_warns_instead_of_silently_skipping_the_refresh():
    """A press reaching show() through messages alone (landing never imported) is told
    loudly that no refresh was wired, instead of the page silently staying as it was."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.messages\n"
        "from pathlib import Path\n"
        "from avlib.act import press\n"
        "press.show(Path('.'))\n"
        "press.show(Path('.'))\n"
        "print('landing' if 'avlib.act.landing' in sys.modules else 'no-landing')\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "no refresh wired (landing not imported)" in done.stdout
    assert done.stdout.count("no refresh wired") == 1, "the warning is told once, not per press"
    assert done.stdout.strip().endswith("no-landing")


def test_show_refreshes_once_landing_has_wired_it():
    """Importing landing (the dispatch every board press goes through) wires refresher
    into press.show: the next show asks the board's own refresh, seen=True."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "from pathlib import Path\n"
        "from avlib.act import refresher\n"
        "calls = []\n"
        "refresher.refresh = lambda project, seen=False: calls.append(seen) or True\n"
        "import avlib.act.landing\n"
        "from avlib.act import press\n"
        "press.show(Path('.'))\n"
        "print(calls)\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith("[True]"), done.stdout


def test_a_status_change_with_no_listeners_wired_warns_once_instead_of_vanishing():
    """lifecycle alone never imports hooks, so press has no STATUS getter wired: the first
    change told is logged once and no listener is told, instead of vanishing silently. The
    subprocess waits on press's private warned flag only to sync with the teller thread."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.lifecycle\n"
        "from pathlib import Path\n"
        "from avlib.act import press\n"
        "assert 'avlib.act.hooks' not in sys.modules\n"
        "press.status_changed(Path('.'), 'bead-1', {'status': 'idle'})\n"
        "press.status_changed(Path('.'), 'bead-1', {'status': 'working'})\n"
        "import time\n"
        "for _ in range(500):\n"
        "    if press._warned_no_status_listeners:\n"
        "        break\n"
        "    time.sleep(0.01)\n"
        "print('hooks' if 'avlib.act.hooks' in sys.modules else 'no-hooks')\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "no STATUS listeners wired (hooks not imported)" in done.stdout
    assert done.stdout.count("no STATUS listeners wired") == 1, "the warning is told once, not per change"
    assert done.stdout.strip().endswith("no-hooks")


def _ended_after_first_tell(entry: str) -> list[str]:
    """The ENDED listeners after a first tell, in an interpreter that imported only `entry`."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r}); import {entry}\n"
        "from pathlib import Path\n"
        "from avlib.act import hooks\n"
        "hooks.task_ended(Path('.'), {}, 'cancel', '')\n"
        "print('ENDED=' + ','.join(f'{f.__module__}.{f.__qualname__}' for f in hooks.ENDED))\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"importing {entry} alone failed:\n{done.stderr}"
    # Listener failures are told on stdout too; the marked line is the answer.
    marked = [line for line in done.stdout.splitlines() if line.startswith("ENDED=")]
    assert marked, done.stdout
    names = marked[0].removeprefix("ENDED=")
    return names.split(",") if names else []


@pytest.mark.parametrize("entry", ["avlib.act.refresher", "avlib.act.lifecycle",
                                   "avlib.act.landing", "avlib.act.hooks",
                                   "avlib.act.review", "avlib.act.press",
                                   "avlib.server"])
def test_a_first_tell_from_any_entrypoint_wires_the_lists(entry: str):
    # No list is read before the tell: entrypoints that tell hooks directly (refresher's
    # settle, lifecycle's ends) must reach wired lists on that first tell alone.
    assert _ended_after_first_tell(entry) == EXPECTED["ENDED"]


def test_a_telling_before_any_read_wires_the_lists():
    # refresher tells LOOKED through hooks.settle: a look that comes before anything read a list
    # must still reach the listeners, not an empty list.
    assert _looked_after_settle() == ",".join(EXPECTED["LOOKED"])
