"""codex delivery against a stand-in for its CLI. In-process, pure."""

import subprocess
from typing import Any

import pytest
from avlib import codex, deliver, registry, threads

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
    deliver.show(str(subject), "codex", "thread-1", None, None, None, home)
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
    registry.note_session("thread-1", "codex", config_dir="/profiles/work")
    assert registry.config_dirs() == []
