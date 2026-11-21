"""One agent's protocol (acp/client.py) against the in-process fake agent (fake_acp.py). Pure: no process starts."""

import pytest
from acp_support import start, status, until

pytestmark = pytest.mark.pure


def test_a_message_the_client_cannot_read_fails_the_agent_and_ends_it(fake, task):
    start(task, "WAIT for the tests.")
    until("the turn runs", lambda: (status(task) or {}).get("status") == "working")

    # The protocol's params are an object: an agent that sends anything else is not left Working with nothing reading it.
    fake.process.say({"jsonrpc": "2.0", "method": "session/update", "params": ["not", "an", "object"]})

    until("the task is failed", lambda: (status(task) or {}).get("status") == "failed")
    assert "sent a message av could not read" in status(task)["cause"] and "AttributeError" in status(task)["cause"]
    until("its process is ended", lambda: fake.process.ended.is_set())
