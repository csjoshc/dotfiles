import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    monkeypatch.syspath_prepend(str(ROOT / "wezterm/herdr"))
    return (load("wsl/herdr_commands.py", "herdr_commands_context"),
            load("wezterm/herdr/attach.py", "herdr_attach_context"))


class Client:
    def __init__(self):
        self.env = {}
        self.moved = []

    def current(self):
        return {"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "w1:t1"}

    def call(self, method, **args):
        assert method == "pane.move", method
        self.moved.append(args)


@pytest.mark.pure
def test_to_window_moves_the_pane_into_a_new_space_on_the_same_server(modules):
    commands, _attach = modules
    client = Client()
    commands.run(["to-space"], {}, client)
    assert client.moved == [{"pane_id": "w1:p1", "destination": {"type": "new_workspace"}, "focus": True}]


# @pytest.mark.pure
# def test_to_window_binding_runs_the_space_macro():
#     bindings = json.loads((ROOT / "herdr/bindings.json").read_text())
#     assert [b["macro"] for b in bindings if b.get("behavior") == "pane.to_window"] == [["to-space"]]


# @pytest.mark.pure
# @pytest.mark.parametrize("args,start,executes", [([], True, True), (["--refresh"], False, False)])
# def test_attach_preserves_normal_and_refresh_entrypoints(modules, monkeypatch, args, start, executes):
#     _commands, attach = modules
#     calls, executed = [], []
#     monkeypatch.setattr(attach.sys, "argv", ["attach.py", *args])
#
#     def prepare(env, *, start=True):
#         calls.append(start)
#         return ["/owned/herdr", "--session", "dotfiles"], env
#
#     monkeypatch.setattr(attach, "prepare", prepare)
#     monkeypatch.setattr(attach.os, "execvpe", lambda *args: executed.append(args))
#     attach.main()
#     assert calls == [start]
#     assert bool(executed) == executes
