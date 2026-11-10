"""Hermetic Herdr/agentglass toggle contracts; no real server or GUI required."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wsl"))
import herdr_agentglass as subject  # noqa: E402
from herdr_backend import HerdrError  # noqa: E402


class FakeClient:
    def __init__(self, selected="w1:p1", panes=None, error=None):
        self.env = {"HOME": "/tmp"}
        self.selected = selected
        self.panes = panes or [
            {"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "t1", "cwd": "/work"},
            {"pane_id": "w1:p9", "workspace_id": "w1", "tab_id": "t2", "cwd": "/other"},
        ]
        self.error = error
        self.calls = []

    def current(self):
        return next(pane for pane in self.panes if pane["pane_id"] == self.selected)

    def call(self, method, **kwargs):
        self.calls.append((method, kwargs))
        if method == "pane.list":
            return {"panes": self.panes}
        if method == "plugin.pane.open":
            if self.error:
                raise self.error
            return {"plugin_pane": {"pane": {"pane_id": "w1:p3"}}}
        return {}


@pytest.fixture
def run_toggle():
    def run(client):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subject, "runtime_directory", return_value=Path(tmp)):
            subject.toggle(client)
        return client.calls
    return run


@pytest.mark.pure
def test_opens_upstream_entrypoint_as_nonfocused_right_split(run_toggle):
    calls = run_toggle(FakeClient())
    assert [name for name, _ in calls] == ["pane.list", "plugin.pane.open", "pane.report_metadata"]
    assert calls[1][1] == {
        "plugin_id": "agentglass", "entrypoint": "open", "placement": "split",
        "target_pane_id": "w1:p1", "direction": "right", "focus": False,
        "cwd": "/work", "env": {"AGH_TARGET": "w1:p1"},
    }
    assert calls[2][1]["tokens"] == {"dotfiles_inspector": "w1:p1"}


@pytest.mark.pure
def test_closes_only_marked_inspector_in_current_tab(run_toggle):
    client = FakeClient(panes=[
        {"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "t1", "cwd": "/work"},
        {"pane_id": "w1:p3", "workspace_id": "w1", "tab_id": "t1",
         "tokens": {"dotfiles_inspector": "w1:p1"}},
        {"pane_id": "w1:p4", "workspace_id": "w1", "tab_id": "t2",
         "tokens": {"dotfiles_inspector": "w1:p5"}},
    ])
    assert run_toggle(client) == [
        ("pane.list", {"workspace_id": "w1"}),
        ("plugin.pane.close", {"pane_id": "w1:p3"}),
    ]


@pytest.mark.pure
def test_toggling_from_inspector_closes_it(run_toggle):
    client = FakeClient(selected="w1:p3", panes=[
        {"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "t1", "cwd": "/work"},
        {"pane_id": "w1:p3", "workspace_id": "w1", "tab_id": "t1", "cwd": "/work",
         "tokens": {"dotfiles_inspector": "w1:p1"}},
    ])
    assert run_toggle(client)[-1] == ("plugin.pane.close", {"pane_id": "w1:p3"})


@pytest.mark.pure
def test_foreign_agentglass_pane_is_never_closed(run_toggle):
    client = FakeClient(panes=[
        {"pane_id": "w1:p1", "workspace_id": "w1", "tab_id": "t1", "cwd": "/work"},
        {"pane_id": "w1:p2", "workspace_id": "w1", "tab_id": "t1", "cwd": "/work"},
    ])
    assert "plugin.pane.open" in [method for method, _ in run_toggle(client)]
    assert "plugin.pane.close" not in [method for method, _ in client.calls]


@pytest.mark.pure
def test_missing_plugin_is_actionable_without_closing_agent(run_toggle):
    client = FakeClient(error=HerdrError("plugin.pane.open", "plugin_not_found"))
    with pytest.raises(ValueError, match="herdr plugin install"):
        run_toggle(client)
    assert "plugin.pane.close" not in [method for method, _ in client.calls]


@pytest.mark.pure
def test_marking_failure_rolls_back_new_inspector(run_toggle):
    client = FakeClient()
    old = client.call

    def fail(method, **kwargs):
        if method == "pane.report_metadata":
            client.calls.append((method, kwargs))
            raise HerdrError(method, "bad_metadata")
        return old(method, **kwargs)

    client.call = fail
    with pytest.raises(HerdrError):
        run_toggle(client)
    assert client.calls[-1] == ("plugin.pane.close", {"pane_id": "w1:p3"})
