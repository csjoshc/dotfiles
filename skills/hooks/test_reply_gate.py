"""reply-gate sends an over-long final reply back once and never halts a session by accident."""

import json
import subprocess
import sys
from pathlib import Path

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
























