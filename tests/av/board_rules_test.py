"""`av board`: the rules a feature adds from a module of its own (`board/state.py`'s `LABELS` and
`OFFERS`, `board/plans.py` and `board/reviews.py`), the board's public reads (`state_word`, `plan_of`,
`task_kept`, `export`, `attended`), and the `reviews` key `shape` answers. Pure."""

import importlib.util
import json
from pathlib import Path

import pytest
from avlib import acp, act, board, pulls
from avlib.board import plans, reviews
from board_support import _every_state, _issue, _shape, _started

pytestmark = pytest.mark.pure


def test_a_label_rule_speaks_after_the_built_in_labels(monkeypatch: pytest.MonkeyPatch):
    data = _every_state()
    monkeypatch.setattr(board.state, "LABELS", (lambda i, data, name: "a rule's words",))
    ready = next(i for i in data["issues"] if i["id"] == "p-ready")
    blocked = next(i for i in data["issues"] if i["id"] == "p-blocked")
    assert board.label(ready, data, "ready") == "a rule's words"
    # A built-in label speaks first: the rule is not asked for a task that waits on a blocker.
    assert board.label(blocked, data, "waiting") == "Waiting on ready"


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

    monkeypatch.setattr(board.state, "LABELS", (first, second, third))
    assert board.label(task, data, "ready") == "the second's words"
    assert asked == ["first", "second"]
    # When every rule answers "" the chip says the state's plain word.
    monkeypatch.setattr(board.state, "LABELS", (first, lambda i, data, name: ""))
    assert board.label(task, data, "ready") == "Ready"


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

    monkeypatch.setattr(board.state, "OFFERS", (first, second))
    assert board.actions(task, data) == ("one", "two")
    assert seen == [("reply", "diff", "terminal", "stop", "cancel"), ("one",)]


def test_a_rule_modules_action_joins_the_boards_actions(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(plans.ACTIONS, "plan_step", ("Plan step", "What a press on it does."))
    # A second copy is loaded by path: panel.py and the package hold the real ACTIONS by name.
    spec = importlib.util.spec_from_file_location(
        "board_state_second", Path(__file__).resolve().parents[2] / "av" / "avlib" / "board" / "state.py"
    )
    assert spec is not None and spec.loader is not None
    second = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(second)
    assert second.ACTIONS["plan_step"] == ("Plan step", "What a press on it does.")
    assert second.ACTIONS["start"] == board.ACTIONS["start"]


def test_a_press_on_an_action_a_rule_removed_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    issues = [_issue("p-1", status="in_progress", **_started("task/work"))]
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers.get(args[0]))
    monkeypatch.setattr(acp, "statuses", lambda project: {"p-1": {"status": "working"}})
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    ran: list[list[str]] = []

    def no_run(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        ran.append(argv)
        return 0, ""

    monkeypatch.setattr(act.press, "_run", no_run)
    monkeypatch.setattr(board.state, "OFFERS", (lambda i, data, name, so_far: tuple(a for a in so_far if a != "stop"),))
    with pytest.raises(act.Refused, match="^p-1 is Working now; Stop is not one of its actions$"):
        act.step(tmp_path, "stop", "p-1")
    assert ran == []


def test_the_live_children_rule_is_plans_offers(monkeypatch: pytest.MonkeyPatch):
    data = _shape(
        [_issue("p-epic"), _issue("p-child", deps=[("p-epic", "parent-child")])],
        ready=["p-epic"],
    )
    epic = next(i for i in data["issues"] if i["id"] == "p-epic")
    assert board.state.OFFERS == (plans.offers, reviews.offers)
    assert board.actions(epic, data) == ("cancel",)
    # With no rule in the chain the built-in answer stands: the rule that spoke is plans.offers.
    monkeypatch.setattr(board.state, "OFFERS", ())
    assert board.actions(epic, data) == ("start", "cancel")


def test_the_boards_public_names_import_from_the_package():
    assert board.label is board.state.label
    assert board.state_word is board.state.state_word
    assert board.plan_of is board.plans.plan_of
    assert board.attended is board.live.attended
    assert board.task_kept is board.paths.task_kept
    assert board.export is board.inputs.export
    for name in ("label", "state_word", "plan_of", "attended", "task_kept", "export"):
        assert name in board.__all__
    assert board.state_word("ready") == "Ready"
    assert board.plan_of({}, {}) == ""
    assert board.attended({}) is False
    assert board.shape("", "[]")["reviews"] == {}


def test_task_kept_and_export_answer_what_their_callers_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    kept = board.task_kept(tmp_path, "p-1")
    assert kept.name == "p-1.kept.json"
    assert kept.parent == Path(board.task_subject(tmp_path, "p-1")).parent
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: "the export" if args == ("export",) else None)
    assert board.export(tmp_path) == "the export"
