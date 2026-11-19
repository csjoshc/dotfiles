"""Live smoke of av's ACP client against Claude Code through the claude-agent-acp adapter, started inside the user's g-claude launcher: acp_smoke_live.Smoke, run by tests/live.sh."""

import unittest

import acp_smoke_live


class GClaudeSmoke(acp_smoke_live.Smoke, unittest.TestCase):
    HARNESS = "g-claude"


if __name__ == "__main__":
    unittest.main()
