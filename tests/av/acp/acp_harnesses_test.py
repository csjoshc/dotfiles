"""The harness table (acp/harnesses.py): its rows, what each needs to start, Codex trust and the models a TUI used.
Pure: no process starts."""

import dataclasses
from pathlib import Path

import pytest
from avlib.acp import client, harnesses, supervisor

pytestmark = pytest.mark.pure


def test_the_opencode_row_reads_the_models_its_tui_last_used(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    models = harnesses.HARNESSES["opencode"].models
    assert models is not None and models() == []

    state = tmp_path / ".local" / "state" / "opencode" / "model.json"
    state.parent.mkdir(parents=True)
    state.write_text('{"recent": [{"providerID": "gw", "modelID": "fast"}, {"providerID": "local", "modelID": "q"}, 3]}')
    assert models() == ["gw/fast", "local/q"]

    state.write_text("not json")
    assert models() == []


def test_plain_opencode_row_replaces_g_opencode():
    # The launcher row is gone, not shadowed: the plain row runs `opencode acp` itself and hands the
    # session back to the TUI by the same id, so there is no second opencode row to pick by mistake.
    assert "g-opencode" not in harnesses.HARNESSES
    row = harnesses.HARNESSES["opencode"]
    assert (row.binary, row.args) == ("opencode", ("acp",))
    assert (row.adapter, row.binary_env) == ("", "")
    assert row.resume == ("opencode", "--session", "{session}")
    assert row.models is not None and row.gate


def _repository(top: Path) -> Path:
    """A main checkout with a linked worktree, laid out as git lays them out: (the worktree)."""
    (top / ".git" / "worktrees" / "p-1").mkdir(parents=True)
    (top / ".git" / "worktrees" / "p-1" / "commondir").write_text("../..\n")
    worktree = top / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {top / '.git' / 'worktrees' / 'p-1'}\n")
    return worktree


def test_codex_trust_is_offered_only_for_an_untrusted_repository_and_nothing_is_written(fake, tmp_path, monkeypatch):
    home = tmp_path / "codex-home"
    home.mkdir()
    trusted, other = (tmp_path / "trusted").resolve(), (tmp_path / "other").resolve()
    config = home / "config.toml"
    config.write_text(f'model = "gpt"\n\n[projects."{trusted}"]\ntrust_level = "trusted"\n')
    before = config.read_bytes()
    monkeypatch.setenv("CODEX_HOME", str(home))
    codex = harnesses.HARNESSES["codex"]
    worktree, untrusted = _repository(trusted), _repository(other)

    assert codex.trust_offer(worktree) is None
    assert codex.trust_offer(untrusted) == {"folder": str(other)}
    said = supervisor.start(client.AgentSpec(other, "p-1", untrusted, "codex"), "brief")
    assert isinstance(said, supervisor.Refusal) and str(other) in said.said
    assert fake.spawned == []
    assert supervisor.start(client.AgentSpec(other, "p-1", untrusted, "codex"), "brief", trust=True) == "sess-1"
    assert config.read_bytes() == before



def test_start_offers_only_codex_opencode_freebuff():
    # Start and New task both list acp's table, so its rows are the offers.
    assert list(harnesses.HARNESSES) == ["codex", "opencode", "freebuff-terminal"]


def test_available_says_why_a_harness_cannot_start(monkeypatch, tmp_path):
    monkeypatch.setattr(harnesses, "_find", lambda name: None)
    for row in harnesses.HARNESSES.values():
        assert row.available() == f"{row.binary} is not installed"

    monkeypatch.setattr(harnesses, "_find", lambda name: f"/opt/bin/{name}")
    monkeypatch.setattr(harnesses.runtime, "home", lambda: tmp_path / "runtime")
    assert harnesses.HARNESSES["codex"].available() == "the codex-acp adapter is not installed: run dt up av-runtime"

    (tmp_path / "runtime" / "node_modules" / ".bin").mkdir(parents=True)
    (tmp_path / "runtime" / "node_modules" / ".bin" / "codex-acp").touch()
    monkeypatch.setattr(harnesses, "_NODE", None)
    monkeypatch.setattr(harnesses.shutil, "which", lambda name: "/usr/bin/node" if name == "node" else None)
    monkeypatch.setattr(harnesses, "_ask", lambda argv: "v20.11.0" if argv[-1] == "--version" else None)
    assert harnesses.HARNESSES["codex"].available() == "the adapters need node 22 or later; found node 20"
    # Installed, but the merge gate not yet shown in its ACP sessions: not offered until it is.
    unproven = harnesses.Harness("omp", "omp", ("acp",))
    assert unproven.missing() == "" and unproven.available() == harnesses.UNPROVEN.format("omp")
    assert dataclasses.replace(unproven, gate=True).available() == ""
    # A terminal row is offered but never started: it says to take the task in a terminal.
    terminal = harnesses.HARNESSES["freebuff-terminal"]
    assert terminal.available() == harnesses.TERMINAL
    with pytest.raises(OSError):
        terminal.launch()
    # The plain opencode row starts `opencode acp` with no launcher: installed means startable.
    assert harnesses.HARNESSES["opencode"].missing() == ""
    assert harnesses.HARNESSES["opencode"].available() == ""
    assert harnesses.HARNESSES["opencode"].launch()[0][:2] == ["/opt/bin/opencode", "acp"]



def test_a_run_stored_as_g_opencode_reads_as_the_opencode_row(monkeypatch):
    # A run started under the deleted launcher row keeps its ACP session in metadata: both stored
    # reads resolve the old name to the plain row, so Resume and Copy attach treat it as opencode.
    from avlib import runs
    from avlib.act import lifecycle
    from avlib.board import state as board_state

    issue = {"id": "wb-1", "metadata": {"av_worktree": "/tmp/wb-1", "av_branch": "task/wb-1",
                                        "av_base": "main", "av_harness": "g-opencode",
                                        "av_session": "ses-1"}}
    assert board_state.harness(issue) == "opencode"
    run = runs.read(issue)
    assert run is not None and run.harness == "opencode"

    monkeypatch.setattr(harnesses, "_find", lambda name: f"/opt/bin/{name}")
    row, why = lifecycle.harness_row(run.harness)
    assert why == "" and row is harnesses.HARNESSES["opencode"]

    record = board_state.run_record(issue)
    assert record is not None and record["av_harness"] == "opencode"
    assert board_state.no_terminal(issue, {"runs": {"wb-1": record}}) == ""
    assert board_state.no_terminal(issue, {"runs": {}}) == ""


def test_every_row_is_a_harness_av_knows():
    from avlib import harness
    from avlib.board import state as board_state

    # The board's default harness is a row too: a task that names none still has one to start.
    assert {row.binary for row in harnesses.HARNESSES.values()} <= set(harness.NAMES) and board_state.DEFAULT_HARNESS in harnesses.HARNESSES

