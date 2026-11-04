"""reply-gate sends an over-long final reply back once and never halts a session by accident."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).with_name("reply-gate.py")


def run(stdin: str, cap: str = "10", *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GATE), *(["--max-words", cap] if cap else []), *extra],
                          input=stdin, capture_output=True, text=True, check=False, cwd="/")


def reply(text, **fields) -> subprocess.CompletedProcess:
    return run(json.dumps({"hook_event_name": "Stop", "last_assistant_message": text, **fields}))


def words(n: int) -> str:
    return " ".join(["word"] * n)


def test_a_reply_within_the_cap_passes_silently():
    result = reply(words(10))
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_a_reply_over_the_cap_is_blocked_with_its_size_and_the_cap():
    result = reply(words(11))
    verdict = json.loads(result.stdout)
    assert (result.returncode, verdict["decision"]) == (0, "block")
    assert "11 words" in verdict["reason"] and "cap is 10" in verdict["reason"]


def test_the_rewrite_turn_always_passes():
    assert reply(words(500), stop_hook_active=True).stdout == ""


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_fenced_code_is_not_counted(fence):
    body = f"{words(5)}\n{fence}python\n{words(200)}\n{fence}\n{words(5)}"
    assert reply(body).stdout == ""


def test_an_unclosed_fence_runs_to_the_end():
    assert reply(f"{words(5)}\n```\n{words(200)}").stdout == ""


def test_prose_around_several_fences_still_counts():
    body = f"{words(6)}\n```\ncode\n```\n{words(6)}\n```\nmore\n```"
    assert json.loads(reply(body).stdout)["decision"] == "block"


@pytest.mark.parametrize("text", [None, ""])
def test_a_turn_without_text_passes(text):
    assert reply(text).stdout == ""


def test_the_cap_comes_from_the_option():
    assert reply(words(30)).stdout != ""
    assert run(json.dumps({"last_assistant_message": words(30)}), "30").stdout == ""


@pytest.mark.parametrize("stdin", ["", "not json", "null", "[]", '{"hook_event_name": "Stop"}'])
def test_a_bad_payload_is_a_visible_non_blocking_error(stdin):
    result = run(stdin)
    assert (result.returncode, result.stdout) == (1, "")
    assert "reply-gate" in result.stderr


@pytest.mark.parametrize("cap", ["abc", "0", "-5"])
def test_a_bad_cap_is_a_non_blocking_error(cap):
    result = run(json.dumps({"last_assistant_message": words(50)}), cap)
    assert (result.returncode, result.stdout) == (1, "")


def test_a_missing_cap_is_a_non_blocking_error():
    result = run(json.dumps({"last_assistant_message": words(50)}), "")
    assert (result.returncode, result.stdout) == (1, "")
