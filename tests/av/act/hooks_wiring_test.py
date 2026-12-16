"""act/hooks.py: first use wires the hook listeners hooks owns; landing registers review's.

The lists were filled only at the end of act/landing.py, so a process that imported just
act/refresher.py or act/lifecycle.py (both tell hooks) ran with empty lists and silently
dropped owed/takeback/autocontinue listeners. Each case below is a fresh interpreter that
imports one entry module alone, then reads the four lists: in-process imports cannot show
this, because another test's imports have already loaded landing.

The split: hooks wires every listener whose module does not import hooks, on first use;
landing (the composition root every production entry loads first) registers review's two
listeners, because review was the back-edge. So an entry that never loads landing holds
exactly the non-review listeners, and landing/server hold the full lists in base order.

STATUS is the exception to restored delivery: lifecycle tells a change through press, which
has listeners only once hooks is imported and registers its getter. A lifecycle-only
interpreter keeps the change queued; it is delivered when the getter arrives, and the test
below proves that after a manual `set_status_listeners`. The real getter path is pinned too:
importing hooks (not landing) delivers a queued change to the list as it stands without
review, and landing registering review afterwards does not redeliver it. Reading a list, or
telling ENDED/REOPENED/LOOKED through hooks, still wires the lists hooks owns on first use.
"""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
AV = HERE.parents[2] / "av"

# The listeners in order, as (module, qualname) names. EXPECTED is the full set, held only
# where landing loaded (and so registered review's listeners); the other entries hold exactly
# the non-review listeners hooks wires itself.
EXPECTED = {
    "STATUS": ["avlib.act.sent.status", "avlib.act.review.status", "avlib.act.autocontinue.status"],
    "ENDED": ["avlib.act.review.ended", "avlib.act.behind.ended", "avlib.act.plans.ended",
              "avlib.act.owed.ended", "avlib.act.sent.ended"],
    "REOPENED": ["avlib.act.plans.reopened", "avlib.act.owed.reopened"],
    "LOOKED": ["avlib.act.takeback.looked", "avlib.act.owed.looked"],
}
EXPECTED_WITHOUT_REVIEW = {
    "STATUS": ["avlib.act.sent.status", "avlib.act.autocontinue.status"],
    "ENDED": ["avlib.act.behind.ended", "avlib.act.plans.ended",
              "avlib.act.owed.ended", "avlib.act.sent.ended"],
    "REOPENED": EXPECTED["REOPENED"],
    "LOOKED": EXPECTED["LOOKED"],
}
WITH_LANDING = {"avlib.act.landing", "avlib.server"}


def _expected(entry: str) -> dict[str, list[str]]:
    return EXPECTED if entry in WITH_LANDING else EXPECTED_WITHOUT_REVIEW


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
    assert _wired(entry) == _expected(entry)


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


def test_a_status_change_told_before_hooks_loads_is_delivered_when_it_does():
    """lifecycle alone never imports hooks, so press has no STATUS getter yet: a change told then
    is kept and told once the getter arrives, in order - never dropped."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.lifecycle\n"
        "from pathlib import Path\n"
        "from avlib.act import press\n"
        "assert 'avlib.act.hooks' not in sys.modules\n"
        "press.status_changed(Path('.'), 'bead-1', {'status': 'idle'})\n"
        "press.status_changed(Path('.'), 'bead-1', {'status': 'working'})\n"
        "told = []\n"
        "press.set_status_listeners(lambda: [lambda project, key, status: told.append(status['status'])])\n"
        "import time\n"
        "for _ in range(500):\n"
        "    if len(told) == 2:\n"
        "        break\n"
        "    time.sleep(0.01)\n"
        "print(told, 'hooks' if 'avlib.act.hooks' in sys.modules else 'no-hooks')\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "['idle', 'working'] no-hooks", done.stdout


def test_queued_status_told_without_review_is_not_redelivered_when_landing_loads_late():
    """The real getter path, no manual one: a change queued under lifecycle is told when
    hooks (not landing) loads, to the STATUS list as it stands - sent and autocontinue,
    no review - and landing registering review afterwards does not redeliver it: review
    hears only the next change. Recorders stand in for the three STATUS listeners (patched
    onto their modules before hooks wires / landing registers them) so who was told is
    observable without their side effects; the one press teller tells in queue order, so
    the second change reaching review last proves the first was already consumed."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.lifecycle\n"
        "from pathlib import Path\n"
        "from avlib.act import press\n"
        "assert 'avlib.act.hooks' not in sys.modules and 'avlib.act.landing' not in sys.modules\n"
        "press.status_changed(Path('.'), 'bead-1', {'status': 'idle'})\n"
        "told = []\n"
        "def hear(name):\n"
        "    def listener(project, key, status):\n"
        "        told.append((name, key, status['status'] if status else None))\n"
        "    return listener\n"
        "from avlib.act import autocontinue, sent\n"
        "sent.status = hear('sent')\n"
        "autocontinue.status = hear('autocontinue')\n"
        "assert 'avlib.act.hooks' not in sys.modules\n"
        "from avlib.act import hooks\n"
        "assert 'avlib.act.landing' not in sys.modules\n"
        "import time\n"
        "for _ in range(500):\n"
        "    if len(told) == 2:\n"
        "        break\n"
        "    time.sleep(0.01)\n"
        "print('before-landing', told)\n"
        "from avlib.act import review\n"
        "review.status = hear('review')\n"
        "import avlib.act.landing\n"
        "print('status-after-landing-is-full', hooks.STATUS == [sent.status, review.status, autocontinue.status])\n"
        "press.status_changed(Path('.'), 'bead-1', {'status': 'working'})\n"
        "for _ in range(500):\n"
        "    if len(told) == 5:\n"
        "        break\n"
        "    time.sleep(0.01)\n"
        "print('final', told)\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "before-landing [('sent', 'bead-1', 'idle'), ('autocontinue', 'bead-1', 'idle')]" in done.stdout, done.stdout
    assert "status-after-landing-is-full True" in done.stdout, done.stdout
    assert done.stdout.strip().endswith(
        "final [('sent', 'bead-1', 'idle'), ('autocontinue', 'bead-1', 'idle'), "
        "('sent', 'bead-1', 'working'), ('review', 'bead-1', 'working'), "
        "('autocontinue', 'bead-1', 'working')]"), done.stdout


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
    assert _ended_after_first_tell(entry) == _expected(entry)["ENDED"]


def test_a_telling_before_any_read_wires_the_lists():
    # refresher tells LOOKED through hooks.settle: a look that comes before anything read a list
    # must still reach the listeners, not an empty list.
    assert _looked_after_settle() == ",".join(EXPECTED["LOOKED"])


def test_register_merges_at_index_into_a_filled_list_and_leaves_a_caller_list():
    """landing's registration merges at its index into a list hooks filled, and never
    overwrites (or inserts into) a list a caller already set."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.refresher\n"
        "from avlib.act import hooks\n"
        "def mine(project, key, status):\n    pass\n"
        "def extra(project, data, changed):\n    pass\n"
        "hooks.STATUS = [mine]\n"
        "import avlib.act.landing\n"
        "from avlib.act import review\n"
        "assert hooks.STATUS == [mine], hooks.STATUS\n"
        "assert hooks.ENDED[0] is review.ended, hooks.ENDED\n"
        "hooks.register('LOOKED', 1, extra)\n"
        "assert hooks.LOOKED[1] is extra, hooks.LOOKED\n"
        "print('ok')\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith("ok")


def test_register_same_index_registrations_apply_in_order_and_dedupe():
    """Two registrations at one index end with the later first (each inserts at the index, in
    registration order), and re-registering a listener already in the list is a no-op."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.refresher\n"
        "from avlib.act import hooks\n"
        "def first(project, data, changed):\n    pass\n"
        "def second(project, data, changed):\n    pass\n"
        "hooks.register('LOOKED', 1, first)\n"
        "hooks.register('LOOKED', 1, second)\n"
        "hooks.register('LOOKED', 1, first)\n"
        "print(','.join(f.__qualname__ for f in hooks.LOOKED))\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "looked,second,first,looked", done.stdout


def test_register_into_a_replaced_list_is_dropped_loudly_not_silently():
    """A caller-replaced list is told as it stands, but the dropped registration is named on
    stdout (press.tell's convention) instead of vanishing without trace."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r})\n"
        "import avlib.act.refresher\n"
        "from avlib.act import hooks\n"
        "def mine(project, data, changed):\n    pass\n"
        "def extra(project, data, changed):\n    pass\n"
        "hooks.LOOKED = [mine]\n"
        "hooks.register('LOOKED', 0, extra)\n"
        "print('list', [f.__qualname__ for f in hooks.LOOKED])\n"
    )
    # boundary reason: only a fresh interpreter proves which modules its import loaded
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "was dropped" in done.stdout and "LOOKED" in done.stdout, done.stdout
    assert done.stdout.strip().endswith("list ['mine']"), done.stdout
