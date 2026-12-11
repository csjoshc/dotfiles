"""Docker-down excusal of container-stale units (lib/tools/push_gate.py).

Split from push_gate_test.py, which sits at the 600-line ratchet ceiling; the
scratch style and helpers mirror that file."""

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling

TREE = "1" * 40
SHA = "a" * 40
BRANCH = [("refs/heads/feature", SHA)]
TODAY = date(2030, 1, 1)
BOARD_UI = "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke"
CAP = '[[hub]]\npath = "src/hub.py"\nkind = "cap"\nreaders = 2\nreason = "keep bounded"\n'


MISSING_PREREQ = """
[[failure]]
kind = "missing_prereq"
match = "wsl"
why = "docker is unreachable"
follow_up = "rerun the wsl units once docker is back"
review_by = 2030-01-10
"""


def docker_gate(tmp_path, stale, allowlist=MISSING_PREREQ, down=True, launchers=("wsl",), own=None,
                board=False, give_own=True, **kw):
    if own is None:
        own = {name: [] for name in stale}
    extra = {"own_reasons_of": lambda _: own} if give_own else {}
    return push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: allowlist, lambda _: stale,
                           today=lambda: TODAY, touches_gate=lambda _: board,
                           smoke_of=lambda _: BOARD_UI.split(), source_of=lambda _: "av/web/src/",
                           docker_down=lambda: down, launchers_of=lambda _: set(launchers), **extra, **kw)


@pytest.mark.pure
def test_docker_down_with_exact_entries_excuses_only_container_staleness(tmp_path, capsys):
    stale = {"wsl": ["nested unit checks/sum.check: src/sum.sh"]}
    assert docker_gate(tmp_path, stale, launchers=("wsl", "windows")) == ""
    err = capsys.readouterr().err
    assert "refs/heads/feature" in err and "wsl" in err and "Docker unreachable" in err and "2030-01-10" in err
    # Excusal skips only the stale refusal: a hub refusal over the same tree still refuses.
    message = docker_gate(tmp_path, stale, hubs_of=lambda _: {"src/hub.py": ["a", "b", "c"]},
                          hub_budget_of=lambda _: CAP)
    assert "src/hub.py" in message and "no passing run on this commit" not in message
    capsys.readouterr()


@pytest.mark.pure
def test_docker_up_or_a_non_container_unit_still_refuses(tmp_path, capsys):
    stale = {"wsl": ["src/sum.sh"]}
    up = docker_gate(tmp_path, stale, down=False)
    assert "wsl" in up and "impact.py run" in up and "missing_prereq entry" not in up
    assert "excused" not in capsys.readouterr().err
    # Even with an exact entry, a stale unit the pushed tree does not launch is not excused.
    both = MISSING_PREREQ + MISSING_PREREQ.replace('match = "wsl"', 'match = "content"')
    message = docker_gate(tmp_path, {"wsl": ["src/sum.sh"], "content": ["file.txt"]}, allowlist=both,
                          own={"wsl": [], "content": []})
    assert "content" in message and "no passing run on this commit" in message
    capsys.readouterr()


@pytest.mark.pure
def test_an_expired_missing_prereq_entry_excuses_nothing(tmp_path, capsys):
    message = docker_gate(tmp_path, {"wsl": ["src/sum.sh"]},
                          allowlist=MISSING_PREREQ.replace("2030-01-10", "2029-12-31"))
    assert "'wsl' expired on 2029-12-31" in message and "rerun the wsl units once docker is back" in message
    assert "further commit" in message
    assert capsys.readouterr().err == "", "the refusal names the expired entry, so no second warning"


@pytest.mark.pure
@pytest.mark.parametrize("match", ["w*", "wsl/*", "wsl/", "*", "wsl::*?"])
def test_a_missing_prereq_match_with_a_wildcard_is_refused(match):
    with pytest.raises(ValueError, match="missing_prereq"):
        push_gate.entries(MISSING_PREREQ.replace('match = "wsl"', f'match = "{match}"'), TODAY)
    exact = MISSING_PREREQ.replace('match = "wsl"', 'match = "av/web/src/widget.test.jsx"')
    assert push_gate.entries(exact, TODAY)


@pytest.mark.pure
def test_excused_staleness_does_not_excuse_the_board(tmp_path, capsys):
    message = docker_gate(tmp_path, {"wsl": ["nested unit checks/sum.check: src/sum.sh"]}, board=True)
    assert "changes av/web/src/" in message and "extra gate smoke" in message
    assert "test-impact unit(s) have no passing run" not in message
    assert "Docker unreachable" in capsys.readouterr().err


@pytest.mark.pure
def test_docker_down_does_not_excuse_a_launchers_own_runner_change(tmp_path, capsys):
    refused = docker_gate(tmp_path, {"wsl": ["tests/run.sh"]}, own={"wsl": ["tests/run.sh"]})
    assert "tests/run.sh" in refused
    assert "no entry excuses a launcher's own changed inputs" in refused
    assert "rerun" in refused and "once Docker is back" in refused
    assert "excused" not in capsys.readouterr().err
    # The same launcher stale only by inside propagation excuses again (AC-1's other direction).
    assert docker_gate(tmp_path, {"wsl": ["nested unit checks/sum.check: src/sum.sh"]},
                       own={"wsl": []}) == ""
    assert "Docker unreachable" in capsys.readouterr().err
    # Without own_reasons_of there is no proof the staleness is propagated, so nothing is excused.
    refused = docker_gate(tmp_path, {"wsl": ["src/sum.sh"]}, give_own=False)
    assert "wsl" in refused and "no passing run on this commit" in refused
    capsys.readouterr()

