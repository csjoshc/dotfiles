"""`av board`: the rules a feature adds from a module of its own (`state`'s `LABELS` and
`OFFERS`, `plans` and `reviews`), the board's public reads (`state_word`, `plan_of`,
`task_kept`, `export`, `attended`), and the `reviews` key `shape` answers. Pure."""


import importlib.util
import json
from pathlib import Path

import pytest
from avlib import pulls
from avlib.acp import supervisor
from avlib.act import press
from avlib.act.landing import step
from avlib.board import live, paths, plans, reviews, state
from board_support import _every_state, _issue, _shape, _started
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


def test_a_label_rule_speaks_after_the_built_in_labels(monkeypatch: pytest.MonkeyPatch):
    data = _every_state()
    monkeypatch.setattr(state, "LABELS", (lambda i, data, name: "a rule's words",))
    ready = next(i for i in data["issues"] if i["id"] == "p-ready")
    blocked = next(i for i in data["issues"] if i["id"] == "p-blocked")
    assert state.label(ready, data, "ready") == "a rule's words"
    # A built-in label speaks first: the rule is not asked for a task that waits on a blocker.
    assert state.label(blocked, data, "waiting") == "Waiting on ready"


def test_label_rules_are_asked_in_order_then_the_plain_word(monkeypatch: pytest.MonkeyPatch):
    task = next(i for i in _every_state()["issues"] if i["id"] == "p-ready")
    data = _every_state()
    asked: list[str] = []

    def first(i: dict, data: dict, name: str) -> str:
        asked.append("first")
        return ""

    def second(i: dict, data: dict, name: str) -> str:
        asked.append("second")
        return "the second's words"

    def third(i: dict, data: dict, name: str) -> str:
        asked.append("third")
        return "the third's words"

    monkeypatch.setattr(state, "LABELS", (first, second, third))
    assert state.label(task, data, "ready") == "the second's words"
    assert asked == ["first", "second"]
    # When every rule answers "" the chip says the state's plain word.
    monkeypatch.setattr(state, "LABELS", (first, lambda i, data, name: ""))
    assert state.label(task, data, "ready") == "Ready"



def test_offer_rules_are_a_chain(monkeypatch: pytest.MonkeyPatch):
    data = _every_state()
    task = next(i for i in data["issues"] if i["id"] == "p-working")
    seen: list[tuple[str, ...]] = []

    def first(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
        seen.append(so_far)
        return ("one",)

    def second(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
        seen.append(so_far)
        return (*so_far, "two")

    monkeypatch.setattr(state, "OFFERS", (first, second))
    assert state.actions(task, data) == ("one", "two")
    assert seen == [("reply", "diff", "open", "terminal", "stop", "cancel"), ("one",)]



def test_a_rule_modules_action_joins_the_boards_actions(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(plans.ACTIONS, "plan_step", ("Plan step", "What a press on it does."))
    # A second copy is loaded by path: panel.py and the package hold the real ACTIONS by name.
    spec = importlib.util.spec_from_file_location(  # link-ok: second-copy load is the behavior under test
        "board_state_second", Path(__file__).resolve().parents[2] / "av" / "avlib" / "board" / "state.py"
    )
    assert spec is not None and spec.loader is not None
    second = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(second)
    assert second.ACTIONS["plan_step"] == ("Plan step", "What a press on it does.")
    assert second.ACTIONS["start"] == state.ACTIONS["start"]



def test_a_press_on_an_action_a_rule_removed_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    issues = [_issue("p-1", status="in_progress", **_started("task/work"))]
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    answer_reads(monkeypatch, lambda project, *args: answers.get(args[0]))
    monkeypatch.setattr(supervisor, "statuses", lambda project: {"p-1": {"status": "working"}})
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    ran: list[list[str]] = []

    def no_run(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        ran.append(argv)
        return 0, ""

    monkeypatch.setattr(press, "call", no_run)
    monkeypatch.setattr(state, "OFFERS", (lambda i, data, name, so_far: tuple(a for a in so_far if a != "stop"),))
    with pytest.raises(press.Refused, match="^p-1 is Working now; Stop is not one of its actions$"):
        step(tmp_path, "stop", "p-1")
    assert ran == []



def test_the_live_children_rule_is_plans_offers(monkeypatch: pytest.MonkeyPatch):
    data = _shape(
        [_issue("p-epic"), _issue("p-child", deps=[("p-epic", "parent-child")])],
        ready=["p-epic"],
    )
    epic = next(i for i in data["issues"] if i["id"] == "p-epic")
    assert state.OFFERS == (plans.offers, reviews.offers)
    assert state.actions(epic, data) == ("cancel",)
    # With no rule in the chain the built-in answer stands: the rule that spoke is plans.offers.
    monkeypatch.setattr(state, "OFFERS", ())
    assert state.actions(epic, data) == ("start", "cancel")



def test_the_boards_public_names_live_on_their_submodules():
    from avlib import board

    # The package init re-exports nothing: each public name is read on its owning submodule.
    for name in ("label", "state_word", "plan_of", "attended", "task_kept"):
        assert not hasattr(board, name), name
    assert state.state_word("ready") == "Ready"
    assert plans.plan_of({}, {}) == ""
    assert live.attended({}) is False
    assert state.shape("", "[]")["reviews"] == {}



def test_task_kept_answers_what_its_callers_read(tmp_path: Path):
    kept = paths.task_kept(tmp_path, "p-1")
    assert kept.name == "p-1.kept.json"
    assert kept.parent == Path(paths.task_subject(tmp_path, "p-1")).parent

