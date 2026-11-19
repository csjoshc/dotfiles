"""Live smoke of av's ACP client against Codex through the codex-acp adapter: acp_smoke_live.Smoke, run by tests/live.sh."""

import unittest

import acp_smoke_live


class CodexSmoke(acp_smoke_live.Smoke, unittest.TestCase):
    HARNESS = "codex"


if __name__ == "__main__":
    unittest.main()
