"""codex delivery against a stand-in for its CLI. In-process, pure."""

import subprocess
import time
from datetime import UTC, datetime
from typing import Any

import pytest
from avlib import codex, deliver, pulls, registry, threads
from avlib.acp import client, supervisor
from avlib.act import messages
from avlib.board import inputs, paths
from fake_acp import FakeAgent
from fake_bd import FakeBd, answer_reads, answer_writes

pytestmark = pytest.mark.pure


@pytest.fixture()
def cli(monkeypatch):
    """An installed codex: records the argv and CODEX_HOME of each run, and exits `code`."""
    seen: dict[str, Any] = {"runs": [], "code": 0}

    def run(argv, **given):
        seen["runs"].append((argv, given["env"].get("CODEX_HOME")))
        if seen["code"] is None:
            raise subprocess.TimeoutExpired(argv, given["timeout"])
        return subprocess.CompletedProcess(argv, seen["code"], "", "no rollout found for thread id thread-1")

    monkeypatch.setattr(codex.shutil, "which", lambda name: "/opt/bin/codex")
    monkeypatch.setattr(codex.subprocess, "run", run)
    return seen


def file_request(subject, text, home=None):
    """File a request on a page a codex session opened; (agent connected, request status)."""
    subject.write_text("x")
    deliver.show(str(subject), registry.SessionIdentity("thread-1", "codex", config_dir=home))
    result = deliver.submit_request(str(subject), "chat", text)
    return result["agentConnected"], threads.Thread(str(subject)).requests[result["request"]["id"]].status


def test_request_reaches_the_thread_through_its_queue(cli, tmp_path):
    assert file_request(tmp_path / "doc.md", "shorten this") == (True, "waiting")
    [(argv, _)] = cli["runs"]
    assert argv[:5] == ["/opt/bin/codex", "queue", "--thread", "thread-1", "--message"]
    assert "shorten this" in argv[5] and len(argv) == 6


def test_request_goes_to_the_home_the_session_runs_in(cli, tmp_path, monkeypatch):
    # The server keeps the environment of whichever session started it, which may be another home.
    monkeypatch.setenv("CODEX_HOME", "/the/servers/own")
    assert file_request(tmp_path / "work.md", "shorten this", home="/profiles/work")[0]
    assert file_request(tmp_path / "plain.md", "shorten this")[0]
    assert [home for _, home in cli["runs"]] == ["/profiles/work", None]



@pytest.mark.parametrize("code", [1, None], ids=["no such thread", "no answer"])
def test_request_codex_does_not_take_stays_held(cli, tmp_path, code):
    cli["code"] = code
    assert file_request(tmp_path / "doc.md", "shorten this") == (False, "held")



def test_no_cli_means_no_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(codex.shutil, "which", lambda name: None)
    assert file_request(tmp_path / "doc.md", "shorten this") == (False, "held")
    assert registry.bound(str(tmp_path / "doc.md")) == "thread-1"



def test_a_codex_home_is_not_searched_for_claude_inboxes():
    registry.note_session(registry.SessionIdentity("thread-1", "codex", config_dir="/profiles/work"))
    assert registry.config_dirs() == []



def test_a_session_held_over_acp_takes_a_post_through_the_client(cli, tmp_path, monkeypatch):
    fake = FakeAgent(session="thread-1")
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    monkeypatch.setattr(supervisor, "_HOST", True)
    (tmp_path / "wt").mkdir()
    try:
        assert supervisor.start(client.AgentSpec(tmp_path, "p-1", tmp_path / "wt", "codex"), "the brief", trust=True) == "thread-1"

        assert file_request(tmp_path / "doc.md", "shorten this") == (True, "waiting")
        end = time.monotonic() + 5
        while len(fake.prompts()) < 2 and time.monotonic() < end:
            time.sleep(0.005)
        assert fake.prompts()[0] == "the brief" and "shorten this" in fake.prompts()[1]
        assert cli["runs"] == []
    finally:
        supervisor.end_all(0.5)

    assert file_request(tmp_path / "other.md", "and this") == (True, "waiting")
    [(argv, _)] = cli["runs"]
    assert argv[1:4] == ["queue", "--thread", "thread-1"] and "and this" in argv[5]



def test_a_reply_to_a_session_in_the_terminal_goes_through_the_harness_delivery(cli, tmp_path, monkeypatch):
    bd = FakeBd(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    worktree = tmp_path / ".worktrees" / "t-1"
    tab = "window:1 block:1"
    run = {"av_worktree": str(worktree), "av_branch": "task/t-1", "av_base": "main", "av_harness": "codex",
           "av_session": "thread-1", "av_terminal": tab}
    bead = bd.create("one task", metadata=run)
    assert bd.run(f"bd update {bead} --status in_progress") == 0
    answer_reads(monkeypatch, lambda project, *args: bd.answer(project, *args))
    monkeypatch.setattr(inputs, "fix", lambda project, argv: bd.run(argv) == 0)
    answer_writes(monkeypatch, lambda project, argv: (bd.run(argv), ""))
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    monkeypatch.setattr(supervisor, "offers", lambda project: {})
    monkeypatch.setattr(supervisor, "_HOST", True)
    spawned = []
    monkeypatch.setattr(supervisor, "_spawn", lambda row, cwd: spawned.append(cwd))
    # The start bound the task's subject to its session, as act.lifecycle._bound does.
    registry.note_session(registry.SessionIdentity("thread-1", "codex", cwd=str(worktree)))
    registry.bind(paths.task_subject(tmp_path, bead), "thread-1")

    answer = messages.reply(tmp_path, bead, "Use the second parser.")

    assert answer["done"] and answer["agentConnected"], answer
    [(argv, _)] = cli["runs"]
    assert argv[1:4] == ["queue", "--thread", "thread-1"] and "Use the second parser." in argv[5]
    assert spawned == [] and not supervisor.holds("thread-1")

